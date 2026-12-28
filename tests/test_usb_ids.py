import pytest
from sryatool.detect.usb_ids import identify_mode
from sryatool.core.types import DeviceMode

@pytest.mark.parametrize("vid,pid,expected", [
    (0x0E8D, 0x0003, DeviceMode.MTK_BROM),
    (0x0E8D, 0x2000, DeviceMode.MTK_PRELOADER),
    (0x0E8D, 0x2001, DeviceMode.MTK_PRELOADER),
    (0x1782, 0x4D00, DeviceMode.SPD_DOWNLOAD),
    (0x05C6, 0x9008, DeviceMode.QUALCOMM_EDL),
    (0x04E8, 0x685D, DeviceMode.SAMSUNG_DOWNLOAD),
    (0x1234, 0x9999, DeviceMode.UNKNOWN),
])
def test_identify_mode(vid, pid, expected):
    assert identify_mode(vid, pid) == expected


ADB = (0xFF, 0x42, 0x01)
FASTBOOT = (0xFF, 0x42, 0x03)
MTP = (0x06, 0x01, 0x01)


@pytest.mark.parametrize("interfaces,expected", [
    ([ADB], DeviceMode.ADB),
    ([MTP, ADB], DeviceMode.ADB),  # composite: adb is rarely the only interface
    ([FASTBOOT], DeviceMode.FASTBOOT),
    ([(0xFF, 0x42, 0x02)], DeviceMode.UNKNOWN),
    ([MTP], DeviceMode.UNKNOWN),
    ([], DeviceMode.UNKNOWN),
])
def test_identify_mode_by_interface(interfaces, expected):
    assert identify_mode(0x18D1, 0x4EE7, 0, interfaces) == expected


def test_known_flash_ids_win_over_the_interface():
    assert identify_mode(0x0E8D, 0x2000, 0, [ADB]) == DeviceMode.MTK_PRELOADER
