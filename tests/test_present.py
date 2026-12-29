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
    assert tr("unrecognized_mode") in unknown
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
    "unauthorized", "offline", "none", "several", "timeout"])
def test_every_status_has_a_message_and_no_blank_fields(status):
    info = DeviceInfo(mode=DeviceMode.ADB, extra={"status": status})
    assert info_lines(info) == [tr(f"status_{status}")]


def test_a_connected_phone_without_adb_is_told_from_no_phone():
    info = DeviceInfo(mode=DeviceMode.ADB, extra={"status": "none"})
    assert info_lines(info, None) == [tr("status_none")]
    for mode in (DeviceMode.MTP, DeviceMode.UNKNOWN):
        assert info_lines(info, mode) == [tr("status_adb_off")]
    assert info_lines(info, DeviceMode.ADB) == [tr("status_adb_driver")]


def test_an_error_is_explained_without_the_engines_own_words():
    info = DeviceInfo(mode=DeviceMode.MTK_BROM, extra={
        "status": "error", "error": "mtk gpt did not finish in 180 s; reconnect"})
    assert info_lines(info) == [tr("err_mtk_wait")]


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
        f"{tr('flash_failed')}: {tr('err_unknown')}"]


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
    assert "E999" in task_result_text(TaskResult(False, 0, "boom"))


def test_no_text_is_defined_twice():
    """A repeated key silently replaces the first text."""
    import ast
    import inspect

    from sryatool.ui import strings
    tree = ast.parse(inspect.getsource(strings))
    keys = [k.value for node in ast.walk(tree) if isinstance(node, ast.Dict) for k in node.keys]
    assert sorted({k for k in keys if keys.count(k) > 1}) == []


def test_arabic_titles_and_links_start_in_arabic():
    """Text that starts with a Latin word is laid out from the left."""
    from sryatool.ui.strings import _STRINGS
    for key in ("section_adb_hint", "driver_usbdk", "driver_google"):
        assert "\u0600" <= _STRINGS[key][0][0] <= "\u06ff", key


def test_all_details_of_a_phone_are_shown_and_missing_ones_left_out():
    info = DeviceInfo(mode=DeviceMode.ADB, model="SM-A125F", extra={"seconds": 2.4, "details": {
        "hardware": "mt6765", "serial": "RZ8X", "uptime": "943165", "root": "no", "csc": ""}})
    lines = info_lines(info)
    assert lines[0] == f"{tr('read_title')} [ADB]"
    assert f"{tr('hardware')}: MT6765" in lines and f"{tr('serial')}: RZ8X" in lines
    assert f"{tr('uptime')}: 10d 21:59" in lines
    assert f"{tr('root')}: {tr('root_none')}" in lines
    assert lines[-1] == f"{tr('read_time')}: 00:02"
    assert not any(line.startswith(tr("csc")) for line in lines)


def test_phones_and_ports_are_named_for_their_boxes():
    from sryatool.detect.pnp import UsbDevice
    from sryatool.engines.adb_engine import AdbDevice
    from sryatool.ui.present import phone_label, port_labels
    assert phone_label(AdbDevice("RZ8X", "device", "SM-A125F", "a12nnxx")) == (
        "SM-A125F[a12nnxx]:RZ8X")
    assert phone_label(AdbDevice("RZ8X", "unauthorized")) == (
        f"RZ8X — {tr('state_unauthorized')}")
    other = UsbDevice("USB Serial (COM3)", "", "Ports", "x", "1", True, "1A86:7523")
    phone = UsbDevice("MediaTek USB Port (COM5)", "", "Ports", "x", "1", True, "0E8D:2000")
    bare = UsbDevice("", "", "", "", "", False, "0E8D:0003")
    mtp = UsbDevice("TECNO KL4", "", "WPD", "x", "1", True, "0E8D:201D")
    assert port_labels([other, mtp, phone, bare]) == [
        "MediaTek USB Port (COM5)", f"0E8D:0003 — {tr('no_driver')}", "USB Serial (COM3)"]


def test_key_lines_are_a_short_console_summary():
    from sryatool.ui.present import key_lines
    info = DeviceInfo(mode=DeviceMode.ADB, brand="samsung", model="SM-A145F",
                      android_version="14", imei="490154203237518",
                      extra={"details": {"soc_model": "MT6769V/CB", "serial": "R58N"}})
    lines = key_lines(info)
    assert f"{tr('chipset')}: MT6769V/CB" in lines
    assert f"{tr('serial')}: R58N" in lines
    assert any(line.startswith(tr("brand")) for line in lines)
    assert f"{tr('imei')}: 490154203237518" in lines
    assert len(lines) <= 6  # a summary, not the whole report
    mtk = key_lines(DeviceInfo(mode=DeviceMode.MTK_BROM, chipset="MT6765", storage="64GB"))
    assert f"{tr('chipset')}: MT6765" in mtk and f"{tr('storage')}: 64GB" in mtk
    assert key_lines(DeviceInfo(mode=DeviceMode.ADB)) == []  # nothing read yet


# --- live COM-port auto-detection ------------------------------------------

from sryatool.detect.pnp import UsbDevice
from sryatool.ui.present import PortWatch, com_port, is_flash_port


def _port(name, ids="", kind="Ports", maker=""):
    return UsbDevice(name=name, maker=maker, kind=kind, provider="",
                     version="", working=True, ids=ids)


def test_com_port_is_pulled_from_the_name():
    assert com_port("MediaTek USB Port (COM5)") == "COM5"
    assert com_port("SPRD U2S Diag (COM12)") == "COM12"
    assert com_port("no number here") == ""
    assert com_port("") == ""


def test_is_flash_port_spots_mediatek_and_spd_serial_ports():
    assert is_flash_port(_port("MediaTek USB Port (COM5)", ids="0E8D:2000"))
    assert is_flash_port(_port("MediaTek DA USB VCOM (COM7)", ids="0E8D:2001"))
    assert is_flash_port(_port("SPRD U2S Diag (COM12)", ids="1782:4D00"))
    assert is_flash_port(_port("Unisoc Download Port (COM9)", ids="AAAA:BBBB"))
    # Not a flash port: an unrelated serial adapter, or a non-port device.
    assert not is_flash_port(_port("USB Serial CH340 (COM3)", ids="1A86:7523"))
    assert not is_flash_port(_port("MediaTek Phone", ids="0E8D:2000", kind="WPD"))


def test_port_watch_announces_only_newly_appeared_flash_ports():
    watch = PortWatch()
    com5 = _port("MediaTek USB Port (COM5)", ids="0E8D:2000")
    mouse = _port("Mouse", ids="046D:0001", kind="HIDClass")
    assert watch.new_flash_ports([mouse]) == []                 # nothing relevant
    assert [d.name for d in watch.new_flash_ports([mouse, com5])] == [
        "MediaTek USB Port (COM5)"]
    assert watch.new_flash_ports([mouse, com5]) == []           # already announced
    assert watch.new_flash_ports([mouse]) == []                 # the port went away
    assert [d.name for d in watch.new_flash_ports([mouse, com5])] == [
        "MediaTek USB Port (COM5)"]                             # back: announced afresh
