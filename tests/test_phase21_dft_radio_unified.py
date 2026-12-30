"""Phase 21 (v0.5.7) tests: Exact DFT Pro pure QRadioButton operation list, merged ops & Segoe UI font."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from sryatool.engines.samsung_engine import SamsungEngine
from sryatool.ui.theme import STYLESHEET


def test_exact_dft_pro_font_and_radio_stylesheet() -> None:
    assert '"Segoe UI"' in STYLESHEET
    assert "font-size: 10pt" in STYLESHEET
    assert 'QRadioButton[opTile="true"]' in STYLESHEET
    assert 'QRadioButton[opTile="true"]::indicator:checked' in STYLESHEET
    assert "#StartBtn" in STYLESHEET and "#16a34a" in STYLESHEET


def test_all_operations_merged_as_pure_dft_radio_buttons_with_start_execution() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QRadioButton
    from sryatool.core.logbus import LogBus
    from sryatool.core.settings import Settings
    from sryatool.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    before = app.styleSheet()
    app.setStyleSheet(STYLESHEET)
    mtk = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None, set_transport=lambda _t: None)
    spd = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None)
    qcom = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None)
    w = MainWindow(
        engines=SimpleNamespace(
            adb=object(), mtk=mtk, fastboot=object(), spd=spd, qcom=qcom, samsung=SamsungEngine(),
        ),
        monitor=SimpleNamespace(poll=lambda: []),
        logbus=LogBus(),
        settings=Settings(),
    )
    try:
        w.show()
        app.processEvents()
        tools = w.page("device_info")

        # 1. Every operation item across ALL 10 branches is a clean QRadioButton (name + circle ONLY!)
        for br_key, items in tools._branch_buttons.items():
            assert items, f"Branch {br_key} has no operations"
            for item in items:
                assert isinstance(item, QRadioButton), f"{br_key}: expected QRadioButton, got {type(item)}"
                assert item.icon().isNull(), f"{br_key}: DFT radio item should show operation name ONLY"
                assert item.property("opTile") == "true"

        # 2. Merged MTK BROM branch contains ALL 8 operations (including Backup NV & Flash Scatter!)
        w.brands["Infinix"].click()
        app.processEvents()
        assert len(tools._branch_buttons["brom"]) == 8
        assert len(tools._branch_buttons["preloader"]) == 8
        tools.mtk_brom_flash_button.click()
        assert tools.selected_operation() is tools.mtk_brom_flash_button
        tools.start_button.click()
        assert w.current_page_name() == "mtk_flash"

        # 3. Merged SPD branch includes Wipe Cache & Backup NV directly in the radio list -> Start opens Backup!
        w.goto("device_info")
        w.brands["Itel"].click()
        app.processEvents()
        assert len(tools._branch_buttons["spd"]) == 6
        tools.spd_backup_button.click()
        assert tools.selected_operation() is tools.spd_backup_button
        tools.start_button.click()
        assert w.current_page_name() == "backup"

        # 4. Merged Samsung branch includes Battery/Recovery/Reboot & Download includes Exit Download
        w.goto("device_info")
        w.brands["Samsung"].click()
        assert len(tools._branch_buttons["samsung"]) == 8
        assert len(tools._branch_buttons["samsung_dl"]) == 4

        # 5. Merged Qualcomm branch includes Wipe Cache & Backup EFS; General ADB includes Fastboot Info/FRP
        assert len(tools._branch_buttons["qcom"]) >= 6
        assert len(tools._branch_buttons["adb"]) == 8
    finally:
        w.close()
        app.setStyleSheet(before)
