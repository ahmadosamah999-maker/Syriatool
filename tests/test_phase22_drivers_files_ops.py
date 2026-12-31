"""Phase 22 (v0.5.8) tests: Priority 1 Drivers Doctor -> Priority 2 Files/Loaders -> Priority 3 Verified QCOM Flash."""

from __future__ import annotations

import json
import os
import struct
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.drivers import DRIVER_CATALOG, audit_windows_drivers
from sryatool.core.job_manager import DeviceLockManager, VerificationReportStore
from sryatool.core.qcom_flash_worker import run_qcom_flash
from sryatool.core.readiness import evaluate_readiness, inspect_any_firmware
from sryatool.engines.qcom_engine import QcomEngine
from sryatool.engines.samsung_engine import SamsungEngine


def test_drivers_doctor_audits_installed_local_missing_and_pnp_problem_devices(tmp_path: Path) -> None:
    (tmp_path / "sprd_u2s_diag.inf").write_text("[Version]", encoding="utf-8")
    (tmp_path / "UsbDk_1.0.22_x64.msi").write_bytes(b"msi")

    def fake_run(argv, **_kw):
        cmd = " ".join(argv).lower()
        if "pnputil" in cmd:
            return subprocess.CompletedProcess(
                argv, 0,
                "Original Name : mediatek_vcom.inf\nProvider Name : MediaTek Inc.\n"
                "Original Name : ssudbus2.inf\nProvider Name : SAMSUNG Electronics\n",
                "",
            )
        if "sc query" in cmd:
            return subprocess.CompletedProcess(argv, 0, "SERVICE_NAME: UsbDk\nSTATE : 4 RUNNING\n", "")
        if "powershell" in cmd:
            broken = [{"name": "QHSUSB_BULK", "status": "Error", "id": "USB\\VID_05C6&PID_9008\\1", "code": 28}]
            return subprocess.CompletedProcess(argv, 0, json.dumps(broken), "")
        return subprocess.CompletedProcess(argv, 1, "", "")

    rep = audit_windows_drivers(str(tmp_path), run=fake_run, platform_name="win32")
    by_id = {c.spec.id: c for c in rep.checks}
    assert len(rep.checks) == len(DRIVER_CATALOG) == 6
    assert by_id["usbdk"].status == "installed"
    assert by_id["mtk_vcom"].status == "installed"
    assert by_id["samsung_usb"].status == "installed"
    assert by_id["spd_diag"].status == "local_ready"
    assert by_id["qcom_9008"].status == "problem" and "Code 28" in by_id["qcom_9008"].detail
    assert by_id["android_adb"].status == "missing"
    assert rep.is_platform_ready("mtk") is True
    assert rep.is_platform_ready("spd") is False
    assert rep.is_platform_ready("qcom") is False


def test_readiness_engine_evaluates_drivers_files_and_ops_and_inspects_any_firmware(tmp_path: Path) -> None:
    loaders = tmp_path / "loaders"
    (loaders / "brands" / "Itel" / "spd_fdl").mkdir(parents=True)
    (loaders / "brands" / "Itel" / "spd_fdl" / "fdl1.bin").write_bytes(b"\xAA" * 1024)
    (loaders / "brands" / "Itel" / "spd_fdl" / "fdl2.bin").write_bytes(b"\xBB" * 1024)

    store = VerificationReportStore(str(tmp_path / "ops.jsonl"))
    drv_rep = audit_windows_drivers(str(tmp_path), platform_name="linux")
    spd_eng = SimpleNamespace(writing_enabled=True)
    engines = SimpleNamespace(spd=spd_eng, mtk=None, qcom=None, report_store=store)

    r_spd = evaluate_readiness(
        brand="Itel", platform="spd", loaders_dir=str(loaders),
        driver_report=drv_rep, engines=engines,
    )
    assert r_spd.all_ready is True
    assert r_spd.spd_fdl_ready is True

    # Missing Qualcomm Firehose + missing engine flagged honestly
    r_qcom = evaluate_readiness(
        brand="Xiaomi", platform="qcom", loaders_dir=str(loaders),
        driver_report=drv_rep, engines=engines,
    )
    assert r_qcom.files_stage.state == "missing"
    assert r_qcom.ops_stage.state == "missing"

    # inspect_any_firmware validates Qualcomm rawprogram XML and excludes protected EFS/modemst1
    fw = tmp_path / "qfw"
    fw.mkdir()
    (fw / "boot.img").write_bytes(b"BOOT" * 64)
    (fw / "modemst1.bin").write_bytes(b"EFS" * 64)
    xml = fw / "rawprogram0.xml"
    xml.write_text(
        '<data>'
        '<program label="boot_a" filename="boot.img" num_partition_sectors="10" SECTOR_SIZE_IN_BYTES="4096"/>'
        '<program label="modemst1" filename="modemst1.bin" num_partition_sectors="4" SECTOR_SIZE_IN_BYTES="4096"/>'
        '</data>',
        encoding="utf-8",
    )
    fw_rep = inspect_any_firmware([xml])
    assert fw_rep.ok and fw_rep.platform == "qcom"
    assert "boot_a" in fw_rep.writable_partitions
    assert "modemst1" in fw_rep.excluded_protected


def test_run_qcom_flash_enforces_lock_guards_efs_and_saves_verified_report(tmp_path: Path) -> None:
    locks = DeviceLockManager()
    store = VerificationReportStore(str(tmp_path / "ops.jsonl"))

    class FakeQcomBackend:
        writing_enabled = True
        def __init__(self):
            self.written = []
        def write_partition(self, label, path, cb):
            self.written.append(label)
            cb(label, 100)
            return True

    fw = tmp_path / "qfw"
    fw.mkdir()
    (fw / "boot.img").write_bytes(b"BOOT" * 64)
    (fw / "modemst1.bin").write_bytes(b"EFS" * 64)
    xml = fw / "rawprogram0.xml"
    xml.write_text(
        '<data>'
        '<program label="boot_a" filename="boot.img" num_partition_sectors="10" SECTOR_SIZE_IN_BYTES="4096"/>'
        '<program label="modemst1" filename="modemst1.bin" num_partition_sectors="4" SECTOR_SIZE_IN_BYTES="4096"/>'
        '</data>',
        encoding="utf-8",
    )
    eng = QcomEngine(FakeQcomBackend())

    # Active lock blocks concurrent flash
    locks.acquire("qcom:default", "JOB-HOLD")
    busy = run_qcom_flash(
        eng, str(xml), str(fw), ["boot_a"], lambda *a: None, lambda _s: None,
        lock_manager=locks, report_store=store,
    )
    assert not busy.ok and "مشغول" in (busy.error or "")
    locks.release("qcom:default", "JOB-HOLD")

    # Real flash writes boot_a, skips protected modemst1, and records verified report!
    ok_res = run_qcom_flash(
        eng, str(xml), str(fw), ["boot_a", "modemst1"], lambda *a: None, lambda _s: None,
        lock_manager=locks, report_store=store,
    )
    assert ok_res.ok and ok_res.written == ["boot_a"] and ok_res.skipped == ["modemst1"]
    recs = store.recent(10)
    assert len(recs) == 2
    assert recs[-1]["ok"] is True and recs[-1]["verified"] is True
    assert recs[-1]["platform"] == "qcom" and recs[-1]["excluded_protected"] == ["modemst1"]


def test_readiness_center_tab_and_qcom_xml_flash_dialog_in_ui(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from sryatool.core.logbus import LogBus
    from sryatool.core.settings import Settings
    from sryatool.ui.main_window import MainWindow
    from sryatool.ui.pages.readiness_center import QcomXmlFlashDialog

    app = QApplication.instance() or QApplication([])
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
        assert "readiness" in w.page_names()
        w.goto("readiness")
        rc = w.page("readiness")
        rc.configure(str(tmp_path), str(tmp_path))
        assert rc.scan_drivers_button.isEnabled()
        assert rc.validate_fw_button.isEnabled()
        assert rc.qcom_xml_flash_button.isEnabled()

        # QcomXmlFlashDialog locks protected EFS/modemst1 partitions automatically
        fw = tmp_path / "qfw"
        fw.mkdir()
        (fw / "boot.img").write_bytes(b"BOOT" * 32)
        (fw / "efs.bin").write_bytes(b"EFS" * 32)
        xml = fw / "rawprogram0.xml"
        xml.write_text(
            '<data>'
            '<program label="boot_a" filename="boot.img" num_partition_sectors="4" SECTOR_SIZE_IN_BYTES="4096"/>'
            '<program label="modemst1" filename="efs.bin" num_partition_sectors="4" SECTOR_SIZE_IN_BYTES="4096"/>'
            '</data>',
            encoding="utf-8",
        )
        dlg = QcomXmlFlashDialog(w.engines, w.logbus, w)
        assert dlg.load_xml(str(xml)) is True
        assert dlg.selected_labels() == ["boot_a"]
        assert dlg.flash_button.isEnabled()
        dlg.close()
    finally:
        w.close()


def _mtk_loaders_with_da(tmp_path: Path) -> str:
    """A loaders dir holding a valid DA for MT6765 (0x0766) and its index."""
    loaders = tmp_path / "loaders"
    da = loaders / "MT6765" / "DA_6765.bin"
    da.parent.mkdir(parents=True)
    da.write_bytes(b"MTK_DOWNLOAD_AGENT" + b"\x00" * 4096)
    (loaders / "compatibility.json").write_text(
        json.dumps({"entries": [{"platform": "MT6765", "da": "MT6765/DA_6765.bin"}]}),
        encoding="utf-8",
    )
    return str(loaders)


def test_readiness_per_chip_loader_ready_and_missing(tmp_path: Path) -> None:
    loaders = _mtk_loaders_with_da(tmp_path)

    # Chip read live -> the loader for THIS chip (MT6765 / 0x766) is present -> files ready.
    r_ready = evaluate_readiness(
        brand="Xiaomi", platform="mtk", loaders_dir=loaders, chip_hwcode=0x0766,
    )
    assert r_ready.loader_resolution == "ready"
    assert r_ready.files_stage.state == "ready"
    assert "0x766" in r_ready.files_stage.title("ar")

    # A different chip with no matching loader -> files stage flips to missing per-chip.
    r_missing = evaluate_readiness(
        brand="Xiaomi", platform="mtk", loaders_dir=loaders, chip_hwcode=0x0707,
    )
    assert r_missing.loader_resolution == "missing"
    assert r_missing.files_stage.state == "missing"
    assert any("0x707" in h for h in r_missing.action_hints)


def test_readiness_without_chip_info_is_unchanged(tmp_path: Path) -> None:
    # Backward compatibility: no chip identifiers -> no per-chip override, status stays "".
    loaders = _mtk_loaders_with_da(tmp_path)
    r = evaluate_readiness(brand="Xiaomi", platform="mtk", loaders_dir=loaders)
    assert r.loader_resolution == ""
    assert r.files_stage.state == "ready"  # falls back to the broad DA-count logic
