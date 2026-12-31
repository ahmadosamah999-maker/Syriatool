"""Identify a phone's mode, vendor and label from its USB identifiers.

Loads the extensible database in ``config/usb_devices.json`` with a built-in
fallback so detection still works even if the config file is absent or modified.
"""

import json
import os
import sys
from collections.abc import Sequence

from sryatool.core.types import DeviceMode

_BUILTIN_USB_MODES: dict[tuple[int, int], DeviceMode] = {
    (0x0E8D, 0x0003): DeviceMode.MTK_BROM,
    (0x0E8D, 0x2000): DeviceMode.MTK_PRELOADER,
    (0x0E8D, 0x2001): DeviceMode.MTK_PRELOADER,
    (0x0FCE, 0xF200): DeviceMode.MTK_BROM,  # Sony, from mtkclient's list
    (0x0FCE, 0xD1E9): DeviceMode.MTK_BROM,
    (0x0FCE, 0xD1E2): DeviceMode.MTK_BROM,
    (0x0FCE, 0xD1EC): DeviceMode.MTK_BROM,
    (0x0FCE, 0xD1DD): DeviceMode.MTK_BROM,
    (0x1782, 0x4D00): DeviceMode.SPD_DOWNLOAD,
    (0x05C6, 0x9008): DeviceMode.QUALCOMM_EDL,
    (0x04E8, 0x685D): DeviceMode.SAMSUNG_DOWNLOAD,
}

# Preloaders of some vendors (mtkclient's list). Android itself may use such an id, so
# an interface that says ADB or Fastboot wins.
_BUILTIN_PRELOADER_LIKE: frozenset[tuple[int, int]] = frozenset({
    (0x0E8D, 0x201D), (0x0E8D, 0x20FF), (0x0E8D, 0x3000), (0x0E8D, 0x6000),
    (0x1004, 0x6000), (0x22D9, 0x0006),
})

# (bInterfaceClass, bInterfaceSubClass, bInterfaceProtocol) of Android's own
# interfaces; every vendor uses them, whatever its vid/pid.
_PTP_INTERFACE = (0x06, 0x01, 0x01)  # USB Still Image / PTP (phone in photo-transfer)

_INTERFACE_MODES: dict[tuple[int, int, int], DeviceMode] = {
    (0xFF, 0x42, 0x01): DeviceMode.ADB,
    (0xFF, 0x42, 0x03): DeviceMode.FASTBOOT,
}


def _default_db_path() -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    return os.path.join(base, "config", "usb_devices.json")


def _parse_hex(value) -> int:
    return value if isinstance(value, int) else int(str(value), 16)


def load_usb_database(path: str | None = None) -> tuple[
    dict[tuple[int, int], DeviceMode],
    frozenset[tuple[int, int]],
    dict[tuple[int, int], str],
    dict[int, str],
]:
    """Read ``config/usb_devices.json``; falls back to built-in tables on error."""
    modes = dict(_BUILTIN_USB_MODES)
    preloader = set(_BUILTIN_PRELOADER_LIKE)
    labels: dict[tuple[int, int], str] = {}
    vendors: dict[int, str] = {}
    db_path = path or _default_db_path()
    try:
        with open(db_path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return modes, frozenset(preloader), labels, vendors
    if not isinstance(data, dict):
        return modes, frozenset(preloader), labels, vendors

    for raw_vid, name in (data.get("vendors") or {}).items():
        try:
            vendors[_parse_hex(raw_vid)] = str(name)
        except ValueError:
            continue

    for entry in data.get("flash_modes") or []:
        try:
            key = (_parse_hex(entry["vid"]), _parse_hex(entry["pid"]))
            mode = DeviceMode[str(entry["mode"])]
        except (KeyError, ValueError, TypeError):
            continue
        modes[key] = mode
        if entry.get("label"):
            labels[key] = str(entry["label"])

    for entry in data.get("preloader_like") or []:
        try:
            key = (_parse_hex(entry["vid"]), _parse_hex(entry["pid"]))
        except (KeyError, ValueError, TypeError):
            continue
        preloader.add(key)
        if entry.get("label") and key not in labels:
            labels[key] = str(entry["label"])

    return modes, frozenset(preloader), labels, vendors


_USB_MODES, _PRELOADER_LIKE, _DEVICE_LABELS, _VENDORS = load_usb_database()


def identify_mode(
    vid: int,
    pid: int,
    usb_class: int | None = None,
    interfaces: Sequence[tuple[int, int, int]] = (),
) -> DeviceMode:
    """Return the mode of a device, or UNKNOWN if nothing identifies it.

    A listed (vid, pid) wins; otherwise any of the device's ``interfaces`` may
    identify ADB or Fastboot. ``usb_class`` (the device class) is not used:
    Android phones declare their class per interface.
    """
    if (vid, pid) in _USB_MODES:
        return _USB_MODES[(vid, pid)]
    for triple in interfaces:
        if triple in _INTERFACE_MODES:  # ADB/Fastboot win over everything below
            return _INTERFACE_MODES[triple]
    if (vid, pid) in _PRELOADER_LIKE:
        return DeviceMode.MTK_PRELOADER
    # A running phone with USB debugging off, in PTP ("Photo transfer") mode. True
    # MTP ("File transfer") is a vendor-specific interface that Windows reads over
    # WPD (the MTP Scan button); this only catches the PTP case libusb can see.
    if _PTP_INTERFACE in interfaces:
        return DeviceMode.MTP
    return DeviceMode.UNKNOWN


def device_label(vid: int, pid: int) -> str | None:
    """Human-readable label for a known USB device/mode, or None."""
    return _DEVICE_LABELS.get((vid, pid))


def vendor_name(vid: int) -> str | None:
    """Known manufacturer name for a USB Vendor ID, or None."""
    return _VENDORS.get(vid)
