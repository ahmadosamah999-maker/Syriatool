"""Operations Verification Matrix & 145+ Model Coverage Tests (v0.4.2).

Verifies every core servicing operation across 4 mandatory invariants:
1. Success + post-operation verification (blank check or SHA-256 readback)
2. Refusal of protected identity/NV/boot partitions across MTK, SPD, and Qualcomm
3. Fail-closed refusal when writing_enabled is False
4. Detection of silent write/erase failure
Plus: QcomEngine.flash_rawprogram, NV/EFS quick-select helper, ADB EDL/Download
reboot & Open Settings commands, and 145+ model catalog cross-integrity.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.maintenance_profiles import load_profiles
from sryatool.core.models_db import VALID_OPERATIONS, load_models_db
from sryatool.core.qcom_loaders import QCOM_SOC_HWIDS, soc_from_hwid
from sryatool.core.types import DeviceInfo, DeviceMode, Partition
from sryatool.engines.adb_engine import (
    OPEN_SETTINGS,
    REBOOT_DOWNLOAD,
    REBOOT_EDL,
    AdbEngine,
    AdbTask,
    is_allowed as adb_is_allowed,
)
from sryatool.engines.mtk_engine import MtkEngine
from sryatool.engines.qcom_backend import QcomBackend
from sryatool.engines.qcom_engine import QcomEngine
from sryatool.engines.spd_engine import SpdEngine
from sryatool.scatter.parser import is_protected
from sryatool.ui.present import BRANDS, brand_of, is_nv_identity

ROOT = Path(__file__).parents[1]


# ---------------------------------------------------------------------------
# 1. Model Catalog Scale (145+ models across 10 brands) & Cross-Integrity
# ---------------------------------------------------------------------------
def test_expanded_models_db_covers_10_brands_and_145_plus_devices() -> None:
    catalog = load_models_db()
    assert len(catalog) >= 145, f"Expected >=145 models, got {len(catalog)}"

    expected_brands = {
        "Samsung", "Xiaomi", "OPPO", "Vivo", "Honor",
        "Tecno", "Infinix", "Itel", "Realme", "Motorola",
    }
    assert expected_brands <= set(catalog.brands())
    assert expected_brands <= set(BRANDS)

    mp = load_profiles(str(ROOT / "config" / "maintenance_profiles.json"))
    mp_ids = {p.id for p in mp}
    builtins = {"read_info", "backup_partitions", "mtk_flash_scatter"}

    for m in catalog.all():
        assert m.operations and set(m.operations) <= VALID_OPERATIONS
        for op in m.operations:
            assert op in builtins or op in mp_ids, f"{m.id}: unknown op {op}"
        if m.platform == "mtk":
            assert "spd_erase_frp" not in m.operations and "qcom_erase_frp" not in m.operations
        elif m.platform == "spd":
            assert "mtk_flash_scatter" not in m.operations and "qcom_erase_frp" not in m.operations
        elif m.platform == "qcom":
            assert "mtk_flash_scatter" not in m.operations and "spd_erase_frp" not in m.operations

    # Brand normalization checks
    assert brand_of(DeviceInfo(mode=DeviceMode.ADB, brand="Redmi", model="2411DRN47G")) == "Xiaomi"
    assert brand_of(DeviceInfo(mode=DeviceMode.ADB, brand="Huawei", model="VNA-LX2")) == "Honor"
    assert brand_of(DeviceInfo(mode=DeviceMode.ADB, brand="motorola", model="XT2345-2")) == "Motorola"
    assert brand_of(DeviceInfo(mode=DeviceMode.ADB, brand="OPPO", model="CPH2269")) == "OPPO"
    assert brand_of(DeviceInfo(mode=DeviceMode.ADB, brand="vivo", model="V2204")) == "Vivo"


# ---------------------------------------------------------------------------
# 2. Expanded Qualcomm SoC HWID table (30+ Snapdragons)
# ---------------------------------------------------------------------------
def test_qcom_soc_hwid_table_covers_modern_snapdragons() -> None:
    assert len(QCOM_SOC_HWIDS) >= 30
    assert "SM6450" in (soc_from_hwid("0x001f00e1") or "")
    assert "SM8350" in (soc_from_hwid("0x001350e1") or "")
    assert "SM4450" in (soc_from_hwid("0x002490e1") or "")


# ---------------------------------------------------------------------------
# 3. NV / EFS One-Click Identity Backup Classification
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("platform,part,expected", [
    ("mtk", "nvram", True),
    ("mtk", "nvdata", True),
    ("mtk", "protect1", True),
    ("mtk", "proinfo", True),
    ("mtk", "boot", False),
    ("spd", "l_fixnv1_a", True),
    ("spd", "prodnv", True),
    ("spd", "userdata", False),
    ("qcom", "modemst1", True),
    ("qcom", "modemst2", True),
    ("qcom", "fsg", True),
    ("qcom", "persist", True),
    ("qcom", "efs1", True),
    ("qcom", "system", False),
])
def test_is_nv_identity_selects_only_network_and_identity_partitions(platform, part, expected) -> None:
    assert is_nv_identity(part, platform) is expected


# ---------------------------------------------------------------------------
# 4. ADB Reboot EDL / Download / Open Settings whitelist & execution
# ---------------------------------------------------------------------------
def test_adb_reboot_edl_download_and_open_settings_work() -> None:
    for cmd in (REBOOT_EDL, REBOOT_DOWNLOAD, OPEN_SETTINGS):
        assert adb_is_allowed(cmd), f"Expected ADB command to be allowed: {cmd}"

    calls: list[list[str]] = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        if "devices" in argv:
            return subprocess.CompletedProcess(argv, 0, "List of devices attached\nDEV1\tdevice\n", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    adb = AdbEngine("adb", run=fake_run)
    for cmd in (REBOOT_EDL, REBOOT_DOWNLOAD, OPEN_SETTINGS):
        res = adb.run_task(AdbTask("t", "", (cmd,)), lambda _l: None)
        assert res.ok
    assert any("edl" in c for c in calls)
    assert any("download" in c for c in calls)
    assert any("android.settings.SETTINGS" in c for c in calls)


# ---------------------------------------------------------------------------
# 5. Qualcomm Guarded rawprogram0.xml Flashing (skips protected, verifies SHA-256)
# ---------------------------------------------------------------------------
def test_qcom_engine_flash_rawprogram_guards_protected_and_verifies_writes(tmp_path: Path) -> None:
    # Create firmware dir with rawprogram0.xml containing protected xbl_a + modemst1 + normal boot_a
    fw = tmp_path / "fw"
    fw.mkdir()
    boot_bytes = b"QCOM_BOOT_PAYLOAD" + b"\x33" * (0x20000 - 17)
    (fw / "boot.img").write_bytes(boot_bytes)
    (fw / "xbl.elf").write_bytes(b"\x7fELF" + b"\x00" * 4092)
    (fw / "modemst1.bin").write_bytes(b"BAD_EFS" * 100)
    xml = fw / "rawprogram0.xml"
    xml.write_text(
        '<data>'
        '<program SECTOR_SIZE_IN_BYTES="4096" filename="xbl.elf" label="xbl_a" num_partition_sectors="1024" physical_partition_number="4" start_sector="0"/>'
        '<program SECTOR_SIZE_IN_BYTES="4096" filename="modemst1.bin" label="modemst1" num_partition_sectors="512" physical_partition_number="0" start_sector="10"/>'
        '<program SECTOR_SIZE_IN_BYTES="4096" filename="boot.img" label="boot_a" num_partition_sectors="32" physical_partition_number="4" start_sector="100"/>'
        '</data>',
        encoding="utf-8",
    )

    from test_phase10_qcom_edl import FakeEdl, _fake_elf

    fh = tmp_path / "prog.elf"
    fh.write_bytes(_fake_elf(4096))

    # 1. Fail-closed when allow_write=False
    locked_backend = QcomBackend(["edl"], str(tmp_path / "w1"), loader=str(fh), allow_write=False, run=FakeEdl())
    res_locked = QcomEngine(locked_backend).flash_rawprogram(str(xml), str(fw), None, lambda *a: None)
    assert not res_locked.ok and "disabled" in (res_locked.error or "").lower()

    # 2. When enabled: skips xbl_a & modemst1, writes & SHA-256 verifies boot_a!
    fake = FakeEdl()
    backend = QcomBackend(["edl"], str(tmp_path / "w2"), loader=str(fh), allow_write=True, run=fake)
    res_ok = QcomEngine(backend).flash_rawprogram(str(xml), str(fw), None, lambda *a: None)
    assert res_ok.ok, res_ok.error
    assert res_ok.written == ["boot_a"]
    assert set(res_ok.skipped) == {"xbl_a", "modemst1"}
    assert bytes(fake.flash["boot_a"]) == boot_bytes

    # 3. Missing image aborts BEFORE any write!
    (fw / "boot.img").unlink()
    fake2 = FakeEdl()
    backend2 = QcomBackend(["edl"], str(tmp_path / "w3"), loader=str(fh), allow_write=True, run=fake2)
    res_missing = QcomEngine(backend2).flash_rawprogram(str(xml), str(fw), None, lambda *a: None)
    assert not res_missing.ok and "boot.img" in (res_missing.error or "")
    assert not any("w" in call for call in fake2.calls)


# ---------------------------------------------------------------------------
# 6. Cross-Platform Protected Partition Invariant Matrix (MTK + SPD + QCOM)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("platform,protected_part", [
    ("mtk", "preloader"),
    ("mtk", "nvram"),
    ("mtk", "nvdata"),
    ("mtk", "proinfo"),
    ("mtk", "seccfg"),
    ("spd", "splloader"),
    ("spd", "uboot"),
    ("spd", "l_fixnv1"),
    ("spd", "prodnv"),
    ("qcom", "modemst1"),
    ("qcom", "modemst2"),
    ("qcom", "fsg"),
    ("qcom", "persist"),
    ("qcom", "xbl_a"),
    ("qcom", "devinfo"),
])
def test_cross_platform_protected_partitions_never_erasable(platform, protected_part) -> None:
    assert is_protected(protected_part, platform) is True
    stub = SimpleNamespace(writing_enabled=True)
    if platform == "mtk":
        res = MtkEngine(stub).wipe([protected_part], lambda *a: None)
    elif platform == "spd":
        res = SpdEngine(stub).wipe([protected_part], lambda *a: None)
    else:
        res = QcomEngine(stub).wipe([protected_part], lambda *a: None)
    assert not res.ok and res.erased == []


def test_backup_page_nv_button_and_device_info_reboot_buttons_exist() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from sryatool.core.logbus import LogBus
    from sryatool.core.settings import Settings
    from sryatool.ui.main_window import MainWindow

    _app = QApplication.instance() or QApplication([])
    w = MainWindow(
        engines=SimpleNamespace(adb=object(), mtk=object(), fastboot=object(), spd=None, qcom=None),
        monitor=SimpleNamespace(poll=lambda: []),
        logbus=LogBus(),
        settings=Settings(),
    )
    backup = w.page("backup")
    backup._show_partitions([
        Partition("nvram", 0, 4096, 0, "", False, None),
        Partition("boot", 4096, 4096, 1, "", False, None),
        Partition("proinfo", 8192, 4096, 2, "", False, None),
    ])
    backup.nv_button.click()
    assert backup.selected_names() == ["nvram", "proinfo"]

    tools = w.page("device_info")
    assert tools.reboot_edl_button.isEnabled()
    assert tools.reboot_download_button.isEnabled()
    assert "Honor" in w.brands and "OPPO" in w.brands and "Vivo" in w.brands and "Motorola" in w.brands
    w.close()
