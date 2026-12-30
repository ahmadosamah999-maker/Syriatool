"""Phase 20 (v0.5.6) DFT Pro Master Layout, Brand-Isolated Fastboot/Samsung Tools & Quick Model Picker."""

from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace

import pytest

from sryatool.engines.adb_engine import AdbTask
from sryatool.engines.fastboot_engine import FastbootEngine, is_allowed
from sryatool.engines.samsung_engine import SamsungEngine
from sryatool.ui.present import brand_profile


def test_real_global_fastboot_commands_allowed_and_dangerous_blocked() -> None:
    # Real Xiaomi & Huawei/Honor Fastboot commands allowed
    for cmd in (
        ("getvar", "anti"),
        ("oem", "get-product-model"),
        ("oem", "get-build-number"),
        ("oem", "get-bootinfo"),
        ("oem", "reboot-recovery"),
        ("oem", "frp-unlock", "{input}"),
        ("erase", "persistent"),
    ):
        assert is_allowed(cmd), f"Expected allowed: {cmd}"

    # Dangerous commands remain strictly blocked
    for bad in (
        ("oem", "erase_frp"),
        ("oem", "writeimei", "{input}"),
        ("erase", "nvram"),
        ("erase", "preloader"),
        ("flash", "boot", "x.img"),
    ):
        assert not is_allowed(bad), f"Expected blocked: {bad}"

    # Huawei FRP key is passed to fastboot and strictly masked in logs
    calls: list[list[str]] = []

    def fake_run(argv, timeout=15, **_kw):
        if argv[1:] == ["devices"]:
            return subprocess.CompletedProcess(argv, 0, "HW123\tfastboot\n", "")
        calls.append(argv[1:])
        return subprocess.CompletedProcess(argv, 0, "OKAY key SECRET1234567890", "")

    logs: list[str] = []
    eng = FastbootEngine("fastboot", run=fake_run)
    task = AdbTask("Huawei FRP", "", (("oem", "frp-unlock", "{input}"),), timeout=20)
    res = eng.run_task(task, logs.append, value="SECRET1234567890")
    assert res.ok
    assert calls == [["-s", "HW123", "oem", "frp-unlock", "SECRET1234567890"]]
    assert all("SECRET1234567890" not in l for l in logs)
    assert any("***" in l for l in logs)


def test_brand_profiles_strictly_isolate_xiaomi_and_huawei_fastboot_branches() -> None:
    assert brand_profile("Xiaomi").xiaomi_fastboot is True
    assert brand_profile("Xiaomi").huawei_fastboot is False
    assert brand_profile("Honor").huawei_fastboot is True
    assert brand_profile("Honor").xiaomi_fastboot is False
    for b in ("Samsung", "Infinix", "Tecno", "Itel", "OPPO", "Vivo", "Realme", "Motorola"):
        prof = brand_profile(b)
        assert prof.xiaomi_fastboot is False
        assert prof.huawei_fastboot is False


def test_dft_master_dock_layout_brand_isolation_and_quick_model_picker() -> None:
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

        # 1. DFT Pro Side Dock hosts BOTH Connection & Console in vertical splitter (no 140px crush!)
        assert w.dock_splitter.count() == 2
        assert w.dock_splitter.widget(0) is w.connection
        assert w.dock_splitter.widget(1) is w.console
        assert w.console.maximumHeight() > 500

        tools = w.page("device_info")

        # 2. Samsung has real Download Mode LOKE probe button & hides Xiaomi/Huawei Fastboot
        w.brands["Samsung"].click()
        assert not tools.mode_buttons["samsung"].isHidden()
        assert not tools.mode_buttons["samsung_dl"].isHidden()
        assert tools.mode_buttons["xiaomi_fb"].isHidden()
        assert tools.mode_buttons["huawei_fb"].isHidden()
        assert tools.samsung_dl_probe_button.isEnabled()
        assert tools.quick_model_combo.count() > 5

        # 3. Xiaomi exposes dedicated Xiaomi Fastboot branch (Anti-Rollback/FRP/Recovery) & hides Samsung/Huawei
        w.brands["Xiaomi"].click()
        assert not tools.mode_buttons["xiaomi_fb"].isHidden()
        assert tools.mode_buttons["huawei_fb"].isHidden()
        assert tools.mode_buttons["samsung"].isHidden()
        tools.mode_buttons["xiaomi_fb"].click()
        assert tools.branch_stack.currentWidget() is tools.xiaomi_fb_box
        assert tools.selected_operation() is tools.xiaomi_fb_info_button

        # 4. Honor exposes dedicated Honor/Huawei Fastboot Key branch & hides Xiaomi/Samsung/SPD
        w.brands["Honor"].click()
        assert not tools.mode_buttons["huawei_fb"].isHidden()
        assert tools.mode_buttons["xiaomi_fb"].isHidden()
        assert tools.mode_buttons["samsung"].isHidden()
        assert w._tabs["spd_hub"].isHidden()
        tools.mode_buttons["huawei_fb"].click()
        assert tools.branch_stack.currentWidget() is tools.huawei_fb_box
        assert tools.selected_operation() is tools.huawei_fb_info_button

        # 5. Infinix sees MTK 3 modes + SPD + ADB ONLY — zero Samsung/Xiaomi/Honor/QCOM!
        w.brands["Infinix"].click()
        assert tools.mode_buttons["xiaomi_fb"].isHidden()
        assert tools.mode_buttons["huawei_fb"].isHidden()
        assert tools.mode_buttons["samsung"].isHidden()
        assert w.chips["qcom"].isHidden()

        # 6. Inline Quick Model Selector switches platform automatically!
        w.brands["Itel"].click()
        assert tools.quick_model_combo.count() >= 5
        idx = next(
            (i for i in range(tools.quick_model_combo.count()) if "A70" in tools.quick_model_combo.itemText(i)),
            -1,
        )
        assert idx > 0
        tools.quick_model_combo.setCurrentIndex(idx)
        assert w.chips["spd"].isChecked()
    finally:
        w.close()
        app.setStyleSheet(before)
