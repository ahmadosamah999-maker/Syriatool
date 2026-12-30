"""Phase 18 (v0.5.4) UI layout, icon & brand isolation verification tests."""

from __future__ import annotations

import os
import re
from types import SimpleNamespace

import pytest

from sryatool.engines.samsung_engine import SamsungEngine
from sryatool.ui.present import BRANDS, BRAND_PROFILES, brand_profile


def test_every_brand_profile_has_valid_hex_accent_color() -> None:
    hex_re = re.compile(r"^#[0-9a-fA-F]{6}$")
    for b in BRANDS:
        prof = brand_profile(b)
        assert prof.name == b
        assert hex_re.fullmatch(prof.accent), f"{b}: invalid accent {prof.accent!r}"
    assert len(BRAND_PROFILES) == len(BRANDS)


def test_pro_ui_icons_brand_isolation_and_zero_button_overlap() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from sryatool.core.logbus import LogBus
    from sryatool.core.settings import Settings
    from sryatool.ui.main_window import MainWindow
    from sryatool.ui.theme import STYLESHEET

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

        # 1. Every Brand tab has a crisp non-null brand emblem icon
        for b, btn in w.brands.items():
            assert not btn.icon().isNull(), f"Brand {b} missing icon"

        # 2. Every Operation tab has an icon, and duplicate settings tab is hidden from tab_row
        for name, btn in w._tabs.items():
            assert not btn.icon().isNull(), f"Tab {name} missing icon"
        assert w._tabs["settings"].isHidden()
        w.goto("settings")
        assert w.current_page_name() == "settings"
        w.goto("device_info")

        # 3. Clean Brand Isolation: Honor has no SPD -> spd_hub tab hides cleanly; Itel -> spd_hub visible!
        w.brands["Honor"].click()
        assert w._tabs["spd_hub"].isHidden()
        assert w.chips["spd"].isHidden()
        assert not w.chips["qcom"].isHidden()

        w.brands["Itel"].click()
        assert not w._tabs["spd_hub"].isHidden()
        assert w.chips["qcom"].isHidden()

        # 4. Every sub-branch tab in DeviceInfoPage has an icon & active branch buttons have ZERO overlap!
        tools = w.page("device_info")
        for key, btn in tools.mode_buttons.items():
            assert not btn.icon().isNull(), f"Sub-branch {key} missing icon"

        w.brands["Infinix"].click()
        app.processEvents()
        active_box = tools.branch_stack.currentWidget()
        visible_btns = [b for b in active_box.findChildren(type(tools.wait_button)) if not b.isHidden()]
        assert len(visible_btns) >= 4
        for i, a in enumerate(visible_btns):
            ga = a.geometry()
            assert ga.width() > 40 and ga.height() >= 30
            for b in visible_btns[i + 1 :]:
                assert not ga.intersects(b.geometry()), f"Overlap between {a.text()} and {b.text()}"
    finally:
        w.close()
        app.setStyleSheet(before)
