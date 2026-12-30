"""Phase 14 (v0.4.4) tests:
1. Full ADB telemetry (platform/SoC, serial, bootloader lock) + Infinix X6525D auto-detection
2. Clean Arabic work-log formatting (no incomprehensible raw CLI dumps in Connection box)
3. Windows WPD native MTP YouTube/Chrome bridge + honest Android 14 rejection message
4. Brand-specialized workspaces & strict Mode Isolation ("تخصيص كل شركة بوضعيات مختلفة")
"""

from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace

import pytest

from sryatool.core.models_db import load_models_db
from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.engines.adb_engine import AdbEngine
from sryatool.engines.service_tools import (
    CHROME_URL,
    YOUTUBE_URL,
    open_youtube_or_chrome,
)
from sryatool.ui.present import (
    BRAND_PROFILES,
    brand_profile,
    format_work_line,
    info_lines,
    platform_from_adb_info,
)


def test_adb_reads_full_infinix_x6525d_telemetry_and_detects_unisoc_spd() -> None:
    getprop_out = (
        "[ro.product.brand]: [Infinix]\n"
        "[ro.product.model]: [Infinix X6525D]\n"
        "[ro.build.version.release]: [14]\n"
        "[ro.build.display.id]: [X6525D-F069Mlalblc-UGo-OP-261105V1292]\n"
        "[ro.build.version.security_patch]: [2026-10-05]\n"
        "[ro.board.platform]: [ums9230]\n"
        "[ro.serialno]: [1135825420001234]\n"
        "[ro.boot.flash.locked]: [1]\n"
    )
    battery_out = "Current Battery Service state:\n  level: 45\n"

    def fake_run(cmd, **_kwargs):
        args = tuple(cmd[1:])
        if args == ("get-state",):
            return subprocess.CompletedProcess(cmd, 0, "device\n", "")
        if args == ("shell", "getprop"):
            return subprocess.CompletedProcess(cmd, 0, getprop_out, "")
        return subprocess.CompletedProcess(cmd, 0, battery_out, "")

    info = AdbEngine("adb", run=fake_run).read_info()
    assert info.brand == "Infinix"
    assert info.model == "Infinix X6525D"
    assert info.extra.get("soc_platform") == "ums9230"
    assert info.extra.get("serial_no") == "1135825420001234"
    assert info.extra.get("bootloader_state") == "locked"
    assert platform_from_adb_info(info) == "spd"

    lines = "\n".join(info_lines(info))
    assert "ums9230" in lines and "1135825420001234" in lines

    # Also verifies model DB matches Infinix X6525D -> Infinix Smart 8 (Unisoc T606)
    matches = load_models_db().match_device(info)
    assert any(m.id == "infinix_smart_8" for m in matches)


def test_format_work_line_translates_raw_adb_commands_to_readable_steps() -> None:
    assert "إعداد" in (format_work_line("[1/5] adb shell settings put global setup_wizard_has_run 1") or "")
    assert "تثبيت" in (format_work_line(
        "[4/5] adb shell content insert --uri content://settings/secure --bind name:s:user_setup_complete --bind value:s:1"
    ) or "")
    assert "الشاشة الرئيسية" in (format_work_line(
        "[5/5] adb shell am start -c android.intent.category.HOME -a android.intent.action.MAIN"
    ) or "")
    assert "مفتوحة بالفعل" in (format_work_line(
        "Warning: Activity not started, its current task has been brought to the front"
    ) or "")
    assert format_work_line("Starting: Intent { act=android.intent.action.MAIN cat=[android.intent.category.HOME] }") is None
    # Battery output stays visible
    assert "level: 84" in (format_work_line("  level: 84") or "")


def test_mtp_youtube_launcher_uses_windows_wpd_bridge_and_reports_honest_rejection() -> None:
    # 1. WPD bridge succeeds
    calls: list[str] = []
    res_ok = open_youtube_or_chrome(
        YOUTUBE_URL,
        adb_engine=None,
        wpd_send_fn=lambda url, emit: (calls.append(url), (True, "Infinix X6525D"))[1],
    )
    assert res_ok.ok and calls == [YOUTUBE_URL]

    # 2. WPD finds device but Android 14 rejects MTP URL push -> honest clear Arabic explanation
    res_rej = open_youtube_or_chrome(
        CHROME_URL,
        adb_engine=None,
        wpd_send_fn=lambda url, emit: (False, "rejected:Infinix X6525D"),
        mtp_send_fn=lambda _u: False,
    )
    assert not res_rej.ok
    assert "MTP" in res_rej.summary and "Infinix X6525D" in res_rej.summary


def test_brand_profiles_specialize_chips_and_modes_per_manufacturer() -> None:
    assert brand_profile("Samsung").samsung_mode is True
    assert brand_profile("Samsung").meta_mode is False
    assert brand_profile("Infinix").samsung_mode is False
    assert brand_profile("Infinix").meta_mode is True
    assert "qcom" not in brand_profile("Infinix").chips
    assert "qcom" not in brand_profile("Tecno").chips
    assert "qcom" not in brand_profile("Itel").chips
    assert "spd" not in brand_profile("Honor").chips
    assert "qcom" in brand_profile("Xiaomi").chips
    assert len(BRAND_PROFILES) == 10


def test_ui_brand_specialization_and_mode_isolation_in_main_window() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from sryatool.core.logbus import LogBus
    from sryatool.core.settings import Settings
    from sryatool.ui.main_window import MainWindow

    _app = QApplication.instance() or QApplication([])
    mtk = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None, set_transport=lambda _t: None)
    spd = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None)
    qcom = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None)
    w = MainWindow(
        engines=SimpleNamespace(adb=object(), mtk=mtk, fastboot=object(), spd=spd, qcom=qcom),
        monitor=SimpleNamespace(poll=lambda: []),
        logbus=LogBus(),
        settings=Settings(),
    )
    tools = w.page("device_info")

    # 1. Default brand = Samsung -> Samsung *#0*#/Download visible, Transsion Meta HIDDEN!
    assert not tools.samsung_box.isHidden()
    assert tools.mtk_meta_box.isHidden()
    assert not w.chips["qcom"].isHidden()

    # 2. Switch to Infinix -> Samsung box HIDDEN, QCOM chip tab HIDDEN, all 3 MTK sub-tabs VISIBLE!
    w.brands["Infinix"].click()
    assert tools.samsung_box.isHidden()
    assert w.chips["qcom"].isHidden()
    assert not tools.mode_buttons["brom"].isHidden()
    assert not tools.mode_buttons["preloader"].isHidden()
    assert not tools.mode_buttons["meta"].isHidden()
    assert tools.branch_stack.currentWidget() is tools.mtk_brom_box

    # 3. Mode isolation sub-tab: click "Meta Mode" -> ONLY Meta Mode active in stack!
    tools.mode_buttons["meta"].click()
    assert tools.active_branch() == "meta"
    assert tools.branch_stack.currentWidget() is tools.mtk_meta_box

    # 4. Switch to Honor -> SPD chip tab HIDDEN, Samsung HIDDEN, Meta HIDDEN
    w.brands["Honor"].click()
    assert w.chips["spd"].isHidden()
    assert not w.chips["qcom"].isHidden()
    assert tools.samsung_box.isHidden() and tools.mtk_meta_box.isHidden()
    w.close()
