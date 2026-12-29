"""Device information and technician tasks over the adb CLI.

Maintenance tasks come from a JSON file that anyone can edit, so the project's limits
are enforced on commands: only those matching ``_ALLOWED`` run. The list
holds diagnostics and restarts. It must not grow anything that writes identity
data (IMEI), marks setup as finished, or removes an account or screen lock.
"""

import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.engines.mtk_engine import ReadCancelled
from sryatool.engines.process import StoppableRun, stop, task_of

_PROP_LINE = re.compile(r"^\[([^\]]+)\]: \[(.*)\]\s*$", re.MULTILINE)
_BATTERY_LEVEL = re.compile(r"^\s*level:\s*(\d+)\s*$", re.MULTILINE)

DEFAULT_TASK_TIMEOUT = 15  # seconds for each command
MAX_TASK_TIMEOUT = 600
INPUT = "{input}"  # where what the technician types goes in a command
# The phone's shell sees it, so nothing that a shell could interpret.
_VALUE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
# Matched against the whole command. The phone's shell interprets what follows
# "shell", so arguments are spelled out: "dumpsys battery" reads, but
# "dumpsys battery set ..." writes.
_ALLOWED = tuple(re.compile(pattern) for pattern in (
    r"reboot( recovery| bootloader)?",
    r"shell getprop( [A-Za-z0-9_.]+| \{input\})?",
    r"shell dumpsys package \{input\}",  # version and state of one app
    r"shell dumpsys (battery|cpuinfo|diskstats|display|meminfo|power|sensorservice"
    r"|thermalservice|usb)",
    r"shell df( -h)?",
    r"shell uptime",
    r"shell wm (size|density)",
    r"shell cat /proc/(cpuinfo|meminfo|partitions|version)",
    r"shell pm list packages( -[3ds])?",
    r"shell top -b -n 1",
    r"shell logcat -d -t [0-9]{1,4}",
))


@dataclass(frozen=True)
class AdbTask:
    name: str
    description: str
    commands: tuple[tuple[str, ...], ...]  # adb arguments, one tuple per step
    timeout: float = DEFAULT_TASK_TIMEOUT


READ_BATTERY = ("shell", "dumpsys", "battery")
REBOOT_SYSTEM = ("reboot",)  # fastboot accepts both reboots too
REBOOT_RECOVERY = ("reboot", "recovery")


@dataclass
class TaskResult:
    ok: bool
    done: int  # steps that succeeded
    error: str | None = None
    status: str | None = None  # why no phone could be used; see run_task


def is_valid_input(value: str) -> bool:
    return bool(_VALUE.fullmatch(value))


def is_allowed(command: tuple[str, ...]) -> bool:
    text = " ".join(command)
    return any(pattern.fullmatch(text) for pattern in _ALLOWED)


class AdbEngine:
    """Thin wrapper over the adb executable; ``run`` is injectable for tests."""

    def __init__(self, adb_path: str, run=None, timeout: float = 15):
        self._adb_path = adb_path
        self._run = run or StoppableRun()
        # Per command, in seconds; the first one may have to start the adb daemon.
        self._timeout = timeout

    def set_path(self, path: str) -> None:
        """Use this adb from the next command on."""
        self._adb_path = path

    def cancel_read(self) -> None:
        """Stop the task that is running; its other steps are skipped."""
        stop(self._run)

    def state(self) -> str:
        """Return "device", "unauthorized", "offline", "several" or "none"."""
        try:
            return self._query_state()
        except subprocess.TimeoutExpired:
            return "none"

    def _query_state(self) -> str:
        result = self._adb("get-state")
        if result.returncode == 0:
            state = result.stdout.strip()
            return state if state in ("device", "unauthorized", "offline") else "none"
        # adb reports an unusable device as an error message, not as a state.
        for state in ("unauthorized", "offline"):
            if state in result.stderr:
                return state
        return "several" if "more than one" in result.stderr else "none"

    def status(self) -> str:
        """Like ``state``, but from the list of phones, which names the only one."""
        try:
            return self._only_device()[1]
        except subprocess.TimeoutExpired:
            return "none"

    def read_info(self) -> DeviceInfo:
        """Read device details; ``extra["status"]`` is set if they can't be read."""
        try:
            return self._query_info()
        except subprocess.TimeoutExpired:
            return DeviceInfo(mode=DeviceMode.ADB, extra={"status": "timeout"})

    def _query_info(self) -> DeviceInfo:
        info = DeviceInfo(mode=DeviceMode.ADB)
        state = self._query_state()
        if state != "device":
            info.extra["status"] = state
            return info

        getprop = self._adb("shell", "getprop")
        if getprop.returncode != 0:
            info.extra["status"] = "error"
            return info
        props = dict(_PROP_LINE.findall(getprop.stdout))
        info.brand = props.get("ro.product.brand") or None
        info.model = props.get("ro.product.model") or None
        info.android_version = props.get("ro.build.version.release") or None
        info.build = props.get("ro.build.display.id") or None
        info.security_patch = props.get("ro.build.version.security_patch") or None

        battery = self._adb("shell", "dumpsys", "battery")
        level = _BATTERY_LEVEL.search(battery.stdout)
        if battery.returncode == 0 and level:
            info.battery = int(level.group(1))
        return info

    def run_task(self, task: AdbTask, on_line: Callable[[str], None],
                 on_progress: Callable[[int], None] = lambda pct: None,
                 value: str = "") -> TaskResult:
        """Run the steps in order, stopping at the first failure; never raises.

        Nothing runs unless exactly one phone is connected and authorized;
        otherwise ``status`` is "none", "unauthorized", "offline" or "several".
        ``value`` replaces INPUT. ``cancel_read`` ends it with status "stopped".
        """
        with task_of(self._run):
            return self._run_task(task, on_line, on_progress, value)

    def _run_task(self, task: AdbTask, on_line, on_progress, value: str) -> TaskResult:
        refused = [" ".join(c) for c in task.commands if not is_allowed(c)]
        if refused:
            return TaskResult(False, 0, f"command not allowed: {'; '.join(refused)}")
        if any(INPUT in c for c in task.commands) and not is_valid_input(value):
            return TaskResult(False, 0, "the text is missing or has unsupported characters")
        done = 0
        try:
            serial, status = self._only_device()
            if serial is None:
                return TaskResult(False, 0, status=status)
            total = len(task.commands)
            on_progress(0)
            for number, command in enumerate(task.commands, start=1):
                command = tuple(value if word == INPUT else word for word in command)
                on_line(f"[{number}/{total}] adb {' '.join(command)}")
                result = self._adb("-s", serial, *command, timeout=task.timeout)
                _show(result.stdout, on_line)
                _show(result.stderr, on_line)
                if result.returncode != 0:
                    detail = result.stderr.strip() or f"exit code {result.returncode}"
                    return TaskResult(False, done, f"adb {' '.join(command)}: {detail}")
                done = number
                on_progress(100 * done // total)
        except subprocess.TimeoutExpired as exc:
            output = exc.output or ""
            if isinstance(output, bytes):  # even in text mode
                output = output.decode("utf-8", errors="replace")
            _show(output, on_line)
            return TaskResult(False, done, f"no answer within {exc.timeout} s")
        except ReadCancelled:
            return TaskResult(False, done, status="stopped")
        except Exception as exc:  # e.g. adb.exe is missing
            return TaskResult(False, done, str(exc) or type(exc).__name__)
        return TaskResult(True, done)

    def _only_device(self) -> tuple[str | None, str]:
        """(serial, "device") of the one usable phone, or (None, why not)."""
        result = self._adb("devices")
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "adb devices failed")
        listing = result.stdout.partition("List of devices attached")[2]
        devices = [line.split("\t") for line in listing.splitlines() if "\t" in line]
        if len(devices) > 1:
            return None, "several"
        if not devices:
            return None, "none"
        serial, state = devices[0][0], devices[0][1].strip()
        if state == "device":
            return serial, state
        return None, state if state in ("unauthorized", "offline") else "none"

    def _adb(self, *args: str, timeout: float | None = None) -> subprocess.CompletedProcess:
        # Explicit UTF-8: the Windows locale code page can't decode all adb output.
        return self._run(
            [self._adb_path, *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=self._timeout if timeout is None else timeout,
            # The program has no console, so Windows would open one per command.
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )


def _show(text: str, on_line: Callable[[str], None]) -> None:
    for line in text.splitlines():
        if line.strip():
            on_line(line.rstrip())
