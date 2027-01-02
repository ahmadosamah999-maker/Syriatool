"""One way to run any maintenance task, whatever mode the phone is in. No Qt here.

The engines keep their own guards; this adds finding or waiting for the phone, the
check against its partition table, and a cancel that can never interrupt a write.
"""

from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timezone
import threading
import time
import uuid

from sryatool.core.job_manager import (
    DeviceBusyError,
    DeviceLockManager,
    VerificationReport,
    VerificationReportStore,
)

from sryatool.core.maintenance_profiles import PLATFORMS, Profile
from sryatool.core.types import DeviceMode
from sryatool.core.wipe_worker import run_wipe
from sryatool.detect.monitor import Connected, Event
from sryatool.engines.adb_engine import AdbTask, TaskResult
from sryatool.engines.mtk_engine import ReadCancelled, wipe_problem
from sryatool.ui.present import task_result_text, why_locked, wipe_result_lines
from sryatool.ui.strings import tr

WAIT_TIMEOUT = 180  # seconds; mtkclient waits as long for a powered-off phone

_PLATFORM_OF = {
    DeviceMode.MTK_BROM: "mtk", DeviceMode.MTK_PRELOADER: "mtk",
    DeviceMode.SPD_DOWNLOAD: "spd",  # Windows calls it "SPRD U2S Diag"
    DeviceMode.QUALCOMM_EDL: "qcom",  # Qualcomm HS-USB QDLoader 9008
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

    def __init__(
        self, engines, poll_interval: float = 1.0,
        lock_manager: DeviceLockManager | None = None,
        report_store: VerificationReportStore | None = None,
        port_probe: Callable[[str], bool] | None = None,
    ):
        self._engines = engines
        self._poll_interval = poll_interval
        self._lock = threading.Lock()
        self._usb: dict[tuple[int, int], str] = {}
        self._lock_manager = lock_manager if lock_manager is not None else getattr(engines, 'locks', None)
        self._report_store = report_store if report_store is not None else getattr(engines, 'report_store', None)
        self._port_probe = port_probe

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

    def why_locked(self, platform: str) -> str:
        """Why no task of this platform can run; "" if they can."""
        engine = self._engine(platform)
        if platform in ("adb", "fastboot"):
            return tr("engine_missing") if engine is None else ""
        if platform == "spd" and engine is None:
            return tr("spd_no_engine")
        if platform == "qcom" and engine is None:
            return tr("qcom_no_engine")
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
            if platform in ("mtk", "spd", "qcom"):
                with self._lock:
                    present = platform in self._usb.values()
                if not present and self._port_probe is not None:
                    try:
                        present = bool(self._port_probe(platform))
                    except Exception:
                        present = False
                status = "device" if present else "none"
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
        """Stop waiting for a phone; False once the task is changing it."""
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

        ``on_phase`` gets "waiting", then "running" from when it can't be cancelled.
        """
        def failed(reason: str) -> MaintenanceResult:
            line = f"{tr('task_failed')}: {reason}"
            on_line(line)
            return MaintenanceResult(False, [line])

        job_id = f"MNT-{uuid.uuid4().hex[:8].upper()}"
        started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        t0 = time.monotonic()
        device_key = f"{profile.platform}:default"
        steps = self._erase if profile.action_type == "erase" else self._commands
        guard = self._lock_manager.lock(device_key, job_id) if self._lock_manager is not None else nullcontext()
        try:
            locked = self.why_locked(profile.platform)
            if locked:
                res = failed(locked)
            else:
                with guard:
                    res = steps(profile, value, token, on_line, on_progress, on_phase,
                                wait_timeout, failed)
        except DeviceBusyError as exc:
            res = failed(str(exc))
        except ReadCancelled:
            res = failed(tr("status_cancelled"))
        except Exception as exc:
            res = failed(str(exc) or type(exc).__name__)
        if self._report_store is not None:
            method = "blank_check" if profile.action_type == "erase" else "command_exit_code"
            evidence = " | ".join(res.lines[:3]) if res.ok else ""
            self._report_store.save(
                VerificationReport(
                    job_id=job_id,
                    operation=profile.label,
                    platform=profile.platform,
                    device_key=device_key,
                    connection_mode=profile.platform.upper(),
                    started_at=started_at,
                    finished_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    duration_s=round(max(0.0, time.monotonic() - t0), 3),
                    ok=res.ok,
                    verified=bool(res.ok and evidence),
                    verification_method=method,
                    verification_evidence=evidence,
                    error=None if res.ok else (" | ".join(res.lines) or tr("task_failed")),
                )
            )
        return res

    def _wait(self, platform, token, on_line, on_phase, wait_timeout) -> str | None:
        """None once the phone is ready, else why there is none."""
        def text(status: str) -> str:
            if platform == "spd" and status == "none":
                return tr("status_no_spd")
            if platform == "qcom" and status == "none":
                return tr("status_no_qcom")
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
        if getattr(engine, "supports_single_session_wipe", False):
            return self._erase_single_session(engine, names, token, on_line, on_progress, on_phase, failed)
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

    def _erase_single_session(self, engine, names, token, on_line, on_progress,
                              on_phase, failed) -> MaintenanceResult:
        """Run SPD partition discovery, commit, erase and blank verify in ONE session."""
        lines: list[str] = []
        found_any = [False]

        def log(line: str) -> None:
            lines.append(line)
            on_line(line)

        def before_erase(present: list[str]) -> bool:
            if not token.commit():
                raise ReadCancelled("cancelled")
            if not present:
                return False
            found_any[0] = True
            on_phase("running")
            log(f"{tr('wipe_started')}: {', '.join(present)}")
            return True

        def overall(name: str, pct: int) -> None:
            idx = names.index(name) if name in names else 0
            on_progress((100 * idx + pct) // max(1, len(names)))

        result = engine.wipe_session(names, overall, before_erase=before_erase)
        if not found_any[0] and not result.ok:
            if result.error == "nothing to erase: no such partition on this phone":
                return failed(f"{tr('wipe_skipped')}: {', '.join(names)}")
            return failed(result.error or tr("task_failed"))
        if result.ok and result.erased:
            on_progress(100)
        for text in wipe_result_lines(result):
            log(text)
        return MaintenanceResult(result.ok, lines[1:] if len(lines) > 1 else lines)

    def _commands(self, profile, value, token, on_line, on_progress, on_phase,
                  wait_timeout, failed) -> MaintenanceResult:
        engine = self._engine(profile.platform)
        if profile.platform == "mtk":
            on_phase("waiting")
            on_line(tr("waiting_device") + ": MTK")
            engine.list_partitions()
        else:
            problem = self._wait(profile.platform, token, on_line, on_phase, wait_timeout)
            if problem:
                return failed(problem)
        if not token.commit():
            return failed(tr("status_cancelled"))
        on_phase("running")
        task = AdbTask(profile.label, profile.description, profile.commands, profile.timeout)
        extra = (value,) if profile.requires_input else ()
        result: TaskResult = engine.run_task(task, on_line, on_progress, *extra)
        line = task_result_text(result)
        on_line(line)
        return MaintenanceResult(result.ok, [line])
