"""Unified loader auto-resolver: given a live-read chip, say which loader is needed
and whether it is present/valid locally. Pure (no Qt, no USB, no network)."""
import json
import os

import pytest

from sryatool.core.loader_resolver import resolve_loader

DA_MAGIC = b"MTK_DOWNLOAD_AGENT"
PRELOADER_MAGIC = b"MTK_BLOADER_INFO_v01"


def _write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)


# ---------- MediaTek ----------

def _mtk_dir(tmp_path, *, good=True):
    loaders = tmp_path / "loaders"
    da = loaders / "MT6765" / "DA_6765.bin"
    _write(str(da), DA_MAGIC + b"\x00" * 4096 if good else b"NOT A DA FILE")
    index = {"entries": [{"platform": "MT6765", "da": "MT6765/DA_6765.bin"}]}
    _write(str(loaders / "compatibility.json"), json.dumps(index).encode())
    return str(loaders)


def test_mtk_ready_when_matching_da_present(tmp_path):
    res = resolve_loader(_mtk_dir(tmp_path), "mtk", hwcode=0x0766)
    assert res.platform == "mtk"
    assert res.status == "ready"
    assert res.files.get("da", "").endswith("DA_6765.bin")


def test_mtk_resolves_by_chipset_name(tmp_path):
    res = resolve_loader(_mtk_dir(tmp_path), "mtk", chipset="MT6765")
    assert res.status == "ready"


def test_mtk_missing_when_chip_not_in_index(tmp_path):
    res = resolve_loader(_mtk_dir(tmp_path), "mtk", hwcode=0x0707)  # MT6768, not indexed
    assert res.status == "missing"


def test_mtk_no_index_when_file_absent(tmp_path):
    (tmp_path / "loaders").mkdir()
    res = resolve_loader(str(tmp_path / "loaders"), "mtk", hwcode=0x0766)
    assert res.status == "no_index"


def test_mtk_invalid_when_da_corrupt(tmp_path):
    res = resolve_loader(_mtk_dir(tmp_path, good=False), "mtk", hwcode=0x0766)
    assert res.status == "invalid"
    assert res.message_en and res.message_ar


# ---------- Qualcomm ----------

def _qcom_dir(tmp_path):
    loaders = tmp_path / "loaders"
    fh = loaders / "qualcomm" / "SM6225" / "prog_firehose_sm6225.elf"
    _write(str(fh), b"\x7fELF" + b"\x00" * 4096)
    index = {"entries": [{"file": "SM6225/prog_firehose_sm6225.elf", "hw_id": "001b80e1", "soc": "SM6225"}]}
    _write(str(loaders / "qualcomm" / "index.json"), json.dumps(index).encode())
    return str(loaders)


def test_qcom_ready_by_hwid(tmp_path):
    res = resolve_loader(_qcom_dir(tmp_path), "qcom", hw_id="001b80e1")
    assert res.platform == "qcom"
    assert res.status == "ready"
    assert res.files.get("firehose", "").endswith(".elf")


def test_qcom_missing_when_no_match(tmp_path):
    res = resolve_loader(_qcom_dir(tmp_path), "qcom", hw_id="000a50e1")  # SM8150, not indexed
    assert res.status == "missing"


def test_qcom_no_index(tmp_path):
    (tmp_path / "loaders").mkdir()
    res = resolve_loader(str(tmp_path / "loaders"), "qcom", hw_id="001b80e1")
    assert res.status == "no_index"


# ---------- Unisoc / SPD ----------

def test_spd_ready_returns_fdl_addresses_from_preset(tmp_path):
    # No loaders dir needed: falls back to the repo's bundled spd_profiles.json.
    res = resolve_loader(str(tmp_path / "loaders"), "spd", chipset="T606")
    assert res.platform == "spd"
    assert res.status == "ready"
    assert res.addresses.get("fdl1_addr", "").startswith("0x")
    assert res.addresses.get("fdl2_addr", "").startswith("0x")


def test_spd_missing_for_unknown_chip(tmp_path):
    res = resolve_loader(str(tmp_path / "loaders"), "spd", chipset="T999")
    assert res.status == "missing"


# ---------- misc ----------

def test_unsupported_platform(tmp_path):
    res = resolve_loader(str(tmp_path / "loaders"), "exynos", chipset="Exynos 1330")
    assert res.status == "unsupported"


def test_needs_identifier(tmp_path):
    res = resolve_loader(_mtk_dir(tmp_path), "mtk")  # neither hwcode nor chipset
    assert res.status == "unknown_chip"
