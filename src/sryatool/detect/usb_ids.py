"""Identify a phone's mode from its USB identifiers."""

from sryatool.core.types import DeviceMode

_USB_MODES: dict[tuple[int, int], DeviceMode] = {
    (0x0E8D, 0x0003): DeviceMode.MTK_BROM,
    (0x0E8D, 0x2000): DeviceMode.MTK_PRELOADER,
    (0x0E8D, 0x2001): DeviceMode.MTK_PRELOADER,
    (0x1782, 0x4D00): DeviceMode.SPD_DOWNLOAD,
    (0x05C6, 0x9008): DeviceMode.QUALCOMM_EDL,
    (0x04E8, 0x685D): DeviceMode.SAMSUNG_DOWNLOAD,
}


def identify_mode(vid: int, pid: int, usb_class: int | None = None) -> DeviceMode:
    """Return the mode for a (vid, pid) pair, or UNKNOWN if it is not listed.

    ADB and Fastboot are told apart by USB class, which is not handled here:
    ``usb_class`` is accepted but not yet used.
    """
    return _USB_MODES.get((vid, pid), DeviceMode.UNKNOWN)
