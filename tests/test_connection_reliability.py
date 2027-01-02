"""Regression tests for Windows connection reliability, COM probe, DA V6, and ADB authorizing."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from sryatool.core.loaders import find_entry, is_da_file, is_da_v6_bytes, is_valid_da_bytes, load_index, verify_files
from sryatool.core.maintenance_service import MaintenanceService
from sryatool.engines.adb_engine import AdbEngine
from sryatool.engines.mtk_backend import MtkBackend


def test_maintenance_service_uses_port_probe_when_usb_poll_paused() -> None:
    checks = {"spd": False, "qcom": True}
    svc = MaintenanceService(SimpleNamespace(), poll_interval=0.001, port_probe=lambda p: checks.get(p, False))
    assert svc.wait_for_device("qcom", timeout=0.05) == ("qcom", "device")
    assert svc.wait_for_device("spd", timeout=0.02) == (None, "none")
    checks["spd"] = True
    assert svc.wait_for_device("spd", timeout=0.05) == ("spd", "device")


def test_adb_only_device_treats_authorizing_as_unauthorized() -> None:
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, "List of devices attached\nABC123\tauthorizing\n", "")

    eng = AdbEngine("adb", run=fake_run)
    assert eng.status() == "unauthorized"


def test_da_v6_detection_accepts_gfh_da_and_rejects_preloader(tmp_path: Path) -> None:
    da_v6 = b"MMM\x01" + b"\x00" * 16 + b"DA_PL_V6_SIGNED" + b"\x00" * 128
    preloader = b"MMM\x01" + b"\x00" * 16 + b"MTK_BLOADER_INFO_v36" + b"\x00" * 128
    assert is_da_v6_bytes(da_v6) and is_valid_da_bytes(da_v6)
    assert not is_da_v6_bytes(preloader) and not is_valid_da_bytes(preloader)

    f_da = tmp_path / "DA_V6_MT6789.bin"
    f_da.write_bytes(da_v6)
    assert is_da_file(str(f_da))

    idx = tmp_path / "compatibility.json"
    idx.write_text(json.dumps({"entries": [
        {"platform": "MT6789", "brand": "Samsung", "da_mode": "v6", "da": "DA_V6_MT6789.bin"},
        {"platform": "MT6789", "brand": "Tecno", "da_mode": "v6", "da": "DA_V6_MT6789.bin"},
    ]}), encoding="utf-8")
    entries = load_index(str(idx))
    sam = find_entry(entries, 0x1208, brand="Samsung")
    tec = find_entry(entries, 0x1208, brand="Tecno")
    assert sam is not None and sam.brand == "Samsung" and verify_files(sam) == []
    assert tec is not None and tec.brand == "Tecno"


def test_mtk_backend_clear_session_and_brand_env(tmp_path: Path) -> None:
    work = tmp_path / "session"
    work.mkdir()
    (work / ".state").write_text("{}", encoding="utf-8")
    (work / "gpt_main.bin").write_bytes(b"old")
    mtk = MtkBackend(["mtk"], str(work), run=lambda argv, **kw: subprocess.CompletedProcess(argv, 0, ""))
    mtk.set_brand("Samsung")
    assert mtk._environment().get("SRYATOOL_BRAND") == "Samsung"
    mtk.clear_session()
    assert not (work / ".state").exists()
    assert not (work / "gpt_main.bin").exists()
