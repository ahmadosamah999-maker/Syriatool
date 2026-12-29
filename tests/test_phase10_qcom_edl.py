"""Phase 10 tests: Qualcomm EDL 9008 engine, Firehose HWID/PK_HASH matching,
protected Qualcomm partitions (incl. persist/modemst/fsg), rawprogram XML,
72-model DB & Qualcomm UI wiring.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.maintenance_profiles import Profile, load_profiles
from sryatool.core.maintenance_service import CancelToken, MaintenanceService
from sryatool.core.models_db import load_models_db
from sryatool.core.qcom_loaders import (
    QcomLoaderError,
    find_firehose,
    import_firehose_folder,
    is_firehose_binary,
    load_firehose_index,
    normalize_hwid,
    soc_from_hwid,
)
from sryatool.core.security_inspector import inspect_security
from sryatool.core.settings import Settings
from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.detect.monitor import Connected
from sryatool.engines.mtk_engine import QCOM_SAFE_WIPE_PARTITIONS, unsafe_to_wipe
from sryatool.engines.qcom_backend import (
    QcomBackend,
    QcomError,
    parse_edl_gpt,
    parse_rawprogram_xml,
    parse_sahara_telemetry,
)
from sryatool.engines.qcom_engine import QcomEngine
from sryatool.scatter.parser import QCOM_PROTECTED_PARTITIONS, is_protected

ROOT = Path(__file__).parents[1]

_SAMPLE_SAHARA_AND_GPT = """\
Qualcomm Sahara / Firehose Client
HWID:               0x001b80e100000000 (MSM_ID:0x001b80e1)
PK_HASH:            0x1bebe3863a6781db4b01086063007334de9e5ca14971c7c4f4358ec9d79cda46
Serial:             0xabcdef12
Memory:             UFS
Lun 0:
frp:                Offset 0x0000000000100000, Length 0x0000000000080000, Flags 0x0
persist:            Offset 0x0000000000200000, Length 0x0000000002000000, Flags 0x0
modemst1:           Offset 0x0000000002200000, Length 0x0000000000200000, Flags 0x0
cache:              Offset 0x0000000002400000, Length 0x0000000000100000, Flags 0x0
userdata:           Offset 0x0000000003000000, Length 0x0000000000200000, Flags 0x0
metadata:           Offset 0x0000000003200000, Length 0x0000000000100000, Flags 0x0
Lun 4:
boot_a:             Offset 0x0000000000100000, Length 0x0000000000020000, Flags 0x0
xbl_a:              Offset 0x0000000000000000, Length 0x0000000000400000, Flags 0x0
"""


def _fake_elf(size: int = 4096) -> bytes:
    return b"\x7fELF" + b"\x02\x01\x01" + b"\x00" * (size - 7)


# ---------------------------------------------------------------------------
# 1. Qualcomm protected partitions & safe wipe separation (persist MUST be protected!)
# ---------------------------------------------------------------------------
def test_qcom_protected_partitions_protect_efs_modem_and_persist() -> None:
    for name in ("modemst1", "modemst2", "fsg", "fsc", "persist", "persist_a",
                 "xbl", "xbl_a", "xbl_config", "sbl1", "tz", "rpm", "devinfo", "efs1"):
        assert is_protected(name, "qcom") is True, f"{name} must be protected on qcom!"
    # On Qualcomm, FRP lives in frp / config (NOT persist!)
    assert "persist" not in QCOM_SAFE_WIPE_PARTITIONS
    assert unsafe_to_wipe(["persist"], "qcom") == ["persist"]
    assert unsafe_to_wipe(["modemst1"], "qcom") == ["modemst1"]
    assert unsafe_to_wipe(["frp", "config"], "qcom") == []
    assert not QCOM_PROTECTED_PARTITIONS & set(QCOM_SAFE_WIPE_PARTITIONS)
    # SPD keeps persist erasable (no regression!)
    assert is_protected("persist", "spd") is False
    assert unsafe_to_wipe(["persist", "frp"], "spd") == []


# ---------------------------------------------------------------------------
# 2. Firehose ELF validation, folder import & HWID/PK_HASH anti-guessing matcher
# ---------------------------------------------------------------------------
def test_firehose_import_validation_and_strict_hwid_pk_hash_matching(tmp_path: Path) -> None:
    src = tmp_path / "incoming"
    src.mkdir()
    pk_xiaomi = "1bebe3863a6781db4b01086063007334"
    pk_samsung = "99999999999999999999999999999999"

    # Two distinct OEM Firehose loaders for the SAME HWID (SM6225: 001b80e1)!
    (src / f"001b80e1_{pk_xiaomi}_fhprg_ufs.elf").write_bytes(_fake_elf(4096) + b"XIAOMI")
    (src / f"001b80e1_{pk_samsung}_fhprg_ufs.elf").write_bytes(_fake_elf(4096) + b"SAMSUNG")
    # Invalid Pandora / garbage file must be rejected
    (src / "0010a0e1_fake_pandora.elf").write_bytes(b"PND_SPRD" + b"\x00" * 2048)
    assert not is_firehose_binary(str(src / "0010a0e1_fake_pandora.elf"))

    loaders_dir = tmp_path / "loaders"
    imp = import_firehose_folder(str(src), str(loaders_dir))
    assert len(imp.added) == 2
    assert imp.not_firehose == 1

    entries = load_firehose_index(str(loaders_dir / "qualcomm" / "index.json"))
    assert len(entries) == 2

    # Exact (HWID + PK_HASH) resolves unambiguously to Xiaomi loader!
    m_xi = find_firehose(
        entries,
        hw_id="0x001b80e100000000",
        pk_hash=pk_xiaomi + "de9e5ca14971c7c4f4358ec9d79cda46",
    )
    assert m_xi is not None and pk_xiaomi in os.path.basename(m_xi.path)

    # Exact (HWID + PK_HASH) resolves unambiguously to Samsung loader!
    m_sm = find_firehose(entries, hw_id="0x001b80e1", pk_hash=pk_samsung)
    assert m_sm is not None and pk_samsung in os.path.basename(m_sm.path)

    # HWID alone WITHOUT PK_HASH MUST raise ambiguous — NEVER guess!
    with pytest.raises(QcomLoaderError, match="001b80e1"):
        find_firehose(entries, hw_id="0x001b80e1")

    assert normalize_hwid("0x001b80e100000000") == "001b80e1"
    assert "SM6225" in (soc_from_hwid("0x001b80e1") or "")


# ---------------------------------------------------------------------------
# 3. Sahara/GPT/rawprogram parsing + QcomBackend read_info, backup, erase & write
# ---------------------------------------------------------------------------
class FakeEdl:
    """Fake bkerler/edl CLI simulating Sahara probe, GPT, read, erase & write."""

    def __init__(self, erase_fails_silently: bool = False):
        self.calls: list[list[str]] = []
        self.erase_fails_silently = erase_fails_silently
        self.flash = {
            "frp": bytearray(b"\x55" * 0x80000),
            "cache": bytearray(b"\x44" * 0x100000),
            "modemst1": bytearray(b"EFS_IMEI_DATA" + b"\x11" * (0x200000 - 13)),
            "boot_a": bytearray(b"\xaa" * 0x20000),
        }

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        # Find command token
        if "printgpt" in argv:
            if "--loader" not in argv:
                # Sahara probe without loader returns HWID + PK_HASH and exits non-zero
                return subprocess.CompletedProcess(
                    argv, 1,
                    "HWID: 0x001b80e100000000\n"
                    "PK_HASH: 0x1bebe3863a6781db4b01086063007334de9e5ca14971c7c4f4358ec9d79cda46\n"
                    "Loader needed\n",
                )
            return subprocess.CompletedProcess(argv, 0, _SAMPLE_SAHARA_AND_GPT)
        if "r" in argv:
            idx = argv.index("r")
            part, out_path = argv[idx + 1].lower(), argv[idx + 2]
            Path(out_path).write_bytes(bytes(self.flash[part]))
            return subprocess.CompletedProcess(argv, 0, f"Read {part} OK\n")
        if "e" in argv:
            idx = argv.index("e")
            part = argv[idx + 1].lower()
            if not self.erase_fails_silently:
                self.flash[part] = bytearray(b"\x00" * len(self.flash[part]))
            return subprocess.CompletedProcess(argv, 0, f"Erased {part}\n")
        if "w" in argv:
            idx = argv.index("w")
            part, img_path = argv[idx + 1].lower(), argv[idx + 2]
            raw = Path(img_path).read_bytes()
            self.flash[part][:len(raw)] = raw
            return subprocess.CompletedProcess(argv, 0, f"Wrote {part}\n")
        return subprocess.CompletedProcess(argv, 0, "")


def test_qcom_backend_auto_matches_firehose_backs_up_efs_and_verifies_frp_erase(tmp_path: Path) -> None:
    # Prepare Firehose index with Xiaomi SM6225 loader
    src = tmp_path / "src_fh"
    src.mkdir()
    fh_name = "001b80e1_1bebe3863a6781db4b01086063007334_fhprg_ufs.elf"
    (src / fh_name).write_bytes(_fake_elf(4096))
    loaders_dir = tmp_path / "loaders"
    import_firehose_folder(str(src), str(loaders_dir))

    fake = FakeEdl()
    # Fail-closed by default!
    backend = QcomBackend(["edl"], str(tmp_path / "work"), loaders_dir=str(loaders_dir), run=fake)
    engine = QcomEngine(backend)
    assert engine.writing_enabled is False

    # 1. read_info auto-matches Firehose via Sahara HWID + PK_HASH!
    info = engine.read_info()
    assert info.mode is DeviceMode.QUALCOMM_EDL
    assert "SM6225" in (info.chipset or "")
    assert "UFS" in (info.storage or "")
    assert info.extra["hwid"] == "0x001b80e1"
    assert info.extra["loader_files"] == fh_name

    # 2. Backup EFS (modemst1) works even while writing is disabled!
    parts = engine.list_partitions()
    bk = engine.backup(parts, ["modemst1"], str(tmp_path / "backups"), lambda *a: None)
    assert bk.ok and len(bk.saved) == 1
    assert Path(bk.saved[0]).read_bytes().startswith(b"EFS_IMEI_DATA")

    # 3. Erasing while writing_enabled=False MUST fail!
    res_locked = engine.wipe(["frp"], lambda *a: None)
    assert not res_locked.ok and "disabled" in (res_locked.error or "")

    # 4. Enable writing -> FRP erase succeeds & verifies blank, while persist/modemst1 remain blocked!
    backend.set_writing_enabled(True)
    assert not engine.wipe(["persist"], lambda *a: None).ok
    assert not engine.wipe(["modemst1"], lambda *a: None).ok

    res_frp = engine.wipe(["frp", "config"], lambda *a: None)
    assert res_frp.ok and res_frp.erased == ["frp"] and res_frp.skipped == ["config"]

    # 5. Silent erase failure (data still non-blank) MUST be caught by read-back!
    silent_backend = QcomBackend(
        ["edl"], str(tmp_path / "work2"), loaders_dir=str(loaders_dir),
        allow_write=True, run=FakeEdl(erase_fails_silently=True),
    )
    res_silent = QcomEngine(silent_backend).wipe(["frp"], lambda *a: None)
    assert not res_silent.ok and "non-blank" in (res_silent.error or "")

    # 6. Write non-protected boot_a passes SHA-256 verify; write protected xbl_a is refused!
    boot_img = tmp_path / "boot.img"
    boot_img.write_bytes(b"ANDROID_BOOT_IMG" + b"\x77" * 4080)
    assert backend.write_partition("boot_a", str(boot_img), lambda *a: None) is True
    with pytest.raises(QcomError, match="protected"):
        backend.write_partition("xbl_a", str(boot_img), lambda *a: None)


def test_rawprogram_xml_parser_and_sahara_gpt_parsers() -> None:
    xml = (
        '<data>'
        '<program SECTOR_SIZE_IN_BYTES="4096" filename="boot.img" label="boot_a" '
        'num_partition_sectors="1024" physical_partition_number="4" start_sector="100"/>'
        '<program SECTOR_SIZE_IN_BYTES="4096" filename="" label="userdata" '
        'num_partition_sectors="5000" physical_partition_number="0" start_sector="200"/>'
        '</data>'
    )
    items = parse_rawprogram_xml(xml)
    assert len(items) == 1
    assert items[0].label == "boot_a" and items[0].lun == 4 and items[0].size_bytes == 1024 * 4096

    tel = parse_sahara_telemetry(_SAMPLE_SAHARA_AND_GPT)
    assert tel["hwid"] == "0x001b80e1" and tel["pk_hash"].startswith("1bebe386")
    table, luns = parse_edl_gpt(_SAMPLE_SAHARA_AND_GPT)
    assert "frp" in table and luns["frp"] == 0 and luns["boot_a"] == 4


# ---------------------------------------------------------------------------
# 4. Models DB (72+ models including Qualcomm) + Security Inspector + MaintenanceService
# ---------------------------------------------------------------------------
def test_qcom_models_in_catalog_and_security_inspector() -> None:
    catalog = load_models_db()
    assert len(catalog) >= 72
    qcom_models = catalog.search(platform="qcom")
    assert len(qcom_models) >= 12

    spes = catalog.get("xiaomi_note_11")
    assert spes is not None and spes.platform == "qcom" and "qcom_erase_frp" in spes.operations
    assert "mtk_flash_scatter" not in spes.operations and "spd_erase_frp" not in spes.operations

    # Auto-match connected Qualcomm EDL device by model or HWID
    matched = catalog.match_device(
        DeviceInfo(mode=DeviceMode.QUALCOMM_EDL, brand="Xiaomi", model="2201117TG")
    )
    assert len(matched) == 1 and matched[0].id == "xiaomi_note_11"

    # Security inspector flags Qualcomm VIP Firehose auth + displays PK_HASH
    rep = inspect_security(
        info=DeviceInfo(
            mode=DeviceMode.QUALCOMM_EDL,
            chipset="SM6225",
            extra={"hwid": "0x001b80e1", "pk_hash": "1bebe3863a6781db4b01086063007334"},
        ),
        model=spes,
    )
    assert rep.level == "caution"
    assert any("PK_HASH" in line for line in rep.details("ar"))


def test_qcom_maintenance_profiles_and_service_wiring(tmp_path: Path) -> None:
    profiles = load_profiles(str(ROOT / "config" / "maintenance_profiles.json"))
    qcom_ids = {p.id for p in profiles if p.platform == "qcom"}
    assert qcom_ids == {"qcom_erase_frp", "qcom_clear_cache", "qcom_reset_data"}

    fh = tmp_path / "prog.elf"
    fh.write_bytes(_fake_elf(4096))
    backend = QcomBackend(["edl"], str(tmp_path / "work"), loader=str(fh), allow_write=True, run=FakeEdl())
    service = MaintenanceService(SimpleNamespace(qcom=QcomEngine(backend)), poll_interval=0.01)
    service.on_event(Connected(DeviceMode.QUALCOMM_EDL, 0x05C6, 0x9008))
    assert service.connected() == "qcom"

    prof = next(p for p in profiles if p.id == "qcom_erase_frp")
    lines = []
    res = service.run(prof, "", CancelToken(), lines.append, lambda _p: None, lambda _ph: None, wait_timeout=5)
    assert res.ok, lines


def test_qcom_ui_tab_models_and_settings_wiring(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from sryatool.core.logbus import LogBus
    from sryatool.ui.main_window import MainWindow

    _app = QApplication.instance() or QApplication([])
    saved = []
    mtk = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None)
    spd = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None)
    qcom = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None)
    w = MainWindow(
        engines=SimpleNamespace(adb=object(), mtk=mtk, fastboot=object(), spd=spd, qcom=qcom),
        monitor=SimpleNamespace(poll=lambda: []),
        logbus=LogBus(),
        settings=Settings(),
        on_settings=saved.append,
    )
    assert "qcom" in w.chips
    # Switch to Qualcomm chip tab -> tools & backup switch to qcom
    w.chips["qcom"].click()
    assert w.chips["qcom"].isChecked()
    assert not w._tabs["backup"].isHidden()
    assert w.page("device_info").qcom_info_button.isEnabled()
    assert w.page("device_info").qcom_frp_button.isEnabled()

    # Selecting Xiaomi Note 11 in ModelsPage shows QCOM ops & applies UFS memory!
    mp = w.page("models")
    assert mp.select_model("xiaomi_note_11") is True
    assert "qcom_erase_frp" in mp.op_buttons
    assert "mtk_flash_scatter" not in mp.op_buttons
    mp.apply_button.click()
    assert w.chips["qcom"].isChecked()
    assert w.page("settings").qcom_memory.currentData() == "ufs"
    assert saved and saved[-1].qcom_memory == "ufs"
    w.close()
