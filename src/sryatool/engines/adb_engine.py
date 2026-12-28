"""Read device information from a phone in ADB mode through the adb CLI."""

import re
import subprocess

from sryatool.core.types import DeviceInfo, DeviceMode

_PROP_LINE = re.compile(r"^\[([^\]]+)\]: \[(.*)\]\s*$", re.MULTILINE)
_BATTERY_LEVEL = re.compile(r"^\s*level:\s*(\d+)\s*$", re.MULTILINE)


class AdbEngine:
    """Thin wrapper over the adb executable; ``run`` is injectable for tests."""

    def __init__(self, adb_path: str, run=subprocess.run, timeout: float = 15):
        self._adb_path = adb_path
        self._run = run
        # Per command, in seconds; the first one may have to start the adb daemon.
        self._timeout = timeout

    def state(self) -> str:
        """Return "device", "unauthorized", "offline" or "none"."""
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

    def _adb(self, *args: str) -> subprocess.CompletedProcess:
        # Explicit UTF-8: the Windows locale code page can't decode all adb output.
        return self._run(
            [self._adb_path, *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=self._timeout,
            # The program has no console, so Windows would open one per command.
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
