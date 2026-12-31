"""Phase 19 (v0.5.5) DFT Pro Dark UI, Single-Operation Isolation & Start Button tests."""

from __future__ import annotations

import ast
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.engines.samsung_engine import SamsungEngine
from sryatool.ui.theme import STYLESHEET

ROOT = Path(__file__).resolve().parents[1]


def test_dft_pro_dark_theme_and_diag_codes_reference() -> None:
    # Indigo Nebula redesign identity: deep slate background + indigo accent.
    assert "#0b0f1a" in STYLESHEET and "#6366f1" in STYLESHEET
    assert "#StartBtn" in STYLESHEET and "#16a34a" in STYLESHEET  # Start stays signature green
    assert 'opTile="true"' in STYLESHEET

    # Pure-Python check (works even without PySide6 installed in headless CI/Cloud Shell)
    tree = ast.parse((ROOT / "src" / "sryatool" / "ui" / "console.py").read_text(encoding="utf-8"))
    diag_codes = None
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "DIAG_CODES_REFERENCE":
            diag_codes = ast.literal_eval(node.value)
    assert diag_codes is not None and len(diag_codes) >= 10
    assert any("*#0*#" in code for _brand, code in diag_codes)


def test_dft_pro_start_button_isolates_operations_and_prevents_accidental_clicks() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QSplitter
    from sryatool.core.logbus import LogBus
    from sryatool.core.settings import Settings
    from sryatool.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    before = app.styleSheet()
    app.setStyleSheet(STYLESHEET)

    calls: list[str] = []
    adb = SimpleNamespace(
        read_info=lambda: (calls.append("adb_read"), None)[1],
        run_task=lambda *a: None,
    )
    mtk = SimpleNamespace(
        writing_enabled=True,
        cancel_read=lambda: None,
        set_transport=lambda _t: None,
    )
    spd = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None)
    w = MainWindow(
        engines=SimpleNamespace(
            adb=adb, mtk=mtk, fastboot=object(), spd=spd, qcom=None, samsung=SamsungEngine(),
        ),
        monitor=SimpleNamespace(poll=lambda: []),
        logbus=LogBus(),
        settings=Settings(),
    )
    try:
        w.show()
        app.processEvents()

        # 1. Resizable QSplitter body + Screenshot top button + Console Dial DIAG Codes tab
        assert w.findChild(QSplitter) is not None
        assert w.screenshot_button.isEnabled()
        w.console.diag_tab_button.click()
        assert w.console.stack.currentWidget() is w.console.diag_scroll
        w.console.live_tab_button.click()
        assert w.console.stack.currentWidget() is w.console.view

        # 2. Selecting an operation tile selects ONLY that single op and does NOT fire accidentally!
        tools = w.page("device_info")
        w.brands["Infinix"].click()
        app.processEvents()
        assert tools.start_button.objectName() == "StartBtn"
        assert tools.start_button.isEnabled()

        tools.mtk_frp_button.click()
        assert tools.mtk_frp_button.isChecked()
        assert not tools.wait_button.isChecked()
        assert tools.selected_operation() is tools.mtk_frp_button
        assert not tools.busy  # clicking tile ONLY selects; Start executes!

        # 3. Switching to another branch auto-selects its first enabled operation cleanly
        tools.mode_buttons["meta"].click()
        assert tools.selected_operation() is tools.mtk_meta_info_button
        assert tools.mtk_meta_info_button.isChecked()
        assert tools.start_button.isEnabled()

        # 4. Brand banner stays hidden for clean DFT Pro look; active op auto-selected
        w.brands["Samsung"].click()
        assert tools.selected_operation() is tools.samsung_adb_button
        assert tools.brand_banner.isHidden()
    finally:
        w.close()
        app.setStyleSheet(before)
