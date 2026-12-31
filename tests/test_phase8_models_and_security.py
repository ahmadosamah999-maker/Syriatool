"""Phase 8 tests: Models DB (60 models), Security Inspector, and ModelsPage UI."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.models_db import VALID_OPERATIONS, load_models_db
from sryatool.core.security_inspector import (
    inspect_security,
    parse_mtk_security_flags,
    parse_samsung_bit,
)
from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.ui import strings
from sryatool.ui.present import BRANDS, brand_of


def test_models_db_loads_and_validates_all_models() -> None:
    catalog = load_models_db()
    assert len(catalog) >= 50
    for brand in ("Samsung", "Xiaomi", "Tecno", "Infinix", "Itel", "Realme"):
        assert brand in catalog.brands()
        assert brand in BRANDS
    for model in catalog.all():
        assert model.operations and set(model.operations) <= VALID_OPERATIONS
        assert model.connect_hint("ar") and model.connect_hint("en")
        assert model.security.notes("ar") and model.security.notes("en")
        if model.platform == "spd":
            assert "mtk_flash_scatter" not in model.operations
            assert model.loader["fdl1_addr"].startswith("0x")
            assert model.loader["fdl2_addr"].startswith("0x")
        if model.brand == "Samsung":
            assert not any(op.startswith("fastboot_") for op in model.operations)


def test_models_catalog_search_and_auto_device_matching() -> None:
    catalog = load_models_db()

    # Multi-word & alias searches
    a14 = catalog.search("samsung a145p")
    assert any(m.id == "samsung_sm_a145f" for m in a14)
    a70 = catalog.search("itel t603")
    assert any(m.id == "itel_a70" for m in a70)

    # Auto-match from ADB model alias
    info_a14 = DeviceInfo(mode=DeviceMode.ADB, brand="samsung", model="SM-A145P")
    matched = catalog.match_device(info_a14)
    assert len(matched) == 1 and matched[0].id == "samsung_sm_a145f"

    # Auto-match from SPD chipset + brand
    info_a70 = DeviceInfo(mode=DeviceMode.SPD_DOWNLOAD, brand="Itel", model="A665L", chipset="Unisoc T603")
    matched_spd = catalog.match_device(info_a70)
    assert len(matched_spd) == 1 and matched_spd[0].id == "itel_a70"

    # Redmi/Poco brand normalization in brand_of
    assert brand_of(DeviceInfo(mode=DeviceMode.ADB, brand="Redmi", model="23053RN02A")) == "Xiaomi"
    assert brand_of(DeviceInfo(mode=DeviceMode.ADB, brand="POCO", model="Poco C65")) == "Xiaomi"


@pytest.mark.parametrize("build,expected", [
    ("A145FXXU6CXA1", 6),
    ("TP1A.220624.014.A145FXXS4BWL2", 4),
    ("UP1A.231005.007.A155FXXU2BXB5", 2),
    ("A125FXXUABW11", 10),  # hex-style BIT A -> 10
    ("RANDOM_NON_SAMSUNG_BUILD", None),
    (None, None),
])
def test_parse_samsung_bit(build, expected) -> None:
    assert parse_samsung_bit(build) == expected


def test_security_inspector_flags_samsung_bit_lock_and_mtk_fuses() -> None:
    catalog = load_models_db()
    a14 = catalog.get("samsung_sm_a145f")
    assert a14 is not None

    # BIT 6 > max_supported_bit (4) -> restricted!
    info_bit6 = DeviceInfo(
        mode=DeviceMode.ADB,
        brand="samsung",
        model="SM-A145F",
        build="UP1A.231005.007.A145FXXU6CXA1",
        security_patch="2024-06-01",
    )
    rep = inspect_security(info=info_bit6, model=a14)
    assert rep.level == "restricted"
    assert rep.samsung_bit == 6
    assert any("BIT 6" in line for line in rep.details("ar"))
    assert any("eFuse" in line for line in rep.recommendations("en"))

    # MTK SBC/SLA/DAA log parser
    flags = parse_mtk_security_flags("Target config: SBC: True, SLA: True, DAA: True, SWJTAG: False")
    assert flags == {"SBC": True, "SLA": True, "DAA": True, "SWJTAG": False}
    info_mtk = DeviceInfo(
        mode=DeviceMode.MTK_BROM,
        chipset="MT6769",
        extra={"hwcode": "0x707", "security_flags": flags},
    )
    rep_mtk = inspect_security(info=info_mtk, model=catalog.get("xiaomi_redmi_9"))
    assert rep_mtk.level == "caution"
    assert rep_mtk.mtk_flags["SLA"] is True


def test_security_inspector_flags_qualcomm_vip_auth() -> None:
    # A VIP/auth Qualcomm model must be flagged caution and must say plainly that a
    # signed/authorized Firehose may be a vendor lock, not a tool fault.
    catalog = load_models_db()
    model = catalog.get("xiaomi_note_11")  # SM6225, auth_mode=firehose_vip_auth
    assert model is not None and model.security.auth_mode == "firehose_vip_auth"
    rep = inspect_security(model=model)
    assert rep.level == "caution"
    assert any("VIP" in line or "Auth" in line for line in rep.details("en"))
    assert any("vendor lock" in line for line in rep.recommendations("en"))
    assert any("الشركة" in line for line in rep.recommendations("ar"))


def test_models_page_ui_custom_operations_and_spd_auto_config(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from sryatool.core.logbus import LogBus
    from sryatool.core.settings import Settings
    from sryatool.ui.main_window import MainWindow

    _app = QApplication.instance() or QApplication([])
    saved = []
    mtk_models = []
    mtk = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None, set_model=mtk_models.append)
    spd = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None)
    engines = SimpleNamespace(adb=object(), mtk=mtk, fastboot=object(), spd=spd)

    w = MainWindow(
        engines=engines,
        monitor=SimpleNamespace(poll=lambda: []),
        logbus=LogBus(),
        settings=Settings(),
        on_settings=saved.append,
    )
    models_page = w.page("models")
    assert "models" in w.page_names()
    w.goto("models")
    assert w.current_page_name() == "models"

    # Clicking top brand tab filters ModelsPage
    w.brands["Itel"].click()
    assert models_page.brand_filter.currentData() == "Itel"

    # Selecting Itel A70 shows ONLY SPD operations (never MTK scatter flash)
    assert models_page.select_model("itel_a70") is True
    assert "spd_erase_frp" in models_page.op_buttons
    assert "mtk_flash_scatter" not in models_page.op_buttons
    assert "0x65000800" in models_page.loader_label.text()

    # Applying Itel A70 switches chip to SPD and auto-fills SPD FDL addresses in Settings!
    models_page.apply_button.click()
    assert w.chips["spd"].isChecked()
    assert w.page("settings").fdl1_addr.text() == "0x65000800"
    assert saved and saved[-1].spd_fdl1_addr == "0x65000800"

    # Selecting Samsung A145F switches chip to MTK and forwards model hint to mtk engine
    assert models_page.select_model("samsung_sm_a145f") is True
    assert "mtk_flash_scatter" in models_page.op_buttons
    assert "spd_erase_frp" not in models_page.op_buttons
    models_page.apply_button.click()
    assert w.chips["mtk"].isChecked()
    assert "SM-A145F" in mtk_models

    # Live security update auto-selects matched device & flags BIT 6
    rep = models_page.update_live_security(
        DeviceInfo(mode=DeviceMode.ADB, brand="samsung", model="SM-A145P", build="A145FXXU6CXA1")
    )
    assert rep.level == "restricted" and rep.samsung_bit == 6
    assert models_page.current_model().id == "samsung_sm_a145f"
    assert "BIT 6" in models_page.security_details.text()
    w.close()
