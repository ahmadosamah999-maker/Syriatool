"""Merge libusb, Windows COM ports, and Windows WPD (MTP) snapshots cleanly.

Pure Python (no Qt, no OS calls). Ensures that:
* Booted phones in MTP/File-transfer mode (including Samsung and MediaTek devices
  whose Windows WPD driver hides them from libusb) are auto-detected immediately;
* ADB/Fastboot interfaces still take priority over MTP when USB debugging is on;
* Powered-off flash COM ports (MTK VCOM/Preloader, SPD Diag, Qualcomm 9008, Odin)
  are always surfaced even if libusb misses them.
"""

from __future__ import annotations

from collections.abc import Iterable

MTP_INTERFACE: tuple[int, int, int] = (0x06, 0x01, 0x01)


def parse_vid_pid(ids: str | None) -> tuple[int, int] | None:
    """Parse '04E8:6860' into (0x04E8, 0x6860), or None if invalid."""
    if not ids or ":" not in ids:
        return None
    left, _, right = ids.partition(":")
    if len(left) != 4 or len(right) != 4:
        return None
    try:
        vid, pid = int(left, 16), int(right, 16)
    except ValueError:
        return None
    return (vid, pid) if (vid > 0 and pid >= 0) else None


def merge_usb_sources(
    libusb_devices: Iterable[tuple],
    port_devices: Iterable[tuple] = (),
    wpd_devices: Iterable = (),
) -> list[tuple]:
    """Combine libusb, COM-port, and WPD (MTP) readings into UsbMonitor tuples."""
    merged: dict[tuple[int, int], tuple[int | None, tuple[tuple[int, int, int], ...]]] = {}
    order: list[tuple[int, int]] = []

    for entry in libusb_devices:
        vid, pid, usb_class, *rest = entry
        ifaces = tuple(rest[0]) if rest else ()
        key = (int(vid), int(pid))
        if key not in merged:
            order.append(key)
        merged[key] = (usb_class, ifaces)

    for entry in port_devices:
        vid, pid, usb_class, *rest = entry
        ifaces = tuple(rest[0]) if rest else ()
        key = (int(vid), int(pid))
        if key not in merged:
            order.append(key)
            merged[key] = (usb_class, ifaces)

    for dev in wpd_devices:
        if not getattr(dev, "working", False):
            continue
        parsed = parse_vid_pid(getattr(dev, "ids", None))
        if parsed is None:
            continue
        if parsed in merged:
            usb_class, ifaces = merged[parsed]
            if MTP_INTERFACE not in ifaces:
                merged[parsed] = (usb_class, (*ifaces, MTP_INTERFACE))
        else:
            order.append(parsed)
            merged[parsed] = (None, (MTP_INTERFACE,))

    return [(vid, pid, merged[(vid, pid)][0], merged[(vid, pid)][1]) for vid, pid in order]
