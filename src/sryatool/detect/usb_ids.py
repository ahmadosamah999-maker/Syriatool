"""Identify a phone's mode from its USB identifiers."""

from collections.abc import Sequence

from sryatool.core.types import DeviceMode

_USB_MODES: dict[tuple[int, int], DeviceMode] = {
    (0x0E8D, 0x0003): DeviceMode.MTK_BROM,
    (0x0E8D, 0x2000): DeviceMode.MTK_PRELOADER,
    (0x0E8D, 0x2001): DeviceMode.MTK_PRELOADER,
    (0x1782, 0x4D00): DeviceMode.SPD_DOWNLOAD,
    (0x05C6, 0x9008): DeviceMode.QUALCOMM_EDL,
    (0x04E8, 0x685D): DeviceMode.SAMSUNG_DOWNLOAD,
}

# Preloaders of some vendors (mtkclient's list). Android itself may use such an id, so
# an interface that says ADB or Fastboot wins.
_PRELOADER_LIKE = frozenset({
    (0x0E8D, 0x201D), (0x0E8D, 0x20FF), (0x0E8D, 0x3000), (0x0E8D, 0x6000),
    (0x1004, 0x6000), (0x22D9, 0x0006),
})

# (bInterfaceClass, bInterfaceSubClass, bInterfaceProtocol) of Android's own
# interfaces; every vendor uses them, whatever its vid/pid.
_INTERFACE_MODES: dict[tuple[int, int, int], DeviceMode] = {
    (0xFF, 0x42, 0x01): DeviceMode.ADB,
    (0xFF, 0x42, 0x03): DeviceMode.FASTBOOT,
}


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
        if triple in _INTERFACE_MODES:
            return _INTERFACE_MODES[triple]
    if (vid, pid) in _PRELOADER_LIKE:
        return DeviceMode.MTK_PRELOADER
    return DeviceMode.UNKNOWN
