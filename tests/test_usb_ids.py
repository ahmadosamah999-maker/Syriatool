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
