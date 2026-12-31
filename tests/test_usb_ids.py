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
    ([MTP], DeviceMode.MTP),  # a phone in photo-transfer, debugging off
    ([], DeviceMode.UNKNOWN),
])
def test_identify_mode_by_interface(interfaces, expected):
    assert identify_mode(0x18D1, 0x4EE7, 0, interfaces) == expected


@pytest.mark.parametrize("vid, pid", [
    (0x0E8D, 0x6000), (0x0E8D, 0x201D), (0x0E8D, 0x20FF), (0x0E8D, 0x3000),
    (0x1004, 0x6000), (0x22D9, 0x0006)])
def test_other_preloader_ids_yield_to_what_the_interfaces_say(vid, pid):
    assert identify_mode(vid, pid) == DeviceMode.MTK_PRELOADER
    assert identify_mode(vid, pid, 0, [MTP, ADB]) == DeviceMode.ADB


def test_known_flash_ids_win_over_the_interface():
    assert identify_mode(0x0E8D, 0x2000, 0, [ADB]) == DeviceMode.MTK_PRELOADER


def test_usb_database_provides_extended_modes_labels_and_vendors():
    from sryatool.detect.usb_ids import device_label, vendor_name
    assert identify_mode(0x1782, 0x4D01) == DeviceMode.SPD_DOWNLOAD
    assert identify_mode(0x2717, 0x9008) == DeviceMode.QUALCOMM_EDL
    assert identify_mode(0x04E8, 0x6601) == DeviceMode.SAMSUNG_DOWNLOAD
    assert identify_mode(0x2B4C, 0x2000) == DeviceMode.MTK_PRELOADER
    assert "BROM" in (device_label(0x0E8D, 0x0003) or "")
    assert vendor_name(0x04E8) == "Samsung"
    assert vendor_name(0x1782) == "Unisoc / SPD"


@pytest.mark.parametrize("pid", [0xF200, 0xD1E9, 0xD1E2, 0xD1EC, 0xD1DD])
def test_sony_brom_ids(pid):
    assert identify_mode(0x0FCE, pid) is DeviceMode.MTK_BROM


def test_ptp_phone_is_mtp_but_adb_wins_when_both_interfaces_are_present():
    assert identify_mode(0x2717, 0xFF48, 0x00, [MTP]) is DeviceMode.MTP
    assert identify_mode(0x2717, 0xFF48, 0x00, [MTP, ADB]) is DeviceMode.ADB
    assert identify_mode(0x18D1, 0x4EE1, 0x00, []) is DeviceMode.UNKNOWN  # no interface to go on
