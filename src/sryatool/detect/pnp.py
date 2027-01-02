"""What Windows knows about USB devices: their names and drivers. Reads only.

Uses Windows Configuration Manager (cfgmgr32) directly so MTP scans and driver
lookups finish in milliseconds instead of waiting 15-25s on PowerShell. Falls back
to PowerShell if cfgmgr32 fails or when a custom ``run`` callable is injected.
"""

import ctypes
import json
import subprocess
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass

TIMEOUT = 25  # seconds; PowerShell fallback timeout

_PRESENT = 0x100 | 0x1  # CM_GETIDLIST_FILTER_PRESENT | ..._ENUMERATOR
_STARTED, _HAS_PROBLEM = 0x8, 0x400
_TEXT = 0x12  # DEVPROP_TYPE_STRING
_DEVICE = "a45c254e-df1c-4efd-8020-67d146a850e0"
_DRIVER = "a8b865dd-2e3d-4094-ad97-e593a70c75d6"
_KEYS = {
    "friendly": (_DEVICE, 14), "description": (_DEVICE, 2), "kind": (_DEVICE, 9),
    "maker": (_DEVICE, 13), "provider": (_DRIVER, 9), "version": (_DRIVER, 3),
}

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


class _PropertyKey(ctypes.Structure):
    _fields_ = [("group", ctypes.c_ubyte * 16), ("number", ctypes.c_ulong)]


def _ids_of(instance: str) -> str:
    text = instance.upper()
    return ":".join(text.partition(mark)[2][:4] for mark in ("VID_", "PID_"))


def _check_cm(result: int) -> None:
    if result:
        raise OSError(f"cfgmgr32 error {result:#x}")


def _cm_property(api, node, group: str, number: int) -> str:
    key = _PropertyKey((ctypes.c_ubyte * 16)(*uuid.UUID(group).bytes_le), number)
    kind, buf = ctypes.c_ulong(), ctypes.create_string_buffer(2048)
    size = ctypes.c_ulong(len(buf))
    result = api.CM_Get_DevNode_PropertyW(
        node, ctypes.byref(key), ctypes.byref(kind), buf, ctypes.byref(size), 0)
    if result or kind.value != _TEXT:
        return ""
    return buf.raw[:size.value].decode("utf-16-le", "replace").rstrip("\0").strip()


def _cm_describe(api, node, instance: str) -> UsbDevice:
    status, problem = ctypes.c_ulong(), ctypes.c_ulong()
    known = api.CM_Get_DevNode_Status(
        ctypes.byref(status), ctypes.byref(problem), node, 0) == 0
    text = {name: _cm_property(api, node, *key) for name, key in _KEYS.items()}
    return UsbDevice(
        name=text["friendly"] or text["description"], maker=text["maker"],
        kind=text["kind"], provider=text["provider"], version=text["version"],
        working=bool(known and status.value & _STARTED and not status.value & _HAS_PROBLEM),
        ids=_ids_of(instance))


def read_devices_native(enumerator: str = "USB") -> list[tuple[str, UsbDevice]]:
    """Fast native Windows USB enumeration via cfgmgr32; OSError outside Windows."""
    if sys.platform != "win32":
        raise OSError("only Windows can be asked")
    api = ctypes.WinDLL("cfgmgr32")
    size = ctypes.c_ulong()
    result = 0
    for _attempt in range(5):
        _check_cm(api.CM_Get_Device_ID_List_SizeW(ctypes.byref(size), enumerator, _PRESENT))
        buf = ctypes.create_unicode_buffer(size.value + 1)
        result = api.CM_Get_Device_ID_ListW(enumerator, buf, size.value, _PRESENT)
        if result != 0x1A:  # CR_BUFFER_SMALL
            break
    _check_cm(result)
    devices: list[tuple[str, UsbDevice]] = []
    for instance in buf[:size.value].split("\0"):
        node = ctypes.c_ulong()
        if instance and api.CM_Locate_DevNodeW(ctypes.byref(node), instance, 0) == 0:
            devices.append((instance, _cm_describe(api, node, instance)))
    return devices


class PnpDevices:
    """``run`` is injectable for tests."""

    def __init__(self, run: Callable | None = None, timeout: float = TIMEOUT):
        self._run = subprocess.run if run is None else run
        self._timeout = timeout
        self._use_native = run is None and sys.platform == "win32"

    def _native_all(self) -> list[UsbDevice] | None:
        if not self._use_native:
            return None
        try:
            return [device for _inst, device in read_devices_native()]
        except OSError:
            return None

    def drivers(self, vid: int, pid: int) -> list[UsbDevice]:
        """The device with these ids and each of its interfaces."""
        native = self._native_all()
        if native is not None:
            wanted = f"{vid:04X}:{pid:04X}"
            return [d for d in native if d.ids == wanted]
        return self._query(f"USB\\VID_{vid:04X}&PID_{pid:04X}*")

    def portable(self) -> list[UsbDevice]:
        """The phones (and cameras) connected over MTP; not USB drives."""
        native = self._native_all()
        if native is not None:
            return [d for d in native if d.kind == "WPD"]
        return self._query("USB\\VID_*", "-and $_.Class -eq 'WPD' ")

    def ports(self) -> list[UsbDevice]:
        """COM-port devices: MediaTek VCOM and preloader, SPD diag, and Qualcomm EDL."""
        native = self._native_all()
        if native is not None:
            return [d for d in native
                    if d.kind == "Ports" or d.ids.startswith(("0E8D:", "1782:", "05C6:"))]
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
    return UsbDevice(
        name=row["name"].strip(), maker=row["maker"].strip(), kind=row["kind"],
        provider=row["provider"], version=row["version"],
        working=row["status"] == "OK", ids=_ids_of(row["id"]))
