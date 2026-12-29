"""One way to run any maintenance task, whatever mode the phone is in. No Qt here.

The engines keep their own guards; this adds finding or waiting for the phone, the
check against its partition table, and a cancel that can never interrupt an erase.
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from sryatool.core.backup_worker import BACKUP_DIR, run_backup
from sryatool.core.maintenance_profiles import PLATFORMS, Profile
from sryatool.core.types import DeviceMode
from sryatool.core.wipe_worker import run_wipe
from sryatool.detect.monitor import Connected, Event
from sryatool.engines.adb_engine import AdbTask, TaskResult
from sryatool.engines.mtk_engine import ReadCancelled, wipe_problem
from sryatool.ui.present import backup_result_lines, task_result_text, why_locked
from sryatool.ui.problems import explain
from sryatool.ui.strings import tr

WAIT_TIMEOUT = 180  # seconds; mtkclient waits as long for a powered-off phone

_PLATFORM_OF = {
    DeviceMode.MTK_BROM: "mtk", DeviceMode.MTK_PRELOADER: "mtk",
    DeviceMode.SPD_DOWNLOAD: "spd",  # Windows calls it "SPRD U2S Diag"
    DeviceMode.ADB: "adb", DeviceMode.FASTBOOT: "fastboot",
}


@dataclass
class MaintenanceResult:
    ok: bool
    lines: list[str] = field(default_factory=list)  # the outcome, to show


class CancelToken:
    """Cancelling and starting to act exclude each other: whichever is first wins."""

    def __init__(self):
        self._lock = threading.Lock()
        self._committed = False
        self._cancelled = threading.Event()

    def cancel(self) -> bool:
        """False if it is too late."""
        with self._lock:
            if not self._committed:
                self._cancelled.set()
            return not self._committed

    def commit(self) -> bool:
        """Call before touching the phone; False if cancelled."""
        with self._lock:
            self._committed = not self._cancelled.is_set()
            return self._committed

    def wait(self, seconds: float) -> bool:
        """Sleep, but wake at once and return True if cancelled."""
        return self._cancelled.wait(seconds)


class MaintenanceService:
    """``engines`` has an attribute per platform; a missing one or None is allowed."""

    def __init__(self, engines, poll_interval: float = 1.0,
                 backup_dir: str = BACKUP_DIR):
        self._engines = engines
        self.backup_dir = backup_dir
        self._poll_interval = poll_interval
        self._lock = threading.Lock()
        self._usb: dict[tuple[int, int], str] = {}

    def on_event(self, event: Event) -> None:
        """Follow the USB monitor; call it for every event."""
        platform = _PLATFORM_OF.get(event.mode) if isinstance(event, Connected) else None
        with self._lock:
            self._usb.pop((event.vid, event.pid), None)
            if platform:
                self._usb[(event.vid, event.pid)] = platform

    def connected(self) -> str | None:
        """The platform of the latest phone seen on USB; asks no tool."""
        with self._lock:
            return next(reversed(self._usb.values()), None)

    def why_locked(self, platform: str, action_type: str = "erase") -> str:
        """Why no task of this platform and type can run; "" if they can."""
        engine = self._engine(platform)
        if platform in ("adb", "fastboot"):
            return tr("engine_missing") if engine is None else ""
        if platform == "spd" and engine is None:
            return tr("spd_no_engine")
        if action_type == "backup":  # reading, so it works while writing is locked
            if engine is None:
                return tr("flash_no_engine")
            return engine.backup_problem() if platform == "spd" else ""
        return why_locked(engine)

    def _engine(self, platform: str):
        return getattr(self._engines, platform, None)

    def wait_for_device(self, platform: str | None = None, timeout: float = WAIT_TIMEOUT,
                        token: CancelToken | None = None,
                        on_status: Callable[[str], None] = lambda status: None,
                        ) -> tuple[str | None, str]:
        """Wait for a phone of ``platform``, or of any; return (platform, "device").

        Without one it returns (None, why): "none", "unauthorized", "offline",
        "several" or "cancelled". ``on_status`` gets each new reason meanwhile.
        """
        token = token or CancelToken()
        deadline = time.monotonic() + timeout
        last = None
        while True:
            if token.wait(0):
                return None, "cancelled"
            found, status = self._look(platform)
            if found or status == "several":
                return found, status
            if status != last:
                on_status(status)
                last = status
            left = deadline - time.monotonic()
            if left <= 0:
                return None, status
            token.wait(min(self._poll_interval, left))

    def _look(self, wanted: str | None) -> tuple[str | None, str]:
        reason = "none"
        for platform in PLATFORMS if wanted is None else (wanted,):
            if platform in ("mtk", "spd"):
                with self._lock:
                    status = "device" if platform in self._usb.values() else "none"
            else:
                # The tools know better than USB descriptors, which can be unreadable.
                engine = self._engine(platform)
                status = "none" if engine is None else engine.status()
            if status == "device":
                return platform, status
            if status != "none":
                reason = status
        return None, reason

    def cancel(self, platform: str, token: CancelToken) -> bool:
        """Stop waiting, reading or running commands; False once the task is erasing."""
        if not token.cancel():
            return False
        stop = getattr(self._engine(platform), "cancel_read", None)
        if stop is not None:
            stop()
        return True

    def run(self, profile: Profile, value: str, token: CancelToken,
            on_line: Callable[[str], None], on_progress: Callable[[int], None],
            on_phase: Callable[[str], None],
            wait_timeout: float = WAIT_TIMEOUT) -> MaintenanceResult:
        """Run one task and log its outcome; blocks, and never raises.

        ``on_phase`` gets "waiting", then "running" once the phone answered. From then
        on an erase can't be cancelled; everything else still can.
        """
        def failed(reason: str) -> MaintenanceResult:
            line = f"{tr('task_failed')}: {explain(reason)}"
            on_line(line)
            return MaintenanceResult(False, [line])

        steps = {"erase": self._erase, "backup": self._backup}.get(
            profile.action_type, self._commands)
        try:
            locked = self.why_locked(profile.platform, profile.action_type)
            if locked:
                return failed(locked)
            return steps(profile, value, token, on_line, on_progress, on_phase,
                         wait_timeout, failed)
        except ReadCancelled:
            return failed(tr("status_cancelled"))
        except Exception as exc:
            return failed(str(exc) or type(exc).__name__)

    def _wait(self, platform, token, on_line, on_phase, wait_timeout) -> str | None:
        """None once the phone is ready, else why there is none."""
        def text(status: str) -> str:
            if platform == "spd" and status == "none":
                return tr("status_no_spd")
            if platform == "fastboot" and status != "cancelled":
                return tr(f"status_fastboot_{status}")
            return tr(f"status_{status}")

        on_phase("waiting")
        found, status = self.wait_for_device(
            platform, wait_timeout, token,
            lambda s: on_line(f"{tr('waiting_device')}: {text(s)}"))
        return None if found else text(status)

    def _erase(self, profile, _value, token, on_line, on_progress, on_phase,
               wait_timeout, failed) -> MaintenanceResult:
        names = list(profile.target_partitions)
        problem = wipe_problem(names, profile.platform)
        if problem:
            return failed(problem)
        engine = self._engine(profile.platform)
        if profile.platform == "mtk":
            # mtkclient waits by itself and must already be running when the phone
            # appears: preloader mode lasts only a few seconds.
            on_phase("waiting")
            on_line(f"{tr('waiting_device')}: MTK")
        else:
            problem = self._wait(profile.platform, token, on_line, on_phase, wait_timeout)
            if problem:
                return failed(problem)
        table = {part.name for part in engine.list_partitions()}
        if not token.commit():
            return failed(tr("status_cancelled"))
        if not table.intersection(names):
            return failed(f"{tr('wipe_skipped')}: {', '.join(names)}")
        on_phase("running")
        # All the names, not just those found: the engine skips and reports the rest.
        lines: list[str] = []

        def log(line: str) -> None:
            lines.append(line)
            on_line(line)

        result = run_wipe(engine, names, lambda _name, pct: on_progress(pct), log)
        return MaintenanceResult(result.ok, lines[1:])  # the first says it started

    def _backup(self, profile, _value, token, on_line, on_progress, on_phase,
                _wait_timeout, failed) -> MaintenanceResult:
        names = list(profile.target_partitions)
        engine = self._engine(profile.platform)
        on_phase("waiting")
        on_line(f"{tr('waiting_device')}: {tr(f'platform_{profile.platform}')}")
        if profile.platform == "spd":
            # Like mtkclient, spd_dump must be waiting before the phone appears.
            result = engine.backup(names, self.backup_dir, on_line, on_progress,
                                   lambda: token.wait(0))
            lines = backup_result_lines(result)
            for line in lines:
                on_line(line)
            return MaintenanceResult(result.ok, lines)

        partitions = engine.list_partitions()
        if token.wait(0):
            return failed(tr("status_cancelled"))
        there = {part.name for part in partitions}
        absent = [name for name in names if name.lower() not in there]
        if absent:
            on_line(f"{tr('wipe_skipped')}: {', '.join(absent)}")
        found = [name.lower() for name in names if name.lower() in there]
        if not found:
            return failed(f"{tr('wipe_skipped')}: {', '.join(names)}")
        on_phase("running")

        def progress(_name: str, pct: int) -> None:
            if token.wait(0):  # between two partitions, where nothing is running
                raise ReadCancelled("stopped")
            on_progress(pct)

        result = run_backup(engine, partitions, found, self.backup_dir, progress, on_line)
        lines = backup_result_lines(result)
        if not result.ok and token.wait(0):
            lines[0] = f"{tr('backup_error')}: {tr('status_stopped')}"
        return MaintenanceResult(result.ok, lines)

    def _commands(self, profile, value, token, on_line, on_progress, on_phase,
                  wait_timeout, failed) -> MaintenanceResult:
        problem = self._wait(profile.platform, token, on_line, on_phase, wait_timeout)
        if problem:
            return failed(problem)
        if token.wait(0):
            return failed(tr("status_cancelled"))
        on_phase("running")

        def show(line: str) -> None:
            # Called before each step: catches a stop that found no command to end.
            if token.wait(0):
                raise ReadCancelled("stopped")
            on_line(line)

        task = AdbTask(profile.label, profile.description, profile.commands, profile.timeout)
        extra = (value,) if profile.requires_input else ()
        result: TaskResult = self._engine(profile.platform).run_task(
            task, show, on_progress, *extra)
        line = task_result_text(result)
        on_line(line)
        return MaintenanceResult(result.ok, [line])
