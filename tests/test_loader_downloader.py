"""Tests for automatic online DA + Preloader download and MTK serial fallback."""

import io
import struct
import subprocess
import zipfile
from pathlib import Path

from sryatool.core.loader_downloader import download_mtk_loaders
from sryatool.core.loaders import find_entry, load_index
from sryatool.engines.mtk_backend import MtkBackend, MtkError


def _make_da(*chip_ids: int) -> bytes:
    head = b"MTK_DOWNLOAD_AGENT".ljust(0x68, b"\0") + struct.pack("<I", len(chip_ids))
    return head + b"".join(
        struct.pack("<HH", 0xDADA, cid).ljust(0xDC, b"\0") for cid in chip_ids
    )


def _make_archive() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "mtkclient-main/mtkclient/Loader/MTK_AllInOne_DA.bin",
            _make_da(0x6765, 0x0707),
        )
        zf.writestr(
            "mtkclient-main/mtkclient/Loader/Preloader/preloader_a145.bin",
            b"\x00" * 16 + b"MTK_BLOADER_INFO_v36" + b"\x00" * 32,
        )
        zf.writestr(
            "mtkclient-main/mtkclient/Loader/bad_file.bin",
            b"not a real DA",
        )
        zf.writestr(
            "mtkclient-main/README.md",
            "ignored",
        )
    return buf.getvalue()


def test_download_mtk_loaders_extracts_da_and_preloaders_and_registers_index(tmp_path):
    raw = _make_archive()
    res = download_mtk_loaders(str(tmp_path), fetch=lambda _url, _t: raw)
    assert res.ok
    assert res.preloaders_added == ["preloader_a145.bin"]
    assert (tmp_path / "preloaders" / "preloader_a145.bin").is_file()
    entries = load_index(str(tmp_path / "compatibility.json"))
    assert find_entry(entries, 0x0766) is not None
    assert find_entry(entries, 0x0707) is not None

    # Second run skips existing files without error.
    res2 = download_mtk_loaders(str(tmp_path), fetch=lambda _url, _t: raw)
    assert res2.ok and res2.preloaders_added == [] and res2.preloaders_skipped == 1


def test_download_mtk_loaders_reports_network_failure(tmp_path):
    def boom(_url, _t):
        raise OSError("no internet")

    res = download_mtk_loaders(str(tmp_path), fetch=boom)
    assert not res.ok and "no internet" in (res.error or "")


def test_mtk_backend_auto_falls_back_to_serial_com_on_access_violation(tmp_path, monkeypatch):
    from test_mtk_backend import make_gpt

    monkeypatch.setattr("sryatool.engines.mtk_backend.detect_mtk_com_port", lambda: "COM18")
    seen = []

    def fake_run(argv, **kwargs):
        seen.append(argv)
        if "--serialport" not in argv:
            return subprocess.CompletedProcess(argv, 3221225477, "Power off the phone before connecting.\n")
        Path(argv[2], "gpt_main.bin").write_bytes(make_gpt())
        return subprocess.CompletedProcess(argv, 0, "CPU: MT6769(Helio)\nHW code: 0x707\n")

    backend = MtkBackend(["mtk"], str(tmp_path / "work"), transport="auto", run=fake_run)
    info = backend.read_info()
    assert info["chipset"] == "MT6769"
    assert len(seen) == 2
    assert "--serialport" not in seen[0]
    assert "--serialport" in seen[1] and "COM18" in seen[1]


def test_mtk_backend_serial_mode_uses_com_port_directly(tmp_path, monkeypatch):
    from test_mtk_backend import make_gpt

    monkeypatch.setattr("sryatool.engines.mtk_backend.detect_mtk_com_port", lambda: "COM18")
    seen = []

    def fake_run(argv, **kwargs):
        seen.append(argv)
        Path(argv[2], "gpt_main.bin").write_bytes(make_gpt())
        return subprocess.CompletedProcess(argv, 0, "CPU: MT6765\nHW code: 0x766\n")

    backend = MtkBackend(["mtk"], str(tmp_path / "work"), transport="serial", run=fake_run)
    info = backend.read_info()
    assert info["chipset"] == "MT6765"
    assert len(seen) == 1 and "--serialport" in seen[0] and "COM18" in seen[0]


def test_mtk_backend_explains_access_violation_if_both_transports_fail(tmp_path, monkeypatch):
    monkeypatch.setattr("sryatool.engines.mtk_backend.detect_mtk_com_port", lambda: None)

    def crash(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 3221225477, "Power off\n")

    backend = MtkBackend(["mtk"], str(tmp_path / "work"), transport="usb", run=crash)
    try:
        backend.read_info()
        assert False, "expected MtkError"
    except MtkError as exc:
        assert "0xC0000005" in str(exc) and "UsbDk" in str(exc)
