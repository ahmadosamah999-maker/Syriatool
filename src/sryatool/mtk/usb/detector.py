"""MTK_USB_DETECTION_ENGINE: Windows cfgmgr32 composite USB detector & mode classifier.

Implements Sections 3 & 4 of SYRIATOOL — MTK ENGINE V1.0.
"""

from __future__ import annotations

import ctypes
import re
import sys
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from sryatool.mtk.models import (
    CompositeDeviceSession,
    FieldSource,
    MtkBootMode,
    MtkConnectionStatus,
    UsbInterfaceRecord,
)

_CM_GETIDLIST_FILTER_PRESENT = 0x100
_CM_GETIDLIST_FILTER_ENUMERATOR = 0x001
_PRESENT_FLAGS = _CM_GETIDLIST_FILTER_PRESENT | _CM_GETIDLIST_FILTER_ENUMERATOR
_DN_STARTED = 0x00000008
_DN_HAS_PROBLEM = 0x00000400
_CM_PROB_FAILED_INSTALL = 28

_DEVPROP_TYPE_GUID = 0x0000000D
_DEVPROP_TYPE_STRING = 0x00000012
_DEVPROP_TYPE_STRING_LIST = 0x00002012

_GUID_DEVICE = "a45c254e-df1c-4efd-8020-67d146a850e0"
_GUID_DRIVER = "a8b865dd-2e3d-4094-ad97-e593a70c75d6"
_GUID_CONTAINER = "8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c"

_PROP_DESC = (_GUID_DEVICE, 2)
_PROP_HWIDS = (_GUID_DEVICE, 3)
_PROP_COMPIDS = (_GUID_DEVICE, 4)
_PROP_CLASS = (_GUID_DEVICE, 9)
_PROP_MAKER = (_GUID_DEVICE, 13)
_PROP_FRIENDLY = (_GUID_DEVICE, 14)
_PROP_PDO = (_GUID_DEVICE, 16)
_PROP_DRV_VER = (_GUID_DRIVER, 3)
_PROP_DRV_INF = (_GUID_DRIVER, 5)
_PROP_DRV_PROV = (_GUID_DRIVER, 9)
_PROP_CONTAINER = (_GUID_CONTAINER, 2)

_VID_RE = re.compile(r"VID_([0-9A-F]{4})", re.IGNORECASE)
_PID_RE = re.compile(r"PID_([0-9A-F]{4})", re.IGNORECASE)
_REV_RE = re.compile(r"REV_([0-9A-F]{4})", re.IGNORECASE)
_MI_RE = re.compile(r"MI_([0-9A-F]{2})", re.IGNORECASE)
_COM_RE = re.compile(r"\((COM\d+)\)", re.IGNORECASE)
_CLASS_RE = re.compile(
    r"Class_([0-9A-F]{2})(?:&SubClass_([0-9A-F]{2}))?(?:&Prot_([0-9A-F]{2}))?",
    re.IGNORECASE,
)

MTK_VIDS = frozenset({0x0E8D, 0x2B4C})
BROM_PIDS = frozenset({0x0003})
SONY_BROM_PIDS = frozenset({0xF200, 0xD1E9, 0xD1E2, 0xD1EC, 0xD1DD})
PRELOADER_PIDS = frozenset({0x2000, 0x6000, 0x20FF, 0x3000})
DA_PIDS = frozenset({0x2001})

_MODE_PRIORITY = {
    MtkBootMode.DA_SESSION: 5,
    MtkBootMode.BROM: 4,
    MtkBootMode.PRELOADER: 3,
    MtkBootMode.ANDROID_ADB: 2,
    MtkBootMode.UNKNOWN: 1,
}


class _DevPropKey(ctypes.Structure):
    _fields_ = [("fmtid", ctypes.c_ubyte * 16), ("pid", ctypes.c_ulong)]


@dataclass(frozen=True)
class MtkUsbEvent:
    kind: str  # "Connected" | "Disconnected" | "InterfaceChanged"
    session: CompositeDeviceSession
    previous_mode: MtkBootMode | None = None


def _parse_hex_group(pattern: re.Pattern[str], text: str) -> int:
    m = pattern.search(text or "")
    return int(m.group(1), 16) if m else 0


def parse_usb_identifiers(
    instance_id: str,
    hardware_ids: Iterable[str] = (),
    compatible_ids: Iterable[str] = (),
    friendly_name: str = "",
) -> dict[str, object]:
    """Extract VID, PID, Revision, InterfaceNumber, Class/SubClass/Prot, and COMPort."""
    hw_tuple = tuple(x for x in hardware_ids if x)
    comp_tuple = tuple(x for x in compatible_ids if x)
    joined = " ".join((instance_id, *hw_tuple, *comp_tuple))

    vid = _parse_hex_group(_VID_RE, joined)
    pid = _parse_hex_group(_PID_RE, joined)
    rev_m = _REV_RE.search(joined)
    mi_m = _MI_RE.search(joined)
    com_m = _COM_RE.search(friendly_name or "")

    dev_cls = sub_cls = proto = ""
    for candidate in (*comp_tuple, *hw_tuple):
        cm = _CLASS_RE.search(candidate)
        if cm:
            dev_cls = cm.group(1).upper()
            sub_cls = (cm.group(2) or "").upper()
            proto = (cm.group(3) or "").upper()
            break

    return {
        "vid": vid,
        "pid": pid,
        "revision": rev_m.group(1).upper() if rev_m else "",
        "interface_number": int(mi_m.group(1), 16) if mi_m else None,
        "com_port": com_m.group(1).upper() if com_m else "",
        "device_class": dev_cls,
        "sub_class": sub_cls,
        "protocol": proto,
    }


def classify_mtk_interface(
    vid: int,
    pid: int,
    *,
    device_class: str = "",
    sub_class: str = "",
    protocol: str = "",
    friendly_name: str = "",
    compatible_ids: Iterable[str] = (),
) -> tuple[MtkBootMode, FieldSource, float]:
    """Strictly classify BROM vs Preloader vs DA Session vs Android ADB with confidence."""
    name_low = (friendly_name or "").lower()
    comp_blob = " ".join(compatible_ids).lower()

    if (
        (device_class.upper() == "FF" and sub_class.upper() == "42" and protocol.upper() == "01")
        or "class_ff&subclass_42&prot_01" in comp_blob
        or "adb interface" in name_low
    ):
        return MtkBootMode.ANDROID_ADB, FieldSource.DIRECT_CHIP_READ, 0.98

    if (vid == 0x0E8D and pid in BROM_PIDS) or (vid == 0x0FCE and pid in SONY_BROM_PIDS):
        return MtkBootMode.BROM, FieldSource.DIRECT_CHIP_READ, 0.99
    if vid in MTK_VIDS and "brom" in name_low:
        return MtkBootMode.BROM, FieldSource.DIRECT_CHIP_READ, 0.90

    if (vid in MTK_VIDS and pid in DA_PIDS) or (vid in MTK_VIDS and "da usb vcom" in name_low):
        return MtkBootMode.DA_SESSION, FieldSource.DA_READ, 0.97

    if (vid in MTK_VIDS and pid in PRELOADER_PIDS) or (vid in MTK_VIDS and "preloader" in name_low):
        return MtkBootMode.PRELOADER, FieldSource.DIRECT_CHIP_READ, 0.95

    return MtkBootMode.UNKNOWN, FieldSource.UNKNOWN, 0.0


def is_mtk_relevant(record: UsbInterfaceRecord) -> bool:
    if record.detected_mode is not MtkBootMode.UNKNOWN:
        return True
    if record.vid in MTK_VIDS or (record.vid == 0x0FCE and record.pid in SONY_BROM_PIDS):
        return True
    low = f"{record.friendly_name} {record.manufacturer} {record.driver_provider}".lower()
    return any(tok in low for tok in ("mediatek", "mtk usb", "preloader", "da usb vcom"))


def build_usb_record(
    device_instance_id: str,
    *,
    parent_device_id: str = "",
    container_id: str = "",
    hardware_ids: Iterable[str] = (),
    compatible_ids: Iterable[str] = (),
    friendly_name: str = "",
    manufacturer: str = "",
    device_class_name: str = "",
    driver_name: str = "",
    driver_provider: str = "",
    driver_version: str = "",
    device_path: str = "",
    started: bool = True,
    problem_code: int = 0,
    driver_signed: bool | None = None,
) -> UsbInterfaceRecord:
    """Construct a normalized, mode-classified ``UsbInterfaceRecord``."""
    hw_tuple = tuple(x for x in hardware_ids if x)
    comp_tuple = tuple(x for x in compatible_ids if x)
    parsed = parse_usb_identifiers(device_instance_id, hw_tuple, comp_tuple, friendly_name)
    vid = int(parsed["vid"])
    pid = int(parsed["pid"])
    dev_cls = str(parsed["device_class"]) or device_class_name
    sub_cls = str(parsed["sub_class"])
    proto = str(parsed["protocol"])

    mode, source, confidence = classify_mtk_interface(
        vid,
        pid,
        device_class=dev_cls,
        sub_class=sub_cls,
        protocol=proto,
        friendly_name=friendly_name,
        compatible_ids=comp_tuple,
    )

    if problem_code == _CM_PROB_FAILED_INSTALL or (not started and not driver_name):
        conn_status = MtkConnectionStatus.DRIVER_MISSING
        drv_status = f"Missing (Code {problem_code})" if problem_code else "Missing"
    elif problem_code:
        conn_status = MtkConnectionStatus.DRIVER_ERROR
        drv_status = f"Error (Code {problem_code})"
    elif started:
        conn_status = MtkConnectionStatus.CONNECTED
        drv_status = "OK"
    else:
        conn_status = MtkConnectionStatus.UNKNOWN
        drv_status = "Stopped"

    return UsbInterfaceRecord(
        device_instance_id=device_instance_id,
        parent_device_id=parent_device_id,
        container_id=container_id,
        vid=vid,
        pid=pid,
        revision=str(parsed["revision"]),
        device_class=dev_cls,
        sub_class=sub_cls,
        protocol=proto,
        interface_number=parsed["interface_number"],  # type: ignore[arg-type]
        hardware_ids=hw_tuple,
        compatible_ids=comp_tuple,
        friendly_name=friendly_name.strip(),
        manufacturer=manufacturer.strip(),
        driver_name=driver_name.strip(),
        driver_provider=driver_provider.strip(),
        driver_version=driver_version.strip(),
        driver_status=drv_status,
        device_path=device_path.strip(),
        com_port=str(parsed["com_port"]),
        connection_status=conn_status,
        detected_mode=mode,
        driver_signed=driver_signed,
        problem_code=problem_code,
        detection_source=source,
        confidence=confidence,
    )


def _cm_read_prop(api, node: int, key_spec: tuple[str, int]) -> tuple[int, bytes]:
    guid_str, prop_id = key_spec
    key = _DevPropKey((ctypes.c_ubyte * 16)(*uuid.UUID(guid_str).bytes_le), prop_id)
    prop_type = ctypes.c_ulong()
    buf = ctypes.create_string_buffer(4096)
    size = ctypes.c_ulong(len(buf))
    res = api.CM_Get_DevNode_PropertyW(
        node, ctypes.byref(key), ctypes.byref(prop_type), buf, ctypes.byref(size), 0
    )
    if res != 0:
        return 0, b""
    return prop_type.value, buf.raw[: size.value]


def _cm_str(api, node: int, key_spec: tuple[str, int]) -> str:
    ptype, raw = _cm_read_prop(api, node, key_spec)
    if ptype != _DEVPROP_TYPE_STRING or not raw:
        return ""
    return raw.decode("utf-16-le", "replace").rstrip("\0").strip()


def _cm_str_list(api, node: int, key_spec: tuple[str, int]) -> tuple[str, ...]:
    ptype, raw = _cm_read_prop(api, node, key_spec)
    if ptype != _DEVPROP_TYPE_STRING_LIST or not raw:
        return ()
    text = raw.decode("utf-16-le", "replace")
    return tuple(item.strip() for item in text.split("\0") if item.strip())


def _cm_guid(api, node: int, key_spec: tuple[str, int]) -> str:
    ptype, raw = _cm_read_prop(api, node, key_spec)
    if ptype != _DEVPROP_TYPE_GUID or len(raw) != 16:
        return ""
    return f"{{{uuid.UUID(bytes_le=raw)}}}"


def _cm_parent_id(api, node: int) -> str:
    parent = ctypes.c_ulong()
    if api.CM_Get_Parent(ctypes.byref(parent), node, 0) != 0:
        return ""
    buf = ctypes.create_unicode_buffer(512)
    if api.CM_Get_Device_IDW(parent, buf, len(buf), 0) != 0:
        return ""
    return buf.value.strip()


def read_usb_records_native(enumerator: str = "USB") -> list[UsbInterfaceRecord]:
    """Enumerate present USB devices natively via Windows ``cfgmgr32``."""
    if sys.platform != "win32":
        raise OSError("Native cfgmgr32 USB enumeration is only available on Windows")
    api = ctypes.WinDLL("cfgmgr32")
    size = ctypes.c_ulong()
    result = 0
    for _attempt in range(5):
        if api.CM_Get_Device_ID_List_SizeW(ctypes.byref(size), enumerator, _PRESENT_FLAGS) != 0:
            raise OSError("CM_Get_Device_ID_List_SizeW failed")
        buf = ctypes.create_unicode_buffer(size.value + 1)
        result = api.CM_Get_Device_ID_ListW(enumerator, buf, size.value, _PRESENT_FLAGS)
        if result != 0x1A:
            break
    if result != 0:
        raise OSError(f"CM_Get_Device_ID_ListW failed with {result:#x}")

    records: list[UsbInterfaceRecord] = []
    for instance in buf[: size.value].split("\0"):
        if not instance:
            continue
        node = ctypes.c_ulong()
        if api.CM_Locate_DevNodeW(ctypes.byref(node), instance, 0) != 0:
            continue
        status, problem = ctypes.c_ulong(), ctypes.c_ulong()
        ok_status = api.CM_Get_DevNode_Status(ctypes.byref(status), ctypes.byref(problem), node, 0) == 0
        started = bool(ok_status and (status.value & _DN_STARTED) and not (status.value & _DN_HAS_PROBLEM))
        prob = int(problem.value) if (ok_status and (status.value & _DN_HAS_PROBLEM)) else 0
        friendly = _cm_str(api, node, _PROP_FRIENDLY) or _cm_str(api, node, _PROP_DESC)
        records.append(
            build_usb_record(
                instance,
                parent_device_id=_cm_parent_id(api, node),
                container_id=_cm_guid(api, node, _PROP_CONTAINER),
                hardware_ids=_cm_str_list(api, node, _PROP_HWIDS),
                compatible_ids=_cm_str_list(api, node, _PROP_COMPIDS),
                friendly_name=friendly,
                manufacturer=_cm_str(api, node, _PROP_MAKER),
                device_class_name=_cm_str(api, node, _PROP_CLASS),
                driver_name=_cm_str(api, node, _PROP_DRV_INF),
                driver_provider=_cm_str(api, node, _PROP_DRV_PROV),
                driver_version=_cm_str(api, node, _PROP_DRV_VER),
                device_path=_cm_str(api, node, _PROP_PDO),
                started=started,
                problem_code=prob,
            )
        )
    return records


def group_composite_sessions(records: Iterable[UsbInterfaceRecord]) -> dict[str, CompositeDeviceSession]:
    """Group sibling USB interfaces belonging to the same phone into one session each."""
    buckets: dict[str, list[UsbInterfaceRecord]] = {}
    for rec in records:
        if not is_mtk_relevant(rec):
            continue
        buckets.setdefault(rec.session_key, []).append(rec)

    sessions: dict[str, CompositeDeviceSession] = {}
    for key, items in buckets.items():
        ordered = sorted(
            items,
            key=lambda r: (
                _MODE_PRIORITY.get(r.detected_mode, 0),
                1 if r.com_port else 0,
                1 if r.connection_status is MtkConnectionStatus.CONNECTED else 0,
            ),
            reverse=True,
        )
        primary = ordered[0]
        if any(i.connection_status is MtkConnectionStatus.DRIVER_MISSING for i in ordered):
            agg_status = MtkConnectionStatus.DRIVER_MISSING
        elif any(i.connection_status is MtkConnectionStatus.DRIVER_ERROR for i in ordered):
            agg_status = MtkConnectionStatus.DRIVER_ERROR
        else:
            agg_status = primary.connection_status

        sessions[key] = CompositeDeviceSession(
            session_key=key,
            container_id=primary.container_id,
            parent_device_id=primary.parent_device_id,
            primary_interface=primary,
            interfaces=tuple(ordered),
            detected_mode=primary.detected_mode,
            connection_status=agg_status,
        )
    return sessions


class MtkUsbDetector:
    """Stateful MTK USB detector tracking connect, disconnect, and mode/interface transitions."""

    def __init__(self, enum_fn: Callable[[], list[UsbInterfaceRecord]] | None = None):
        self._enum_fn = enum_fn or read_usb_records_native
        self._active: dict[str, CompositeDeviceSession] = {}

    @property
    def active_sessions(self) -> dict[str, CompositeDeviceSession]:
        return dict(self._active)

    def poll(self) -> list[MtkUsbEvent]:
        current = group_composite_sessions(self._enum_fn())
        events: list[MtkUsbEvent] = []

        for key, prev in list(self._active.items()):
            if key not in current:
                events.append(MtkUsbEvent("Disconnected", prev, previous_mode=prev.detected_mode))

        for key, sess in current.items():
            prev = self._active.get(key)
            if prev is None:
                events.append(MtkUsbEvent("Connected", sess))
            elif (
                prev.detected_mode != sess.detected_mode
                or prev.primary_interface.vid_pid != sess.primary_interface.vid_pid
                or prev.com_ports != sess.com_ports
            ):
                changed_iface = UsbInterfaceRecord(
                    **{
                        **sess.primary_interface.__dict__,
                        "connection_status": MtkConnectionStatus.INTERFACE_CHANGED,
                    }
                )
                changed_sess = CompositeDeviceSession(
                    session_key=sess.session_key,
                    container_id=sess.container_id,
                    parent_device_id=sess.parent_device_id,
                    primary_interface=changed_iface,
                    interfaces=sess.interfaces,
                    detected_mode=sess.detected_mode,
                    connection_status=MtkConnectionStatus.INTERFACE_CHANGED,
                )
                events.append(
                    MtkUsbEvent("InterfaceChanged", changed_sess, previous_mode=prev.detected_mode)
                )

        self._active = current
        return events
