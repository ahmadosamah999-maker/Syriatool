"""Phase 9 tests: OTA Cloud Updater, SHA-256 verification, self-healing DB & UI live reload."""

from __future__ import annotations

import hashlib
import json
import os
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.models_db import load_models_db
from sryatool.core.ed25519_pure import generate_keypair
from sryatool.core.ota_updater import (
    DEFAULT_OTA_MANIFEST_URL,
    OtaError,
    OtaUpdateResult,
    ota_summary_text,
    parse_ota_manifest,
    resolve_models_db_path,
    run_ota_update,
    sha256_bytes,
    sign_manifest_dict,
)

ROOT = Path(__file__).parents[1]


def _fake_da_bytes(chip_id: int = 0x0707) -> bytes:
    buf = bytearray(0x6C + 0xDC)
    buf[0:18] = b"MTK_DOWNLOAD_AGENT"
    struct.pack_into("<III", buf, 96, 4, 0x22668899, 1)
    struct.pack_into("<HH", buf, 0x6C, 0xDADA, chip_id)
    return bytes(buf)


def test_repo_ota_manifest_matches_actual_models_db_and_spd_profiles() -> None:
    manifest_path = ROOT / "config" / "ota_manifest.json"
    assert manifest_path.is_file()
    manifest = parse_ota_manifest(manifest_path.read_bytes())
    assert manifest.schema_version == 1
    assert manifest.models_db is not None and manifest.spd_profiles is not None

    models_bytes = (ROOT / "config" / "models_db.json").read_bytes().replace(b"\r\n", b"\n")
    assert manifest.models_db.sha256 == sha256_bytes(models_bytes)
    assert manifest.models_db.size == len(models_bytes)

    spd_bytes = (ROOT / "loaders" / "spd_profiles.json").read_bytes().replace(b"\r\n", b"\n")
    assert manifest.spd_profiles.sha256 == sha256_bytes(spd_bytes)
    assert manifest.spd_profiles.size == len(spd_bytes)


def test_ota_updater_downloads_verifies_sha256_and_skips_when_up_to_date(tmp_path: Path) -> None:
    # Build updated models_db with 1 extra model on top of repo DB
    base_models = json.loads((ROOT / "config" / "models_db.json").read_text(encoding="utf-8"))
    extra_model = dict(base_models["models"][0])
    extra_model["id"] = "samsung_sm_a165f_ota"
    extra_model["model"] = "SM-A165F"
    extra_model["name"] = "Galaxy A16 4G (OTA Test)"
    base_models["models"].append(extra_model)
    models_payload = json.dumps(base_models, ensure_ascii=False, indent=2).encode("utf-8")

    spd_payload = (ROOT / "loaders" / "spd_profiles.json").read_bytes()
    da_payload = _fake_da_bytes(0x0707)
    pre_payload = b"\x00" * 32 + b"MTK_BLOADER_INFO_v35" + b"\x11" * 64
    fdl1_payload = b"RAW_SIGNED_FDL1_T603_OTA"

    manifest_obj = {
        "schema_version": 1,
        "channel": "pro-engine",
        "updated_at": "2026-12-29T21:00:00Z",
        "min_app_version": "0.3.0",
        "models_db": {
            "version": "2026.12.29",
            "url": "https://cdn.example.com/models_db.json",
            "sha256": sha256_bytes(models_payload),
            "size": len(models_payload),
        },
        "spd_profiles": {
            "version": "2026.12.29",
            "url": "https://cdn.example.com/spd_profiles.json",
            "sha256": sha256_bytes(spd_payload),
            "size": len(spd_payload),
        },
        "loaders": [
            {
                "id": "da_mt6768",
                "kind": "mtk_da",
                "target": "MT6768",
                "filename": "MT6768_DA_OTA.bin",
                "url": "https://cdn.example.com/MT6768_DA_OTA.bin",
                "sha256": sha256_bytes(da_payload),
                "size": len(da_payload),
            },
            {
                "id": "pre_a145",
                "kind": "mtk_preloader",
                "target": "MT6769",
                "filename": "preloader_a145_ota.bin",
                "url": "https://cdn.example.com/preloader_a145_ota.bin",
                "sha256": sha256_bytes(pre_payload),
                "size": len(pre_payload),
            },
            {
                "id": "fdl1_t603",
                "kind": "spd_fdl",
                "target": "T603",
                "filename": "fdl1.bin",
                "url": "https://cdn.example.com/fdl1.bin",
                "sha256": sha256_bytes(fdl1_payload),
                "size": len(fdl1_payload),
            },
        ],
    }
    seed, pub = generate_keypair()
    signed_manifest = sign_manifest_dict(manifest_obj, seed.hex())
    manifest_bytes = json.dumps(signed_manifest).encode("utf-8")

    blobs = {
        "https://cdn.example.com/ota_manifest.json": manifest_bytes,
        "https://cdn.example.com/models_db.json": models_payload,
        "https://cdn.example.com/spd_profiles.json": spd_payload,
        "https://cdn.example.com/MT6768_DA_OTA.bin": da_payload,
        "https://cdn.example.com/preloader_a145_ota.bin": pre_payload,
        "https://cdn.example.com/fdl1.bin": fdl1_payload,
    }
    fetched: list[str] = []

    def fake_fetch(url: str, timeout: float, max_bytes: int) -> bytes:
        fetched.append(url)
        return blobs[url]

    cfg_dir = tmp_path / "user_config"
    ldr_dir = tmp_path / "user_loaders"

    # First run: downloads and verifies everything (Ed25519 + SHA-256)
    res1 = run_ota_update(
        str(cfg_dir), str(ldr_dir),
        manifest_url="https://cdn.example.com/ota_manifest.json",
        fetch=fake_fetch,
        include_loaders=True,
        public_key_hex=pub.hex(),
    )
    assert res1.ok, res1.error
    assert res1.models_updated is True
    assert res1.models_count == len(base_models["models"])
    assert res1.spd_profiles_updated is True
    assert len(res1.loaders_added) == 3
    assert res1.already_up_to_date is False
    assert (ldr_dir / "preloaders" / "preloader_a145_ota.bin").read_bytes() == pre_payload
    assert (ldr_dir / "spd" / "T603" / "fdl1.bin").read_bytes() == fdl1_payload
    assert load_models_db(str(cfg_dir / "models_db.json")).get("samsung_sm_a165f_ota") is not None

    # Second run: hashes match -> ONLY fetches manifest, skips all payloads!
    fetched.clear()
    res2 = run_ota_update(
        str(cfg_dir), str(ldr_dir),
        manifest_url="https://cdn.example.com/ota_manifest.json",
        fetch=fake_fetch,
        include_loaders=True,
        public_key_hex=pub.hex(),
    )
    assert res2.ok and res2.already_up_to_date is True
    assert res2.loaders_skipped == 3
    assert fetched == ["https://cdn.example.com/ota_manifest.json"]
    assert "محدّثة بالفعل" in ota_summary_text(res2, "ar")


def test_ota_updater_rejects_sha256_mismatch_without_damaging_existing_files(tmp_path: Path) -> None:
    cfg_dir = tmp_path / "cfg"
    ldr_dir = tmp_path / "ldr"
    cfg_dir.mkdir()
    orig = (ROOT / "config" / "models_db.json").read_bytes()
    (cfg_dir / "models_db.json").write_bytes(orig)

    tampered = orig + b" "
    manifest = {
        "schema_version": 1,
        "channel": "pro-engine",
        "updated_at": "2026-12-29T21:00:00Z",
        "min_app_version": "0.3.0",
        "models_db": {
            "version": "2026.12.29",
            "url": "https://cdn.example.com/models_db.json",
            "sha256": "a" * 64,  # does NOT match tampered payload!
            "size": len(tampered),
        },
    }
    blobs = {
        "https://cdn.example.com/ota_manifest.json": json.dumps(manifest).encode("utf-8"),
        "https://cdn.example.com/models_db.json": tampered,
    }
    res = run_ota_update(
        str(cfg_dir), str(ldr_dir),
        manifest_url="https://cdn.example.com/ota_manifest.json",
        fetch=lambda u, t, m: blobs[u],
    )
    assert not res.ok and "SHA-256" in (res.error or "")
    # Existing models_db.json must remain untouched byte-for-byte
    assert (cfg_dir / "models_db.json").read_bytes() == orig


def test_ota_updater_rejects_http_urls_path_traversal_and_pandora_fdl(tmp_path: Path) -> None:
    # 1. Non-HTTPS URL refused before network call
    res_http = run_ota_update(
        str(tmp_path / "c"), str(tmp_path / "l"),
        manifest_url="http://insecure.example.com/ota_manifest.json",
        fetch=lambda *a: (_ for _ in ()).throw(AssertionError("should not fetch http")),
    )
    assert not res_http.ok and "HTTPS" in (res_http.error or "")

    # 2. Path traversal in loader filename refused during manifest parsing
    bad_traversal = json.dumps({
        "schema_version": 1,
        "loaders": [{
            "id": "evil",
            "kind": "mtk_preloader",
            "target": "MT6768",
            "filename": "../evil.bin",
            "url": "https://cdn.example.com/evil.bin",
            "sha256": "0" * 64,
        }],
    })
    with pytest.raises(OtaError, match="unsafe filename"):
        parse_ota_manifest(bad_traversal)

    # 3. Encrypted Pandora PND_SPRD archive refused even with valid Ed25519 + SHA-256
    seed, pub = generate_keypair()
    pandora = b"HEADER" + b"PND_SPRD" + b"\x00" * 512
    manifest = sign_manifest_dict({
        "schema_version": 1,
        "loaders": [{
            "id": "bad_fdl",
            "kind": "spd_fdl",
            "target": "T603",
            "filename": "fdl1.bin",
            "url": "https://cdn.example.com/fdl1.bin",
            "sha256": sha256_bytes(pandora),
            "size": len(pandora),
        }],
    }, seed.hex())
    blobs = {
        "https://cdn.example.com/ota.json": json.dumps(manifest).encode("utf-8"),
        "https://cdn.example.com/fdl1.bin": pandora,
    }
    res_pnd = run_ota_update(
        str(tmp_path / "c2"), str(tmp_path / "l2"),
        manifest_url="https://cdn.example.com/ota.json",
        fetch=lambda u, t, m: blobs[u],
        include_loaders=True,
        public_key_hex=pub.hex(),
    )
    assert not res_pnd.ok and "Pandora" in (res_pnd.error or "")


def test_resolve_models_db_path_prefers_valid_user_copy_and_heals_corrupt(tmp_path: Path) -> None:
    user_cfg = tmp_path / "user_cfg"
    user_cfg.mkdir()

    # No user file -> falls back to bundled repo DB
    assert Path(resolve_models_db_path(str(user_cfg), str(ROOT))) == ROOT / "config" / "models_db.json"

    # Valid user file -> preferred over bundled DB
    user_db = user_cfg / "models_db.json"
    user_db.write_bytes((ROOT / "config" / "models_db.json").read_bytes())
    assert Path(resolve_models_db_path(str(user_cfg), str(ROOT))) == user_db

    # Corrupt user file -> heals automatically by falling back to bundled DB
    user_db.write_text("{corrupt json", encoding="utf-8")
    assert Path(resolve_models_db_path(str(user_cfg), str(ROOT))) == ROOT / "config" / "models_db.json"


def test_settings_and_models_page_ota_ui_live_reload(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from sryatool.core.logbus import LogBus
    from sryatool.core.settings import Settings
    from sryatool.ui.main_window import MainWindow

    _app = QApplication.instance() or QApplication([])
    saved = []
    mtk = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None)
    spd = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None)
    w = MainWindow(
        engines=SimpleNamespace(adb=object(), mtk=mtk, fastboot=object(), spd=spd),
        monitor=SimpleNamespace(poll=lambda: []),
        logbus=LogBus(),
        settings=Settings(),
        on_settings=saved.append,
    )
    settings_page = w.page("settings")
    models_page = w.page("models")

    # Prepare a user OTA models_db with +1 brand-new model
    user_cfg = tmp_path / "cfg"
    user_cfg.mkdir()
    base_models = json.loads((ROOT / "config" / "models_db.json").read_text(encoding="utf-8"))
    new_m = dict(base_models["models"][0])
    new_m["id"] = "samsung_sm_a165f_live"
    new_m["model"] = "SM-A165F"
    new_m["name"] = "Galaxy A16 4G (Live OTA)"
    base_models["models"].append(new_m)
    (user_cfg / "models_db.json").write_text(
        json.dumps(base_models, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    settings_page.user_config_dir = str(user_cfg)
    settings_page.loaders_dir = str(tmp_path / "loaders")
    settings_page.bundle_dir = str(ROOT)

    assert settings_page.ota_update_button.isEnabled()
    assert models_page.ota_button.isEnabled()
    assert settings_page.ota_url.placeholderText() == DEFAULT_OTA_MANIFEST_URL

    # Simulate OTA completion -> MainWindow reloads ModelsPage live without restart!
    settings_page._on_ota_finished(
        OtaUpdateResult(ok=True, models_updated=True, models_count=len(base_models["models"]))
    )
    assert models_page.catalog.get("samsung_sm_a165f_live") is not None
    assert not settings_page.ota_result.isHidden()
    w.close()
