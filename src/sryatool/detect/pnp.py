"""What Windows knows about USB devices: their names and drivers. Reads only.

It asks the Configuration Manager (cfgmgr32) directly, which answers in milliseconds.
PowerShell's Get-PnpDevice took over 25 seconds on a technician's computer.
"""

import ctypes
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass

_PRESENT = 0x100 | 0x1  # CM_GETIDLIST_FILTER_PRESENT | ..._ENUMERATOR
_STARTED, _HAS_PROBLEM = 0x8, 0x400
_TEXT = 0x12  # DEVPROP_TYPE_STRING
_DEVICE = "a45c254e-df1c-4efd-8020-67d146a850e0"
_DRIVER = "a8b865dd-2e3d-4094-ad97-e593a70c75d6"
_KEYS = {"friendly": (_DEVICE, 14), "description": (_DEVICE, 2), "kind": (_DEVICE, 9),
         "maker": (_DEVICE, 13), "provider": (_DRIVER, 9), "version": (_DRIVER, 3)}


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


def read_devices(enumerator: str = "USB") -> list[tuple[str, UsbDevice]]:
    """(instance id, device) for everything present; OSError if Windows refuses."""
    if sys.platform != "win32":
        raise OSError("only Windows can be asked")
    api = ctypes.WinDLL("cfgmgr32")
    size = ctypes.c_ulong()
    for _attempt in range(5):  # a device can appear between the two calls
        _check(api.CM_Get_Device_ID_List_SizeW(ctypes.byref(size), enumerator, _PRESENT))
        buffer = ctypes.create_unicode_buffer(size.value + 1)
        result = api.CM_Get_Device_ID_ListW(enumerator, buffer, size.value, _PRESENT)
        if result != 0x1A:  # CR_BUFFER_SMALL
            break
    _check(result)
    devices = []
    for instance in buffer[:size.value].split("\0"):
        node = ctypes.c_ulong()
        if instance and api.CM_Locate_DevNodeW(ctypes.byref(node), instance, 0) == 0:
            devices.append((instance, _describe(api, node, instance)))
    return devices


def _check(result: int) -> None:
    if result:
        raise OSError(f"cfgmgr32 error {result:#x}")


def _describe(api, node, instance: str) -> UsbDevice:
    status, problem = ctypes.c_ulong(), ctypes.c_ulong()
    known = api.CM_Get_DevNode_Status(
        ctypes.byref(status), ctypes.byref(problem), node, 0) == 0
    text = {name: _property(api, node, *key) for name, key in _KEYS.items()}
    return UsbDevice(
        name=text["friendly"] or text["description"], maker=text["maker"],
        kind=text["kind"], provider=text["provider"], version=text["version"],
        working=bool(known and status.value & _STARTED
                     and not status.value & _HAS_PROBLEM),
        ids=ids_of(instance))


def _property(api, node, group: str, number: int) -> str:
    key = _PropertyKey((ctypes.c_ubyte * 16)(*uuid.UUID(group).bytes_le), number)
    kind, buffer = ctypes.c_ulong(), ctypes.create_string_buffer(2048)
    size = ctypes.c_ulong(len(buffer))
    result = api.CM_Get_DevNode_PropertyW(
        node, ctypes.byref(key), ctypes.byref(kind), buffer, ctypes.byref(size), 0)
    if result or kind.value != _TEXT:
        return ""
    return buffer.raw[:size.value].decode("utf-16-le", "replace").rstrip("\0").strip()


def ids_of(instance: str) -> str:
    r"""USB\VID_04E8&PID_6860\... -> 04E8:6860"""
    text = instance.upper()
    return ":".join(text.partition(mark)[2][:4] for mark in ("VID_", "PID_"))


class PnpDevices:
    """``read`` is injectable for tests."""

    def __init__(self, read: Callable[[], list[tuple[str, UsbDevice]]] = read_devices):
        self._read = read

    def drivers(self, vid: int, pid: int) -> list[UsbDevice]:
        """The device with these ids and each of its interfaces."""
        wanted = f"{vid:04X}:{pid:04X}"
        return [device for _instance, device in self._read() if device.ids == wanted]

    def portable(self) -> list[UsbDevice]:
        """The phones (and cameras) connected over MTP; not USB drives."""
        return [device for _instance, device in self._read() if device.kind == "WPD"]

    def ports(self) -> list[UsbDevice]:
        """COM-port devices: MediaTek VCOM and preloader, and the SPD diag port."""
        return [device for _instance, device in self._read()
                if device.kind == "Ports" or device.ids.startswith(("0E8D:", "1782:"))]
