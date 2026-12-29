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


_DEVICE_FIELD = re.compile(r"(product|model|device):(\S+)")
_MAC = re.compile(r"\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b", re.IGNORECASE)
_DETAIL_TIMEOUT = 5  # seconds; details are extra, so they must not hold up the read
# What getprop says about the phone, by the name it is shown under.
_DETAILS = {
    "product": ("ro.product.device",), "board": ("ro.product.board",),
    "hardware": ("ro.hardware",), "platform": ("ro.board.platform",),
    "soc_maker": ("ro.soc.manufacturer",), "soc_model": ("ro.soc.model",),
    "cpu": ("ro.product.cpu.abi",), "serial": ("ro.serialno", "ro.boot.serialno"),
    "sdk": ("ro.build.version.sdk",), "firmware": ("ro.build.version.incremental",),
    "csc": ("ro.csc.sales_code", "ro.boot.sales_code"),
    "timezone": ("persist.sys.timezone",), "crypto": ("ro.crypto.state",),
    "frp": ("ro.frp.pst",)}


@dataclass(frozen=True)
class AdbDevice:
    """One line of ``adb devices -l``."""

    serial: str
    state: str  # "device" once it can be used; "unauthorized", "offline", ...
    model: str = ""
    product: str = ""

    @property
    def ready(self) -> bool:
        return self.state == "device"


def parse_devices(output: str) -> list[AdbDevice]:
    found = []
    for line in output.partition("List of devices attached")[2].splitlines():
        words = line.split()
        if len(words) < 2:
            continue
        fields = dict(_DEVICE_FIELD.findall(line))
        model = fields.get("model", "")  # adb writes every other character as _
        model = model.replace("_", "-" if model.startswith("SM_") else " ")
        found.append(AdbDevice(words[0], words[1], model, fields.get("product", "")))
    return found


def is_imei(text: str) -> bool:
    """15 digits whose last one is the right check digit."""
    if not re.fullmatch(r"\d{15}", text) or not text.strip("0"):
        return False
    doubled = (int(digit) * (1 + place % 2) for place, digit in enumerate(text))
    return sum(n // 10 + n % 10 for n in doubled) % 10 == 0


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
        self._list_run = run or StoppableRun()  # a list may be asked for during a task
        self._chosen: str | None = None

    def devices(self) -> list[AdbDevice]:
        """Every phone adb sees, whatever its state; raises if adb can't run."""
        result = self._adb("devices", "-l", run=self._list_run)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "adb devices failed")
        return parse_devices(result.stdout)

    def select(self, serial: str | None) -> None:
        """Use only this phone from the next operation on; None: the only one."""
        self._chosen = serial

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

    def _query_state(self, target: tuple[str, ...] = ()) -> str:
        result = self._adb(*target, "get-state")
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
        chosen = self._chosen  # the technician may pick another one meanwhile
        target = ("-s", chosen) if chosen else ()
        state = self._query_state(target)
        if state != "device":
            info.extra["status"] = state
            return info

        getprop = self._adb(*target, "shell", "getprop")
        if getprop.returncode != 0:
            info.extra["status"] = "error"
            return info
        props = dict(_PROP_LINE.findall(getprop.stdout))
        info.brand = props.get("ro.product.brand") or None
        info.model = props.get("ro.product.model") or None
        info.android_version = props.get("ro.build.version.release") or None
        info.build = props.get("ro.build.display.id") or None
        info.security_patch = props.get("ro.build.version.security_patch") or None

        battery = self._adb(*target, "shell", "dumpsys", "battery")
        level = _BATTERY_LEVEL.search(battery.stdout)
        if battery.returncode == 0 and level:
            info.battery = int(level.group(1))
        self._add_details(info, props, target)
        return info

    def _add_details(self, info: DeviceInfo, props: dict[str, str], target) -> None:
        """What else can be read, without changing anything; phones differ in it."""
        details = {name: next((props[key] for key in keys if props.get(key)), "")
                   for name, keys in _DETAILS.items()}
        details["bootloader"] = _bootloader(props)
        info.extra["details"] = details

        def ask(*command: str) -> subprocess.CompletedProcess:
            return self._adb(*target, "shell", *command, timeout=_DETAIL_TIMEOUT)

        def text(*command: str) -> str:
            result = ask(*command)
            return result.stdout.strip() if result.returncode == 0 else ""

        try:
            details["selinux"] = text("getenforce")
            details["kernel"] = text("uname", "-r")
            uptime = re.match(r"\d+", text("cat", "/proc/uptime"))
            details["uptime"] = uptime.group() if uptime else ""
            su = ask("which", "su")  # only looks for the file; it is never run
            if su.returncode == 0 or not su.stderr.strip():
                details["root"] = su.stdout.strip() or "no"
            for name, command in (
                    ("wifi_mac", ("ip", "link", "show", "wlan0")),
                    ("bt_mac", ("settings", "get", "secure", "bluetooth_address"))):
                mac = _MAC.search(text(*command))
                details[name] = mac.group().upper() if mac else ""
            # Display only. The number of the call differs between Android versions,
            # but every one of these only reads.
            info.imei = _imei(text(*_IMEI_CALL, "1", "s16", "com.android.shell"))
            for call in ("4", "3"):
                second = _imei(text(*_IMEI_CALL, call, "i32", "1", "s16", "com.android.shell"))
                if second and second != info.imei:
                    details["imei2"] = second
                    break
        except subprocess.TimeoutExpired:
            pass  # show what was read so far

    def run_task(self, task: AdbTask, on_line: Callable[[str], None],
                 on_progress: Callable[[int], None] = lambda pct: None,
                 value: str = "", *,
                 allow: Callable[[tuple[str, ...]], bool] | None = None) -> TaskResult:
        """Run the steps in order, stopping at the first failure; never raises.

        Nothing runs unless exactly one phone is connected and authorized;
        otherwise ``status`` is "none", "unauthorized", "offline" or "several".
        ``value`` replaces INPUT. ``cancel_read`` ends it with status "stopped".

        ``allow`` decides which commands may run; it defaults to this module's
        read-only ``is_allowed``. A caller that needs app actions (install,
        backup, restore) passes its own equally explicit list, e.g.
        ``whatsapp.is_allowed`` — never a predicate that accepts anything.
        """
        with task_of(self._run):
            return self._run_task(task, on_line, on_progress, value, allow or is_allowed)

    def _run_task(self, task: AdbTask, on_line, on_progress, value: str, allow) -> TaskResult:
        refused = [" ".join(c) for c in task.commands if not allow(c)]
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
        devices = parse_devices(result.stdout)
        if self._chosen:  # never another phone than the one shown as chosen
            devices = [device for device in devices if device.serial == self._chosen]
        if len(devices) > 1:
            return None, "several"
        if not devices:
            return None, "none"
        serial, state = devices[0].serial, devices[0].state
        if state == "device":
            return serial, state
        return None, state if state in ("unauthorized", "offline") else "none"

    def _adb(self, *args: str, timeout: float | None = None,
             run=None) -> subprocess.CompletedProcess:
        # Explicit UTF-8: the Windows locale code page can't decode all adb output.
        return (run or self._run)(
            [self._adb_path, *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=self._timeout if timeout is None else timeout,
            # The program has no console, so Windows would open one per command.
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )


_IMEI_CALL = ("service", "call", "iphonesubinfo")


def _imei(parcel: str) -> str | None:
    """The number in the readable column of what ``service call`` prints."""
    digits = re.sub(r"\D", "", "".join(re.findall(r"'([^']*)'", parcel)))
    return digits if is_imei(digits) else None


def _bootloader(props: dict[str, str]) -> str:
    """"locked", "unlocked", or "" if the phone does not say."""
    return (props.get("ro.boot.vbmeta.device_state")
            or {"1": "locked", "0": "unlocked"}.get(props.get("ro.boot.flash.locked", ""))
            or {"green": "locked", "yellow": "locked", "orange": "unlocked"}.get(
                props.get("ro.boot.verifiedbootstate", ""), ""))


def _show(text: str, on_line: Callable[[str], None]) -> None:
    for line in text.splitlines():
        if line.strip():
            on_line(line.rstrip())
