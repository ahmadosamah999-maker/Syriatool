"""Stage 1 regression tests: automatic MTP/WPD + COM merge, MTK MTP priority, and Chimera UI."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.detect.monitor import Connected, UsbMonitor
from sryatool.detect.usb_ids import identify_mode
from sryatool.detect.usb_merge import MTP_INTERFACE, merge_usb_sources, parse_vid_pid


def test_parse_vid_pid() -> None:
    assert parse_vid_pid("04E8:6860") == (0x04E8, 0x6860)
    assert parse_vid_pid("0e8d:201d") == (0x0E8D, 0x201D)
    assert parse_vid_pid("bad") is None
    assert parse_vid_pid("") is None


def test_wpd_mtp_auto_detects_samsung_and_booted_mtk_without_overriding_adb() -> None:
    wpd_sam = SimpleNamespace(ids="04E8:6860", working=True)
    wpd_mtk = SimpleNamespace(ids="0E8D:201D", working=True)
    wpd_broken = SimpleNamespace(ids="1234:5678", working=False)

    merged = merge_usb_sources([], [], [wpd_sam, wpd_broken])
    assert merged == [(0x04E8, 0x6860, None, (MTP_INTERFACE,))]
    assert identify_mode(0x04E8, 0x6860, None, merged[0][3]) is DeviceMode.MTP

    merged_mtk = merge_usb_sources([(0x0E8D, 0x201D, 0, ())], [], [wpd_mtk])
    assert identify_mode(0x0E8D, 0x201D, 0, merged_mtk[0][3]) is DeviceMode.MTP

    adb_if = (0xFF, 0x42, 0x01)
    merged_adb = merge_usb_sources([(0x04E8, 0x6860, 0, (adb_if,))], [], [wpd_sam])
    assert identify_mode(0x04E8, 0x6860, 0, merged_adb[0][3]) is DeviceMode.ADB

    merged_com = merge_usb_sources([], [(0x0E8D, 0x2000, None, ())], [])
    assert identify_mode(0x0E8D, 0x2000, None, merged_com[0][3]) is DeviceMode.MTK_PRELOADER


def test_usb_monitor_emits_mtp_connected_from_merged_wpd() -> None:
    wpd_phone = SimpleNamespace(ids="0E8D:201D", working=True)
    snaps = [[], merge_usb_sources([], [], [wpd_phone])]
    it = iter(snaps)
    mon = UsbMonitor(lambda: next(it))
    assert mon.poll() == []
    ev = mon.poll()
    assert len(ev) == 1 and isinstance(ev[0], Connected)
    assert ev[0].mode is DeviceMode.MTP and (ev[0].vid, ev[0].pid) == (0x0E8D, 0x201D)


def test_chimera_clean_waiting_screen_and_rich_device_card() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QGridLayout, QLabel
    from sryatool.ui.workspace import THEMES, WorkspaceWindow

    _app = QApplication.instance() or QApplication([])
    w = WorkspaceWindow()
    assert w._pages.currentIndex() == 0
    assert isinstance(w._ops_box, QGridLayout)

    w.handle_event(Connected(DeviceMode.UNKNOWN, 0x04E8, 0x6860))
    assert "Samsung" in w._found_label.text() and "04E8:6860" in w._found_label.text()

    w.handle_event(Connected(DeviceMode.ADB, 0x04E8, 0x6860))
    w.set_device_info(DeviceInfo(
        mode=DeviceMode.ADB,
        brand="samsung",
        model="SM-A145F",
        android_version="14",
        build="UP1A.231005.007.A145FXXU6CXA1",
        security_patch="2025-01-01",
        battery=88,
        extra={"bootloader_state": "locked", "serial_no": "R58TEST"},
    ))
    row_texts = " ".join(
        lbl.text()
        for i in range(w._rows_box.count())
        for lbl in w._rows_box.itemAt(i).widget().findChildren(QLabel)
    )
    assert "SM-A145F" in row_texts
    assert "BIT 6" in row_texts
    assert "2025-01-01" in row_texts
    assert "88%" in row_texts

    w.set_operation_busy(True)
    w.show_progress(42)
    assert w._progress_bar.value() == 42 and not w._progress_bar.isHidden()
    w.set_operation_busy(False)
    assert w._progress_bar.isHidden()
    for name in THEMES:
        w._set_theme(name)
        assert w._theme == name
