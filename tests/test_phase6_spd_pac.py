"""Phase 6 tests: PAC FDL extractor, SPD profiles loader, and Settings UI wiring."""

from __future__ import annotations

import os
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.pac_extractor import (
    PAC_HEADER_SIZE,
    PAC_MAGIC,
    chip_folder_slug,
    extract_fdl_from_pac,
    find_local_spd_fdls,
    load_spd_profiles,
    parse_pac_header,
)


def make_fake_pac(path: Path, fdl1: bytes, fdl2: bytes, product: str = "T603_ITEL_A70") -> Path:
    file_t_size = 2580
    hdr = bytearray(PAC_HEADER_SIZE)
    ver = "BP_R1.0.0".encode("utf-16-le")
    hdr[0:len(ver)] = ver
    prd = product.encode("utf-16-le")
    hdr[52:52 + len(prd)] = prd
    struct.pack_into("<II", hdr, 1076, 2, PAC_HEADER_SIZE)
    struct.pack_into("<I", hdr, 2116, PAC_MAGIC)

    offset = PAC_HEADER_SIZE + 2 * file_t_size
    entries = bytearray()
    for fid, fname, payload, doff in (
        ("FDL", "fdl1-sign.bin", fdl1, offset),
        ("FDL2", "fdl2-sign.bin", fdl2, offset + len(fdl1)),
    ):
        rec = bytearray(file_t_size)
        struct.pack_into("<I", rec, 0, file_t_size)
        b_id, b_fn = fid.encode("utf-16-le"), fname.encode("utf-16-le")
        rec[4:4 + len(b_id)] = b_id
        rec[516:516 + len(b_fn)] = b_fn
        struct.pack_into("<I", rec, 1540, len(payload))
        struct.pack_into("<I", rec, 1552, doff)
        entries.extend(rec)
    path.write_bytes(bytes(hdr) + bytes(entries) + fdl1 + fdl2)
    return path


def test_pac_extractor_reads_header_and_extracts_fdls(tmp_path: Path) -> None:
    pac = make_fake_pac(tmp_path / "itel_a70.pac", b"RAW_FDL1_T603", b"RAW_FDL2_T603")
    info = parse_pac_header(pac)
    assert info.product_name == "T603_ITEL_A70"
    assert len(info.entries) == 2

    out = extract_fdl_from_pac(pac, tmp_path / "out")
    assert Path(out["fdl1"]).read_bytes() == b"RAW_FDL1_T603"
    assert Path(out["fdl2"]).read_bytes() == b"RAW_FDL2_T603"


def test_pac_extractor_rejects_corrupt_or_pandora_file(tmp_path: Path) -> None:
    bad = tmp_path / "pandora.bin"
    bad.write_bytes(b"PND_SPRD" + b"\x00" * 4096)
    with pytest.raises(ValueError, match="Invalid PAC magic"):
        extract_fdl_from_pac(bad, tmp_path / "out")


def test_spd_profiles_load_and_slug_helpers(tmp_path: Path) -> None:
    presets = load_spd_profiles()
    chips = [p["chip"] for p in presets]
    assert "SC9863A" in chips and "T603" in chips
    assert chip_folder_slug("T606 / T612 / T616") == "T606"

    spd_dir = tmp_path / "spd" / "T603"
    spd_dir.mkdir(parents=True)
    (spd_dir / "fdl1.bin").write_bytes(b"1")
    (spd_dir / "fdl2.bin").write_bytes(b"2")
    f1, f2 = find_local_spd_fdls(str(tmp_path), "T603")
    assert f1.endswith("fdl1.bin") and f2.endswith("fdl2.bin")


def test_settings_ui_spd_preset_and_pac_extractor(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from sryatool.core.logbus import LogBus
    from sryatool.core.settings import Settings
    from sryatool.ui.pages.settings import SettingsPage

    _app = QApplication.instance() or QApplication([])
    changes = []
    page = SettingsPage(engines=SimpleNamespace(), logbus=LogBus())
    page.loaders_dir = str(tmp_path)
    page.load_spd_presets(str(tmp_path))
    page.show_settings(Settings())
    page.changed.connect(changes.append)

    t603_idx = next(
        i for i in range(page.spd_preset.count())
        if isinstance(page.spd_preset.itemData(i), dict)
        and page.spd_preset.itemData(i)["chip"] == "T603"
    )
    page.spd_preset.setCurrentIndex(t603_idx)
    assert page.fdl1_addr.text() == "0x65000800"
    assert page.fdl2_addr.text() == "0x9efffe00"
    assert changes[-1].spd_fdl1_addr == "0x65000800"

    pac = make_fake_pac(tmp_path / "a70.pac", b"FDL1_DATA", b"FDL2_DATA")
    assert page.extract_pac_file(str(pac)) is True
    assert changes[-1].spd_fdl1_file.endswith("fdl1.bin")
    assert changes[-1].spd_fdl2_file.endswith("fdl2.bin")
    assert Path(changes[-1].spd_fdl1_file).read_bytes() == b"FDL1_DATA"
    assert not page.spd_pac_result.isHidden()

    bad = tmp_path / "bad.pac"
    bad.write_bytes(b"NOT_A_PAC")
    assert page.extract_pac_file(str(bad)) is False
