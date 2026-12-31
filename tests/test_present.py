"""UI decisions that need no Qt."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from sryatool.core.types import DeviceInfo, DeviceMode, Partition
from sryatool.detect.monitor import Connected, Disconnected
from sryatool.engines.mtk_engine import FlashResult
from sryatool.ui.present import (
    DevicePresence,
    EventFilter,
    describe_event,
    device_report,
    engine_for,
    info_lines,
    is_selectable,
    report_file_name,
    result_lines,
)
from sryatool.ui.strings import tr


def part(name, is_download=True, file_name="x.img"):
    return Partition(name=name, start=0, size=1, index=0, region="",
                     is_download=is_download, file_name=file_name)


@pytest.mark.parametrize("partition, selectable", [
    (part("boot"), True),
    (part("preloader"), False),
    (part("seccfg"), False),
    (part("userdata", is_download=False), False),
    (part("nvram", is_download=False), False),
    (part("nvram"), False),
    (part("vendor", file_name=None), False),
])
def test_partition_selection_rules(partition, selectable):
    assert is_selectable(partition) is selectable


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
    engines = SimpleNamespace(adb="adb", mtk="mtk", spd="spd", qcom="qcom")
    assert engine_for(DeviceMode.MTK_BROM, engines) == "mtk"
    assert engine_for(DeviceMode.MTK_PRELOADER, engines) == "mtk"
    assert engine_for(DeviceMode.SPD_DOWNLOAD, engines) == "spd"
    assert engine_for(DeviceMode.QUALCOMM_EDL, engines) == "qcom"
    # ADB phones have no listed ids, so unknown and "nothing seen" probe adb.
    for mode in (DeviceMode.ADB, DeviceMode.UNKNOWN, None):
        assert engine_for(mode, engines) == "adb"
    for mode in (DeviceMode.SAMSUNG_DOWNLOAD, DeviceMode.FASTBOOT):
        assert engine_for(mode, engines) is None
    # An engine that was not built (None at startup) is reported as absent.
    bare = SimpleNamespace(adb="adb", mtk="mtk")
    assert engine_for(DeviceMode.SPD_DOWNLOAD, bare) is None
    assert engine_for(DeviceMode.QUALCOMM_EDL, bare) is None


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
    assert "MT6765" in mtk and "EMMC 64GB" in mtk and f"{tr('hwcode')}: 0x766" in mtk
    for key in ("imei", "battery", "android_version", "build"):
        assert tr(key) not in mtk


HID = ((0x03, 0x01, 0x02),)
STORAGE = ((0x08, 0x06, 0x50),)
ADB_IF = ((0xFF, 0x42, 0x01),)


def peripheral(vid, interfaces=HID, usb_class=0):
    return Connected(DeviceMode.UNKNOWN, vid, 1, usb_class, interfaces)


def test_unrelated_device_events_do_not_change_the_target():
    """So they don't invalidate a read that is in progress."""
    presence = DevicePresence()
    assert presence.update(Connected(DeviceMode.ADB, 0x18D1, 1, 0, ADB_IF)) is True
    for event in (peripheral(2), Disconnected(2, 1),
                  peripheral(3, STORAGE), Disconnected(3, 1),
                  Connected(DeviceMode.UNKNOWN, 4, 1), Disconnected(4, 1)):
        assert presence.update(event) is False
    assert presence.mode is DeviceMode.ADB
    assert presence.update(Disconnected(0x18D1, 1)) is True


@pytest.mark.parametrize("event", [
    peripheral(1), peripheral(2, STORAGE), peripheral(3, (), usb_class=0x09)])
def test_peripherals_never_become_the_device(event):
    presence = DevicePresence()
    assert presence.update(event) is False
    assert presence.mode is None


def test_target_changes_when_another_phone_or_mode_takes_over():
    presence = DevicePresence()
    assert presence.update(Connected(DeviceMode.ADB, 1, 1)) is True
    assert presence.update(Connected(DeviceMode.ADB, 1, 1)) is False
    assert presence.update(Connected(DeviceMode.FASTBOOT, 1, 1)) is True
    assert presence.update(Connected(DeviceMode.ADB, 2, 2)) is True


def test_startup_keeps_recognized_phones_only():
    events = EventFilter()
    phone = Connected(DeviceMode.ADB, 5, 5, 0, ADB_IF)
    fingerprint = Connected(DeviceMode.UNKNOWN, 6, 6, 0, ((0xFF, 0, 0),))
    assert events([peripheral(1), fingerprint, phone]) == [phone]
    assert events([Disconnected(1, 1), Disconnected(6, 6)]) == []
    assert events([Disconnected(5, 5)]) == [Disconnected(5, 5)]


def test_later_unknown_phones_are_shown_and_peripherals_are_not():
    events = EventFilter()
    events([])
    odd_phone = Connected(DeviceMode.UNKNOWN, 7, 7, 0, ((0x06, 1, 1),))
    assert events([peripheral(1), odd_phone]) == [odd_phone]
    assert events([Disconnected(1, 1)]) == []


def test_hidden_device_can_become_visible_and_the_reverse():
    events = EventFilter()
    drive = Connected(DeviceMode.UNKNOWN, 8, 8, 0, STORAGE)
    phone = Connected(DeviceMode.ADB, 8, 8, 0, ADB_IF)
    assert events([drive]) == []
    assert events([phone]) == [phone]
    assert events([drive]) == [Disconnected(8, 8)]
    assert events([Disconnected(8, 8)]) == []


def test_result_lines():
    ok = result_lines(FlashResult(True, ["boot"], skipped=["preloader"]))
    assert ok[0] == tr("flash_ok") and "boot" in ok[1] and "preloader" in ok[2]
    assert result_lines(FlashResult(False, [], "boom")) == [
        f"{tr('flash_failed')}: boom"]


def test_device_report_is_dated_and_named_after_the_model():
    now = datetime(2026, 12, 28, 19, 45, 6)
    info = DeviceInfo(mode=DeviceMode.ADB, brand="samsung", model="SM-A145P/DS")
    report = device_report(["الطراز: SM-A145P/DS"], now)
    assert "2026-12-28 19:45" in report and "الطراز: SM-A145P/DS" in report
    assert report_file_name(info, now) == "Syriatool-SM-A145P-DS-20261228-1945.txt"
    assert report_file_name(DeviceInfo(mode=DeviceMode.MTK_BROM, chipset="MT6769"),
                            now) == "Syriatool-MT6769-20261228-1945.txt"
    assert report_file_name(DeviceInfo(mode=DeviceMode.ADB, model="هاتف"),
                            now) == "Syriatool-device-20261228-1945.txt"


def test_backup_default_leaves_out_only_user_data():
    from sryatool.ui.present import is_backup_default
    assert all(is_backup_default(name) for name in ("nvram", "proinfo", "boot", "super"))
    assert not any(is_backup_default(name) for name in ("userdata", "UserData", "cache"))


def test_size_text():
    from sryatool.ui.present import size_text
    assert size_text(512) == "1 KB"  # never shown as nothing
    assert size_text(5 * 1024 ** 2) == "5.0 MB"
    assert size_text(int(7.5 * 1024 ** 3)) == "7.5 GB"


def test_task_result_text_explains_every_reason_no_phone_was_used():
    from sryatool.engines.adb_engine import TaskResult
    from sryatool.ui.present import task_result_text
    assert task_result_text(TaskResult(True, 1)) == tr("task_ok")
    for status in ("none", "unauthorized", "offline", "several"):
        text = task_result_text(TaskResult(False, 0, status=status))
        assert tr(f"status_{status}") in text
    assert "boom" in task_result_text(TaskResult(False, 0, "boom"))


def test_reader_for_covers_the_modes_the_workspace_reads():
    from sryatool.ui.present import reader_for
    engines = SimpleNamespace(adb="adb", mtk="mtk", spd="spd", qcom="qcom",
                              fastboot="fastboot", samsung="samsung")
    for mode, name in ((DeviceMode.FASTBOOT, "fastboot"), (DeviceMode.SAMSUNG_DOWNLOAD, "samsung"),
                       (DeviceMode.MTK_BROM, "mtk"), (DeviceMode.ADB, "adb")):
        assert reader_for(mode, engines) == name


def test_fastboot_info_lines_show_the_product():
    lines = info_lines(DeviceInfo(mode=DeviceMode.FASTBOOT, model="k65v1",
                                  extra={"serial_no": "ABC"}))
    assert any("k65v1" in line for line in lines) and any("ABC" in line for line in lines)
