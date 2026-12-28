"""UI decisions that need no Qt."""

from types import SimpleNamespace

import pytest

from sryatool.core.types import DeviceInfo, DeviceMode, Partition
from sryatool.detect.monitor import Connected, Disconnected
from sryatool.ui.present import (
    DevicePresence,
    describe_event,
    engine_for,
    info_lines,
    is_default_selected,
    is_selectable,
    without_startup_noise,
)
from sryatool.ui.strings import tr


def part(name, is_download=True, file_name="x.img"):
    return Partition(name=name, start=0, size=1, index=0, region="",
                     is_download=is_download, file_name=file_name)


@pytest.mark.parametrize("partition, normal, dead_boot, default", [
    (part("boot"), True, True, True),
    (part("preloader"), False, True, False),
    (part("seccfg"), False, True, False),
    (part("userdata", is_download=False), False, False, False),
    (part("nvram", is_download=False), False, False, False),
    (part("vendor", file_name=None), False, False, False),
])
def test_partition_selection_rules(partition, normal, dead_boot, default):
    assert is_selectable(partition, dead_boot=False) is normal
    assert is_selectable(partition, dead_boot=True) is dead_boot
    assert is_default_selected(partition) is default


def test_events_are_described_in_arabic_not_repr():
    text = describe_event(Connected(DeviceMode.MTK_BROM, 0x0E8D, 0x0003))
    assert tr("device_connected") in text and tr("mode_mtk_brom") in text
    assert "0E8D:0003" in text and "Connected(" not in text
    unknown = describe_event(Connected(DeviceMode.UNKNOWN, 1, 2))
    assert "الوضع غير معروف" in unknown and "unrecognized mode" in unknown
    assert tr("device_disconnected") in describe_event(Disconnected(1, 2))


def test_presence_prefers_a_known_mode_and_forgets_removed_devices():
    presence = DevicePresence()
    assert presence.mode is None
    presence.update(Connected(DeviceMode.UNKNOWN, 1, 1))
    assert presence.mode is DeviceMode.UNKNOWN
    presence.update(Connected(DeviceMode.MTK_BROM, 2, 2))
    presence.update(Connected(DeviceMode.UNKNOWN, 3, 3))
    assert presence.mode is DeviceMode.MTK_BROM
    presence.update(Disconnected(2, 2))
    assert presence.mode is DeviceMode.UNKNOWN
    presence.update(Disconnected(1, 1))
    presence.update(Disconnected(3, 3))
    assert presence.mode is None


def test_engine_matches_the_mode():
    engines = SimpleNamespace(adb="adb", mtk="mtk")
    assert engine_for(DeviceMode.MTK_BROM, engines) == "mtk"
    assert engine_for(DeviceMode.MTK_PRELOADER, engines) == "mtk"
    # ADB phones have no listed ids, so unknown and "nothing seen" probe adb.
    for mode in (DeviceMode.ADB, DeviceMode.UNKNOWN, None):
        assert engine_for(mode, engines) == "adb"
    for mode in (DeviceMode.QUALCOMM_EDL, DeviceMode.SPD_DOWNLOAD,
                 DeviceMode.SAMSUNG_DOWNLOAD, DeviceMode.FASTBOOT):
        assert engine_for(mode, engines) is None


@pytest.mark.parametrize("status", [
    "unauthorized", "offline", "none", "error", "timeout"])
def test_every_status_has_a_message_and_no_blank_fields(status):
    info = DeviceInfo(mode=DeviceMode.ADB, extra={"status": status})
    assert info_lines(info) == [tr(f"status_{status}")]


def test_error_detail_is_shown():
    info = DeviceInfo(mode=DeviceMode.MTK_BROM,
                      extra={"status": "error", "error": "no device"})
    assert "no device" in info_lines(info)[-1]


def test_adb_and_flash_mode_fields_differ():
    adb = "\n".join(info_lines(DeviceInfo(
        mode=DeviceMode.ADB, model="SM-A145", android_version="14", battery=80)))
    assert "SM-A145" in adb and "80%" in adb and tr("imei") in adb
    assert tr("chipset") not in adb

    mtk = "\n".join(info_lines(DeviceInfo(
        mode=DeviceMode.MTK_BROM, chipset="MT6765", storage="EMMC 64GB",
        extra={"hwcode": "0x766"})))
    assert "MT6765" in mtk and "EMMC 64GB" in mtk and "hwcode: 0x766" in mtk
    for key in ("imei", "battery", "android_version", "build"):
        assert tr(key) not in mtk


def test_unknown_devices_present_at_startup_are_ignored():
    mouse = Connected(DeviceMode.UNKNOWN, 1, 1)
    phone = Connected(DeviceMode.MTK_PRELOADER, 0x0E8D, 0x2000)
    assert without_startup_noise([mouse, phone]) == [phone]
