"""Phase 17 (v0.5.3) tests:
1. Live DeviceLockManager + VerificationReportStore wiring inside run_flash, run_backup, MaintenanceService
2. Pre-flight Android Sparse oversized/corrupt rejection BEFORE backup or flashing
3. Real SamsungDownloadBackend COM port scan & Odin LOKE handshake probe (read-only)
4. Graphical UI PipelineBar, MtkFlash Pre-Flight strip, LogsPage live Verification Audit table & SPD Hub PAC check
"""

from __future__ import annotations

import os
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.backup_worker import run_backup
from sryatool.core.flash_worker import run_flash
from sryatool.core.job_manager import DeviceLockManager, VerificationReportStore
from sryatool.core.maintenance_profiles import Profile
from sryatool.core.maintenance_service import CancelToken, MaintenanceService
from sryatool.core.types import DeviceInfo, DeviceMode, Partition
from sryatool.engines.mtk_engine import MtkEngine, WipeResult
from sryatool.engines.samsung_engine import (
    SAMSUNG_VID,
    SamsungDownloadBackend,
    SamsungEngine,
    find_samsung_download_port,
    probe_odin_loke_handshake,
)


def _fake_sparse_header(total_blocks: int, block_size: int = 4096) -> bytes:
    return struct.pack(
        "<IHHHHIIII",
        0xED26FF3A,  # SPARSE_HEADER_MAGIC
        1, 0,        # major, minor
        28,          # file_hdr_sz
        12,          # chunk_hdr_sz
        block_size,
        total_blocks,
        0,           # total_chunks
        0,           # image_checksum
    )


def test_run_flash_enforces_device_lock_sparse_preflight_and_saves_verification_report(tmp_path: Path) -> None:
    locks = DeviceLockManager()
    store = VerificationReportStore(str(tmp_path / "reports" / "operations.jsonl"))

    class FakeMtkBackend:
        def __init__(self):
            self.writes = []

        def read_info(self):
            return {"chipset": "MT6768", "hwcode": "0x0707", "storage": "eMMC 64GB"}

        def read_partition(self, name, out_path, cb):
            Path(out_path).write_bytes(b"dump")
            cb(name, 100)

        def write_partition(self, name, path, size, cb):
            self.writes.append(name)
            cb(name, 100)

    fw = tmp_path / "fw"
    fw.mkdir()
    (fw / "boot.img").write_bytes(b"BOOT" * 64)
    (fw / "super.img").write_bytes(_fake_sparse_header(total_blocks=1000, block_size=4096))  # 4 MB unpacked
    parts = [
        Partition("preloader", 0, 0x40000, 0, "EMMC_BOOT_1", True, "preloader.bin"),
        Partition("boot", 0x40000, 0x40000, 1, "EMMC_USER", True, "boot.img"),
        Partition("super", 0x80000, 0x10000, 2, "EMMC_USER", True, "super.img"),  # only 64 KB partition!
    ]
    eng = MtkEngine(FakeMtkBackend())

    # 1. Oversized Android Sparse image rejected in pre-flight BEFORE touching device!
    res_sparse = run_flash(
        eng, parts, ["super"], str(fw),
        on_progress=lambda *a: None, on_line=lambda _s: None,
        platform="MT6768", lock_manager=locks, report_store=store,
    )
    assert not res_sparse.ok and "Sparse" in (res_sparse.error or "")

    # 2. Active device lock blocks concurrent flash!
    locks.acquire("mtk:default", "JOB-OTHER")
    res_busy = run_flash(
        eng, parts, ["boot"], str(fw),
        on_progress=lambda *a: None, on_line=lambda _s: None,
        platform="MT6768", lock_manager=locks, report_store=store,
    )
    assert not res_busy.ok and "مشغول" in (res_busy.error or "")
    locks.release("mtk:default", "JOB-OTHER")

    # 3. Clean flash succeeds and persists verified SHA-256 report into operations.jsonl!
    res_ok = run_flash(
        eng, parts, ["preloader", "boot"], str(fw),
        on_progress=lambda *a: None, on_line=lambda _s: None,
        platform="MT6768", lock_manager=locks, report_store=store,
    )
    assert res_ok.ok and res_ok.written == ["boot"] and res_ok.skipped == ["preloader"]
    records = store.recent(10)
    assert len(records) == 3
    last = records[-1]
    assert last["ok"] is True and last["verified"] is True
    assert last["verification_method"] == "sha256_readback"
    assert "boot" in last["verification_evidence"]
    assert last["excluded_protected"] == ["preloader"]


def test_backup_and_maintenance_service_record_verified_reports_and_respect_locks(tmp_path: Path) -> None:
    locks = DeviceLockManager()
    store = VerificationReportStore(str(tmp_path / "reports" / "operations.jsonl"))

    class FakeMtk:
        writing_enabled = True
        def list_partitions(self):
            return [Partition("frp", 0, 4096, 0, "EMMC_USER", False, None)]
        def backup(self, parts, names, out_dir, cb):
            p = Path(out_dir) / "frp.bin"
            p.write_bytes(b"\x00" * 64)
            cb("frp", 100)
            return SimpleNamespace(ok=True, saved=[str(p)], error=None)
        def wipe(self, names, cb):
            cb("frp", 100)
            return WipeResult(True, ["frp"], None, [])

    mtk = FakeMtk()
    # Backup saves verified report
    bkp = run_backup(
        mtk, mtk.list_partitions(), ["frp"], str(tmp_path),
        on_progress=lambda *a: None, on_line=lambda _s: None,
        lock_manager=locks, report_store=store, platform="mtk",
    )
    assert bkp.ok

    # MaintenanceService acquires lock & saves verified report
    svc = MaintenanceService(
        SimpleNamespace(mtk=mtk, spd=None, adb=None, fastboot=None, qcom=None),
        lock_manager=locks, report_store=store,
    )
    prof = Profile(
        id="mtk_erase_frp", label="Reset FRP", description="",
        platform="mtk", action_type="erase", target_partitions=("frp",),
    )
    locks.acquire("mtk:default", "JOB-HOLD")
    busy_res = svc.run(prof, "", CancelToken(), lambda _l: None, lambda _p: None, lambda _ph: None)
    assert not busy_res.ok
    locks.release("mtk:default", "JOB-HOLD")

    ok_res = svc.run(prof, "", CancelToken(), lambda _l: None, lambda _p: None, lambda _ph: None)
    assert ok_res.ok
    recs = store.recent(10)
    assert len(recs) == 3
    assert recs[-1]["ok"] is True and recs[-1]["verified"] is True
    assert recs[-1]["verification_method"] == "blank_check"


def test_samsung_download_backend_probes_real_com_port_and_loke_handshake() -> None:
    fake_ports = [
        SimpleNamespace(device="COM9", vid=SAMSUNG_VID, pid=0x685D, description="SAMSUNG Mobile USB Modem", hwid="USB\\VID_04E8&PID_685D"),
    ]
    assert find_samsung_download_port(lambda: fake_ports) == ("COM9", SAMSUNG_VID, 0x685D)

    class FakeSerial:
        def __init__(self, port, **_kw):
            self.port = port
            self.sent = b""
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def write(self, data): self.sent += data
        def read(self, n): return b"LOKE"[:n] if self.sent == b"ODIN" else b""

    ok, reply = probe_odin_loke_handshake("COM9", FakeSerial)
    assert ok is True and reply == "LOKE"

    backend = SamsungDownloadBackend(
        list_ports_fn=lambda: fake_ports,
        serial_factory=FakeSerial,
    )
    info = SamsungEngine(backend).read_info()
    assert info.mode is DeviceMode.SAMSUNG_DOWNLOAD
    assert info.extra["port"] == "COM9"
    assert "LOKE" in info.extra["loke_handshake"]
    assert info.extra.get("status") is None


def test_graphical_pipeline_bar_audit_table_and_flash_preflight_in_ui(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from sryatool.core.logbus import LogBus
    from sryatool.core.settings import Settings
    from sryatool.ui.main_window import MainWindow

    _app = QApplication.instance() or QApplication([])
    locks = DeviceLockManager()
    store = VerificationReportStore(str(tmp_path / "ops.jsonl"))
    mtk = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None, set_transport=lambda _t: None)
    spd = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None)
    w = MainWindow(
        engines=SimpleNamespace(
            adb=object(), mtk=mtk, fastboot=object(), spd=spd, qcom=None,
            samsung=SamsungEngine(), locks=locks, report_store=store,
        ),
        monitor=SimpleNamespace(poll=lambda: []),
        logbus=LogBus(),
        settings=Settings(),
    )

    # 1. Graphical 5-Stage PipelineBar exists & updates states cleanly
    assert hasattr(w, "pipeline")
    assert len(w.pipeline.steps) == 5
    w.pipeline.set_stage("verify", "done")
    assert w.pipeline.steps["verify"].property("stage") == "done"

    # 2. MtkFlashPage exposes Pre-Flight safety card
    flash = w.page("mtk_flash")
    assert hasattr(flash, "preflight_label")

    # 3. SpdHubPage exposes PAC Pre-Flight validation button
    spd_hub = w.page("spd_hub")
    assert spd_hub.validate_pac_button.isEnabled()

    # 4. LogsPage loads real VerificationReports into audit_table
    from sryatool.core.job_manager import VerificationReport
    store.save(VerificationReport(
        job_id="JOB-UI01", operation="Test Verify", platform="mtk",
        device_key="mtk:default", ok=True, verified=True,
        verification_method="blank_check", verification_evidence="frp blank 0x00",
    ))
    logs = w.page("logs")
    logs.refresh_audit_reports()
    assert logs.audit_table.rowCount() == 1
    assert logs.audit_table.item(0, 0).text() == "JOB-UI01"
    w.close()
