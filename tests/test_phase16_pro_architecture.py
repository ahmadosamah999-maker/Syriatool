"""Phase 16 (v0.5.1) tests:
1. SamsungEngine + SamsungFirmwareParser (.tar / .tar.md5 streaming MD5, Anti-Rollback BIT, EFS guard)
2. Unified FirmwareValidator (MTK Scatter, SPD PAC, QCOM rawprogram, Samsung Odin, unidentified device guard)
3. DeviceLockManager (blocks concurrent jobs on same device) + OperationRunner + VerificationReportStore
4. Honest ModelsDatabase test_status & strict_match_device (never equates two phones by SoC alone!)
"""

from __future__ import annotations

import hashlib
import io
import os
import struct
import tarfile
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.job_manager import (
    DeviceBusyError,
    DeviceLockManager,
    OperationRunner,
    VerificationReportStore,
)
from sryatool.core.models_db import load_models_db
from sryatool.core.pac_extractor import PAC_HEADER_SIZE, PAC_MAGIC
from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.engines.samsung_engine import SamsungEngine
from sryatool.firmware import (
    parse_samsung_archive,
    parse_samsung_package,
    validate_mtk_scatter,
    validate_qcom_rawprogram,
    validate_samsung_odin,
    validate_spd_pac,
    verify_tar_md5,
)
from sryatool.scatter.parser import is_protected


def _make_tar_md5(path: Path, members: dict[str, bytes], corrupt_md5: bool = False) -> Path:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name, data in members.items():
            ti = tarfile.TarInfo(name=name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    tar_bytes = buf.getvalue()
    md5 = hashlib.md5(tar_bytes).hexdigest()
    if corrupt_md5:
        md5 = "0" * 32
    footer = f"{md5}  {path.name[:-4]}\n".encode("ascii")
    path.write_bytes(tar_bytes + footer)
    return path


def _make_pac(path: Path, files: list[tuple[str, str, bytes]]) -> Path:
    hdr = bytearray(PAC_HEADER_SIZE)
    ver = "BP_R1".encode("utf-16-le")
    hdr[0:len(ver)] = ver
    prd = "Infinix_T606".encode("utf-16-le")
    hdr[52:52 + len(prd)] = prd
    struct.pack_into("<II", hdr, 1076, len(files), PAC_HEADER_SIZE)
    struct.pack_into("<I", hdr, 2116, PAC_MAGIC)
    f_struct = 2580
    data_start = PAC_HEADER_SIZE + len(files) * f_struct
    table = bytearray()
    blobs = bytearray()
    for fid, fname, payload in files:
        rec = bytearray(f_struct)
        struct.pack_into("<I", rec, 0, f_struct)
        rec[4:4 + len(fid) * 2] = fid.encode("utf-16-le")
        rec[516:516 + len(fname) * 2] = fname.encode("utf-16-le")
        off = data_start + len(blobs)
        struct.pack_into("<I", rec, 1540, len(payload))
        struct.pack_into("<I", rec, 1552, off)
        table.extend(rec)
        blobs.extend(payload)
    path.write_bytes(bytes(hdr + table + blobs))
    return path


def test_samsung_tar_md5_parser_anti_rollback_bit_and_efs_protection(tmp_path: Path) -> None:
    bl = _make_tar_md5(
        tmp_path / "BL_A145FXXU6CXA1_CL123.tar.md5",
        {"sboot.bin.lz4": b"SBOOT" * 64, "efs.img.lz4": b"BAD_EFS" * 32},
    )
    ap = _make_tar_md5(
        tmp_path / "AP_A145FXXU6CXA1_CL123.tar.md5",
        {"boot.img.lz4": b"BOOT" * 128, "super.img.lz4": b"SUPER" * 128},
    )

    # 1. Streaming MD5 passes & detects model SM-A145F, BIT 6, and excludes efs
    ok_md5, err = verify_tar_md5(bl)
    assert ok_md5 and err is None
    slot = parse_samsung_archive(bl)
    assert slot.slot == "BL" and slot.model_hint == "SM-A145F" and slot.bit_version == 6
    assert [e.partition_name for e in slot.protected_entries] == ["efs"]
    assert is_protected("sec_efs", "samsung") and is_protected("cpefs", "samsung")

    # 2. Valid 2-file package passes on BIT 6 device
    dev_bit6 = DeviceInfo(mode=DeviceMode.SAMSUNG_DOWNLOAD, brand="Samsung", model="SM-A145F", build="A145FXXU6CXA1")
    rep_ok = validate_samsung_odin([bl, ap], device_info=dev_bit6)
    assert rep_ok.ok, rep_ok.errors
    assert "efs" in rep_ok.excluded_protected and "boot" in rep_ok.writable_partitions

    # 3. Anti-Rollback BIT Guard blocks downgrading BIT 7 device to BIT 6 firmware!
    dev_bit7 = DeviceInfo(mode=DeviceMode.SAMSUNG_DOWNLOAD, brand="Samsung", model="SM-A145F", build="A145FXXU7DXB1")
    rep_rollback = validate_samsung_odin([bl, ap], device_info=dev_bit7)
    assert not rep_rollback.ok and any("Anti-Rollback" in e for e in rep_rollback.errors)

    # 4. Model mismatch guard blocks flashing A145F firmware onto A155F device!
    dev_other = DeviceInfo(mode=DeviceMode.SAMSUNG_DOWNLOAD, brand="Samsung", model="SM-A155F", build="A155FXXU3BXA1")
    rep_model = validate_samsung_odin([bl, ap], device_info=dev_other)
    assert not rep_model.ok and any("تطابق الطراز" in e for e in rep_model.errors)

    # 5. Corrupted .tar.md5 checksum is rejected!
    bad = _make_tar_md5(
        tmp_path / "CP_A145FXXU6CXA1.tar.md5",
        {"modem.bin": b"MODEM" * 32},
        corrupt_md5=True,
    )
    rep_bad = parse_samsung_package([bad])
    assert not rep_bad.ok and any("MD5" in e for e in rep_bad.errors)

    # 6. SamsungEngine fails-closed when writing is disabled
    eng = SamsungEngine()
    assert not eng.writing_enabled
    plan_locked = eng.plan_flash([bl, ap], device_info=dev_bit6)
    assert not plan_locked.ok
    eng.set_writing_enabled(True)
    plan_ok = eng.plan_flash([bl, ap], device_info=dev_bit6)
    assert plan_ok.ok and "efs" in plan_ok.excluded_protected


def test_unified_firmware_validator_across_mtk_spd_and_qcom(tmp_path: Path) -> None:
    # 1. MTK Scatter + unidentified device refusal
    fw_mtk = tmp_path / "mtk"
    fw_mtk.mkdir()
    (fw_mtk / "boot.img").write_bytes(b"BOOT" * 256)
    sc = fw_mtk / "MT6768_Android_scatter.txt"
    sc.write_text(
        "- general: MTK_PLATFORM_CFG\n"
        "  info:\n"
        "    - config_version: V1.1.2\n"
        "      platform: MT6768\n"
        "- partition_index: SYS0\n"
        "  partition_name: preloader\n"
        "  file_name: preloader.bin\n"
        "  is_download: true\n"
        "  linear_start_addr: 0x0\n"
        "  partition_size: 0x40000\n"
        "- partition_index: SYS1\n"
        "  partition_name: boot\n"
        "  file_name: boot.img\n"
        "  is_download: true\n"
        "  linear_start_addr: 0x40000\n"
        "  partition_size: 0x40000\n",
        encoding="utf-8",
    )
    rep_no_id = validate_mtk_scatter(sc, fw_mtk, device_info=None, require_device_identity=True)
    assert not rep_no_id.ok
    dev_mtk = DeviceInfo(mode=DeviceMode.MTK_BROM, chipset="MT6768", extra={"hwcode": "0x0707"})
    rep_mtk = validate_mtk_scatter(sc, fw_mtk, device_info=dev_mtk, require_device_identity=True)
    assert rep_mtk.ok and rep_mtk.writable_partitions == ("boot",) and "preloader" in rep_mtk.excluded_protected

    # 2. SPD PAC validation
    pac = _make_pac(
        tmp_path / "test.pac",
        [
            ("FDL", "fdl1.bin", b"\x01" * 1024),
            ("FDL2", "fdl2.bin", b"\x02" * 1024),
            ("SPLLoader", "u-boot-spl.bin", b"\x03" * 1024),
            ("Boot", "boot.img", b"\x04" * 2048),
        ],
    )
    rep_pac = validate_spd_pac(pac)
    assert rep_pac.ok and "Boot" in rep_pac.writable_partitions and "SPLLoader" in rep_pac.excluded_protected

    # 3. Qualcomm rawprogram validation
    fw_q = tmp_path / "qcom"
    fw_q.mkdir()
    (fw_q / "boot.img").write_bytes(b"QBOOT" * 128)
    xml = fw_q / "rawprogram0.xml"
    xml.write_text(
        '<data>'
        '<program filename="modemst1.bin" label="modemst1" num_partition_sectors="16" physical_partition_number="0" start_sector="0"/>'
        '<program filename="boot.img" label="boot_a" num_partition_sectors="16" physical_partition_number="4" start_sector="10"/>'
        '</data>',
        encoding="utf-8",
    )
    rep_q = validate_qcom_rawprogram(xml, fw_q)
    assert rep_q.ok and rep_q.writable_partitions == ("boot_a",) and "modemst1" in rep_q.excluded_protected


def test_device_lock_manager_and_verified_operation_runner(tmp_path: Path) -> None:
    locks = DeviceLockManager()
    store = VerificationReportStore(str(tmp_path / "reports" / "operations.jsonl"))
    runner = OperationRunner(locks=locks, store=store)

    # 1. Exclusive lock rejects concurrent operation on the same device
    locks.acquire("USB:0E8D:0003", "JOB-ACTIVE")
    with pytest.raises(DeviceBusyError):
        locks.acquire("USB:0E8D:0003", "JOB-CONFLICT")
    # Different device can still run concurrently
    locks.acquire("USB:1782:4D00", "JOB-OTHER")
    locks.release("USB:1782:4D00", "JOB-OTHER")

    busy_rep = runner.execute(
        operation="MTK Erase FRP",
        platform="mtk",
        device_key="USB:0E8D:0003",
        work=lambda: (True, True, "blank_check", "0x00 verified", (), None),
    )
    assert not busy_rep.ok and not busy_rep.fully_verified
    locks.release("USB:0E8D:0003", "JOB-ACTIVE")

    # 2. Sending commands WITHOUT verification evidence is rejected when require_verification=True!
    unverified = runner.execute(
        operation="MTK Flash",
        platform="mtk",
        device_key="USB:0E8D:0003",
        work=lambda: (True, False, "", "", ("preloader",), None),
        require_verification=True,
    )
    assert not unverified.ok and not unverified.fully_verified

    # 3. Verified operation succeeds, persists JSONL, and redacts any 15-digit IMEI!
    ok_rep = runner.execute(
        operation="ADB Read Info",
        platform="adb",
        device_key="SN:11358254",
        brand="Infinix",
        model="Infinix X6525D",
        connection_mode="ADB",
        work=lambda: (True, True, "telemetry_check", "Verified SN=11358254 IMEI=356938035643809", (), None),
    )
    assert ok_rep.ok and ok_rep.fully_verified
    saved = store.recent(10)
    assert len(saved) == 3
    assert "356938035643809" not in Path(store.path).read_text(encoding="utf-8")
    assert "[IMEI]" in Path(store.path).read_text(encoding="utf-8")


def test_models_db_honest_test_status_and_strict_non_soc_equivalence() -> None:
    catalog = load_models_db()

    # Infinix Smart 8 (X6525D) is marked hardware_verified (tested on real device)
    smart8 = catalog.get("infinix_smart_8")
    assert smart8 is not None
    assert smart8.test_status == "hardware_verified"
    assert smart8.engine == "UnisocEngine"

    # Exact model match -> high confidence, no manual confirmation needed
    exact = catalog.strict_match_device(
        DeviceInfo(mode=DeviceMode.ADB, brand="Infinix", model="Infinix X6525D")
    )
    assert exact.confidence == "exact_model" and not exact.requires_confirmation
    assert any(m.id == "infinix_smart_8" for m in exact.matches)

    # Chipset-only match (e.g. MT6768 BROM without model) -> NEVER claims exact compatibility!
    soc_only = catalog.strict_match_device(
        DeviceInfo(mode=DeviceMode.MTK_BROM, chipset="MT6768", extra={"hwcode": "0x0707"})
    )
    assert soc_only.confidence == "soc_candidates_only" and soc_only.requires_confirmation is True
    assert len(soc_only.matches) > 1


def test_samsung_download_branch_has_firmware_inspector_button() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from sryatool.core.logbus import LogBus
    from sryatool.core.settings import Settings
    from sryatool.ui.main_window import MainWindow

    _app = QApplication.instance() or QApplication([])
    w = MainWindow(
        engines=SimpleNamespace(
            adb=object(), mtk=object(), fastboot=object(), spd=None, qcom=None, samsung=SamsungEngine()
        ),
        monitor=SimpleNamespace(poll=lambda: []),
        logbus=LogBus(),
        settings=Settings(),
    )
    tools = w.page("device_info")
    assert tools.samsung_inspect_fw_button.isEnabled()
    w.close()
