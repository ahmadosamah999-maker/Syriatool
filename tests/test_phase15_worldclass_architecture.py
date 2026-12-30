"""Phase 15 (v0.5.0) tests:
1. Per-brand dedicated Loader Vault (Samsung / Infinix / Tecno / Itel / Xiaomi / etc.)
2. Dedicated Universal SPD / Unisoc Hub tab (SpdHubPage) for ALL SPD devices
3. Clean single-branch QStackedWidget workspace (zero clutter, distinct per-brand UI)
4. Samsung dedicated ADB & *#0*# branch + Download branch; Infinix/Tecno/Itel 3 MTK branches
5. Crystal-clear Arabic SoC & work-log formatting
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.brand_loaders import (
    brand_loader_dir,
    ensure_brand_loader_dirs,
    find_brand_spd_fdls,
    import_brand_loaders,
    scan_brand_loaders,
)
from sryatool.ui.present import brand_profile, format_soc_display


def test_per_brand_loader_vault_isolates_and_validates_loaders(tmp_path: Path) -> None:
    loaders_dir = tmp_path / "loaders"
    ensure_brand_loader_dirs(str(loaders_dir))
    assert (loaders_dir / "brands" / "Samsung" / "mtk_da").is_dir()
    assert (loaders_dir / "brands" / "Infinix" / "spd_fdl").is_dir()

    # Prepare a source folder with valid DA, Preloader, raw SPD FDL1/FDL2, Firehose & Pandora junk
    src = tmp_path / "src_infinix"
    src.mkdir()
    # Valid MTK DA with 0xDADA MT6768 entry
    da_hdr = bytearray(b"MTK_DOWNLOAD_AGENT".ljust(0x68, b"\x00"))
    da_hdr += (1).to_bytes(4, "little")
    rec = bytearray(0xDC)
    rec[0:2] = (0xDADA).to_bytes(2, "little")
    rec[2:4] = (0x0707).to_bytes(2, "little")
    (src / "DA_Infinix.bin").write_bytes(bytes(da_hdr + rec + b"\x00" * 512))
    (src / "preloader_x6831.bin").write_bytes(b"\x00" * 64 + b"MTK_BLOADER_INFO_v01" + b"\x00" * 512)
    (src / "fdl1.bin").write_bytes(b"\xEA\x00\x00\x00" * 256)
    (src / "fdl2.bin").write_bytes(b"\xEB\x00\x00\x00" * 256)
    (src / "bad_pandora_fdl1.bin").write_bytes(b"PND_SPRD_ENC" + b"\x00" * 1024)

    res = import_brand_loaders(str(src), str(loaders_dir), "Infinix")
    assert res.da_added == ["DA_Infinix.bin"]
    assert res.preloader_added == ["preloader_x6831.bin"]
    assert set(res.spd_fdl_added) == {"fdl1.bin", "fdl2.bin"}
    assert res.rejected_encrypted == ["bad_pandora_fdl1.bin"]

    # Infinix vault has its loaders; Samsung vault remains empty (strict per-brand isolation!)
    inv_inf = scan_brand_loaders(str(loaders_dir), "Infinix")
    inv_sam = scan_brand_loaders(str(loaders_dir), "Samsung")
    assert len(inv_inf.mtk_da) == 1 and len(inv_inf.preloader) == 1 and len(inv_inf.spd_fdl) == 2
    assert inv_sam.total == 0

    f1, f2 = find_brand_spd_fdls(str(loaders_dir), "Infinix", "T606")
    assert f1.endswith("fdl1.bin") and f2.endswith("fdl2.bin")
    assert brand_loader_dir(str(loaders_dir), "Infinix") in f1


def test_brand_profiles_define_default_branch_for_every_brand() -> None:
    assert brand_profile("Samsung").default_branch == "samsung"
    assert brand_profile("Infinix").default_branch == "brom"
    assert brand_profile("Itel").default_branch == "spd"
    assert brand_profile("Honor").default_branch == "preloader"


def test_format_soc_display_adds_human_readable_chip_family() -> None:
    assert "Unisoc / SPD" in format_soc_display("ums9230")
    assert "MediaTek" in format_soc_display("mt6768")
    assert "Qualcomm" in format_soc_display("SM6225")
    assert format_soc_display("") == ""


def test_worldclass_ui_brand_switching_subtabs_and_universal_spd_hub(tmp_path: Path) -> None:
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
    spd_hub = w.page("spd_hub")

    # 1. Universal SPD Hub exists as its own dedicated main tab!
    assert "spd_hub" in w.page_names()
    w.goto("spd_hub")
    assert w.current_page_name() == "spd_hub"
    assert spd_hub.preset_combo.count() >= 8
    assert spd_hub.read_info_button.isEnabled()
    assert spd_hub.frp_button.isEnabled()
    assert spd_hub.nv_backup_button.isEnabled()
    assert spd_hub.select_chip("T603") is True

    # 2. Samsung -> opens Samsung's dedicated ADB & *#0*# branch; NO Transsion Meta!
    w.goto("device_info")
    w.brands["Samsung"].click()
    assert tools.active_branch() == "samsung"
    assert tools.branch_stack.currentWidget() is tools.samsung_box
    assert not tools.mode_buttons["samsung"].isHidden()
    assert not tools.mode_buttons["samsung_dl"].isHidden()
    assert tools.mode_buttons["meta"].isHidden()
    assert tools.mode_buttons["adb"].isHidden()  # Samsung ADB lives inside Samsung branch!

    # 3. Infinix -> completely transforms workspace: NO Samsung, NO Qualcomm, 3 MTK sub-tabs!
    w.brands["Infinix"].click()
    assert tools.active_branch() == "brom"
    assert tools.branch_stack.currentWidget() is tools.mtk_brom_box
    assert tools.mode_buttons["samsung"].isHidden()
    assert tools.mode_buttons["samsung_dl"].isHidden()
    assert w.chips["qcom"].isHidden()
    assert not tools.mode_buttons["brom"].isHidden()
    assert not tools.mode_buttons["preloader"].isHidden()
    assert not tools.mode_buttons["meta"].isHidden()

    # Clicking Meta Mode switches the stack strictly to Meta Mode!
    tools.mode_buttons["meta"].click()
    assert tools.active_branch() == "meta"
    assert tools.branch_stack.currentWidget() is tools.mtk_meta_box

    # 4. Itel -> defaults directly to SPD / Unisoc!
    w.brands["Itel"].click()
    assert w.chips["spd"].isChecked()
    assert tools.active_branch() == "spd"
    assert tools.branch_stack.currentWidget() is tools.spd_box

    # 5. Honor -> NO SPD chip, NO Samsung, NO Meta!
    w.brands["Honor"].click()
    assert w.chips["spd"].isHidden()
    assert not w.chips["qcom"].isHidden()
    assert tools.mode_buttons["meta"].isHidden()
    assert tools.mode_buttons["samsung"].isHidden()
    w.close()
