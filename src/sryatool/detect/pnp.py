"""What Windows knows about USB devices: their names and drivers. Reads only.

Goes through PowerShell because an installed driver keeps libusb from opening the
device, and because a device without a driver has a name nowhere else.
"""

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

TIMEOUT = 25  # seconds; the first PowerShell after a start is slow

# {match} is filled in by this module only, never with text from a device.
_SCRIPT = """
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$found = @(Get-PnpDevice -PresentOnly | Where-Object {{ $_.InstanceId -like '{match}' {also}}} |
  ForEach-Object {{
    $id = $_.InstanceId
    $read = {{ param($key) [string](Get-PnpDeviceProperty -InstanceId $id -KeyName $key).Data }}
    [pscustomobject]@{{
      name = [string]$_.FriendlyName; maker = [string]$_.Manufacturer
      kind = [string]$_.Class; status = [string]$_.Status; id = $id
      provider = & $read 'DEVPKEY_Device_DriverProvider'
      version = & $read 'DEVPKEY_Device_DriverVersion'
    }}
  }})
ConvertTo-Json -Compress -InputObject $found
"""


@dataclass(frozen=True)
class UsbDevice:
    name: str
    maker: str
    kind: str  # Windows device class: "WPD" for MTP, "Ports" for COM, "USB", ...
    provider: str
    version: str
    working: bool  # it has a driver, and the driver started
    ids: str  # "04E8:6860"


class PnpDevices:
    """``run`` is injectable for tests."""

    def __init__(self, run: Callable = subprocess.run, timeout: float = TIMEOUT):
        self._run = run
        self._timeout = timeout

    def drivers(self, vid: int, pid: int) -> list[UsbDevice]:
        """The device with these ids and each of its interfaces."""
        return self._query(f"USB\\VID_{vid:04X}&PID_{pid:04X}*")

    def portable(self) -> list[UsbDevice]:
        """The phones (and cameras) connected over MTP; not USB drives."""
        return self._query("USB\\VID_*", "-and $_.Class -eq 'WPD' ")

    def ports(self) -> list[UsbDevice]:
        """COM-port devices: MediaTek VCOM and preloader, and the SPD diag port."""
        return self._query(
            "USB\\VID_*",
            "-and ($_.Class -eq 'Ports' -or $_.InstanceId -like '*VID_0E8D*' "
            "-or $_.InstanceId -like '*VID_1782*' "
            "-or $_.InstanceId -like '*VID_05C6*') ")

    def _query(self, match: str, also: str = "") -> list[UsbDevice]:
        """Raises OSError, TimeoutExpired or RuntimeError if Windows can't be asked."""
        result = self._run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             _SCRIPT.format(match=match, also=also)],
            capture_output=True, encoding="utf-8", errors="replace",
            timeout=self._timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        text = result.stdout.strip().lstrip("\ufeff")
        try:
            rows = json.loads(text) if text else []
            return [_to_device(row) for row in (rows if isinstance(rows, list) else [rows])]
        except (ValueError, KeyError, TypeError) as exc:
            raise RuntimeError(result.stderr.strip() or "unreadable answer") from exc


def _to_device(row: dict) -> UsbDevice:
    ids = row["id"].upper()
    vid, pid = (ids.partition(mark)[2][:4] for mark in ("VID_", "PID_"))
    return UsbDevice(
        name=row["name"].strip(), maker=row["maker"].strip(), kind=row["kind"],
        provider=row["provider"], version=row["version"],
        working=row["status"] == "OK", ids=f"{vid}:{pid}")
