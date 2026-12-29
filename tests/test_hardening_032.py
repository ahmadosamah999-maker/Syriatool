"""Security Hardening v0.3.2 tests:
1. Settings.enable_write defaults to False (read-only) + UI confirmation dialog
2. Fail-closed writing_enabled across MtkEngine, why_locked, DeviceInfoPage & ModelsPage
3. RFC 8032 Ed25519 verification + signed OTA manifest & unsigned binary loader refusal
4. backup_worker ZeroDivisionError guard for zero-size partitions
5. wipe_worker progress accuracy with skipped/duplicate partition names & empty erased
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.backup_worker import run_backup
from sryatool.core.ed25519_pure import generate_keypair, public_key_from_seed, sign, verify
from sryatool.core.ota_updater import (
    run_ota_update,
    sha256_bytes,
    sign_manifest_dict,
    verify_manifest_signature,
)
from sryatool.core.settings import Settings
from sryatool.core.types import Partition
from sryatool.core.wipe_worker import run_wipe
from sryatool.engines.mtk_engine import MtkEngine, WipeResult
from sryatool.ui.present import why_locked
from sryatool.ui.strings import tr


# ---------------------------------------------------------------------------
# 1 & 2. Read-only default + Fail-closed writing_enabled everywhere
# ---------------------------------------------------------------------------
def test_settings_enable_write_defaults_to_false() -> None:
    assert Settings().enable_write is False


def test_writing_enabled_is_fail_closed_when_attribute_is_missing() -> None:
    bare = object()
    assert MtkEngine(bare).writing_enabled is False
    assert why_locked(bare) == tr("writing_locked")
    assert why_locked(None) == tr("flash_no_engine")
    assert why_locked(SimpleNamespace(writing_enabled=True)) == ""


# ---------------------------------------------------------------------------
# 3. RFC 8032 Ed25519 test vectors + signed OTA trust enforcement
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("sk_hex,pk_hex,msg_hex,sig_hex", [
    (
        "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
        "",
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
    ),
    (
        "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
        "72",
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
        "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
    ),
    (
        "c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
        "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025",
        "af82",
        "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
        "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a",
    ),
])
def test_ed25519_matches_official_rfc8032_vectors(sk_hex, pk_hex, msg_hex, sig_hex) -> None:
    sk, pk, msg, sig = map(bytes.fromhex, (sk_hex, pk_hex, msg_hex, sig_hex))
    assert public_key_from_seed(sk) == pk
    assert sign(msg, sk) == sig
    assert verify(msg, sig, pk) is True
    assert verify(msg + b"\x00", sig, pk) is False


def test_ota_refuses_unsigned_binary_loaders_and_tampered_signatures(tmp_path: Path) -> None:
    pre_payload = b"\x00" * 32 + b"MTK_BLOADER_INFO_v35" + b"\x22" * 64
    unsigned_manifest = {
        "schema_version": 1,
        "channel": "pro-engine",
        "updated_at": "2026-12-29T22:00:00Z",
        "min_app_version": "0.3.2",
        "loaders": [{
            "id": "pre_test",
            "kind": "mtk_preloader",
            "target": "MT6768",
            "filename": "preloader_test.bin",
            "url": "https://cdn.example.com/preloader_test.bin",
            "sha256": sha256_bytes(pre_payload),
            "size": len(pre_payload),
        }],
    }
    blobs = {
        "https://cdn.example.com/ota.json": json.dumps(unsigned_manifest).encode("utf-8"),
        "https://cdn.example.com/preloader_test.bin": pre_payload,
    }

    # 1. Unsigned manifest attempting to install binary loaders MUST be refused!
    res_unsigned = run_ota_update(
        str(tmp_path / "c1"),
        str(tmp_path / "l1"),
        manifest_url="https://cdn.example.com/ota.json",
        fetch=lambda u, t, m: blobs[u],
        include_loaders=True,
    )
    assert not res_unsigned.ok and "unsigned" in (res_unsigned.error or "").lower()
    assert not (tmp_path / "l1" / "preloaders" / "preloader_test.bin").exists()

    # 2. Signed manifest with valid Ed25519 key succeeds!
    seed, pub = generate_keypair()
    signed_manifest = sign_manifest_dict(unsigned_manifest, seed.hex())
    signed_bytes = json.dumps(signed_manifest).encode("utf-8")
    assert verify_manifest_signature(signed_bytes, pub.hex()) is True

    blobs_signed = {
        "https://cdn.example.com/ota.json": signed_bytes,
        "https://cdn.example.com/preloader_test.bin": pre_payload,
    }
    res_signed = run_ota_update(
        str(tmp_path / "c2"),
        str(tmp_path / "l2"),
        manifest_url="https://cdn.example.com/ota.json",
        fetch=lambda u, t, m: blobs_signed[u],
        include_loaders=True,
        public_key_hex=pub.hex(),
    )
    assert res_signed.ok and res_signed.signature_verified is True
    assert (tmp_path / "l2" / "preloaders" / "preloader_test.bin").read_bytes() == pre_payload

    # 3. Tampering with a single field invalidates the Ed25519 signature immediately!
    tampered = dict(signed_manifest)
    tampered["channel"] = "evil-mirror"
    blobs_bad = {
        "https://cdn.example.com/ota.json": json.dumps(tampered).encode("utf-8"),
        "https://cdn.example.com/preloader_test.bin": pre_payload,
    }
    res_bad = run_ota_update(
        str(tmp_path / "c3"),
        str(tmp_path / "l3"),
        manifest_url="https://cdn.example.com/ota.json",
        fetch=lambda u, t, m: blobs_bad[u],
        include_loaders=True,
        public_key_hex=pub.hex(),
    )
    assert not res_bad.ok and "signature" in (res_bad.error or "").lower()


# ---------------------------------------------------------------------------
# 4. backup_worker ZeroDivisionError guard
# ---------------------------------------------------------------------------
def test_backup_worker_handles_zero_size_partitions_without_zero_division(tmp_path: Path) -> None:
    parts = [
        Partition("a", 0, 0, 0, "", False, None),
        Partition("b", 0, 0, 1, "", False, None),
    ]

    class ZeroEngine:
        def backup(self, _parts, names, out_dir, progress_cb):
            saved = []
            for n in names:
                progress_cb(n, 0)
                p = Path(out_dir) / f"{n}.bin"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"ok")
                progress_cb(n, 100)
                saved.append(str(p))
            from sryatool.engines.mtk_engine import BackupResult
            return BackupResult(True, saved)

    progress, lines = [], []
    res = run_backup(
        ZeroEngine(), parts, ["a", "b"], str(tmp_path / "bk"),
        on_progress=lambda n, p: progress.append((n, p)),
        on_line=lines.append,
        free_space=lambda _p: 10**6,
    )
    assert res.ok and len(res.saved) == 2
    assert progress == [("a", 0), ("a", 50), ("b", 50), ("b", 100)]


# ---------------------------------------------------------------------------
# 5. wipe_worker progress & empty-erased safety
# ---------------------------------------------------------------------------
def test_wipe_worker_handles_duplicates_skipped_and_empty_erased() -> None:
    class FakeWipeEngine:
        def wipe(self, names, progress_cb):
            # Skips 'cache', only erases 'userdata'
            progress_cb("userdata", 0)
            progress_cb("userdata", 50)
            progress_cb("userdata", 100)
            return WipeResult(True, ["userdata"], skipped=["cache"])

    progress, lines = [], []
    res = run_wipe(
        FakeWipeEngine(),
        ["cache", "cache", "userdata"],
        lambda n, p: progress.append((n, p)),
        lines.append,
    )
    assert res.ok
    pcts = [p for _n, p in progress]
    assert pcts == sorted(pcts) and pcts[0] == 0 and pcts[-1] == 100

    class EmptyOkEngine:
        def wipe(self, names, progress_cb):
            return WipeResult(True, [], skipped=list(names))

    res2 = run_wipe(EmptyOkEngine(), ["cache"], lambda *a: None, lambda _l: None)
    assert res2.ok  # must NOT crash with IndexError on result.erased[-1]


# ---------------------------------------------------------------------------
# 6. UI confirmation gate when manually enabling write mode + fail-closed UI
# ---------------------------------------------------------------------------
def test_ui_fail_closed_and_enable_write_requires_confirmation(monkeypatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import sryatool.ui.pages.settings as settings_mod
    from sryatool.core.logbus import LogBus
    from sryatool.ui.main_window import MainWindow

    _app = QApplication.instance() or QApplication([])
    changes = []
    # Bare mtk object without writing_enabled -> MUST be treated as locked (fail-closed)
    w = MainWindow(
        engines=SimpleNamespace(adb=object(), mtk=object(), fastboot=object(), spd=None),
        monitor=SimpleNamespace(poll=lambda: []),
        logbus=LogBus(),
        settings=Settings(),
        on_settings=changes.append,
    )
    assert not w.page("device_info").mtk_frp_button.isEnabled()
    assert not w.page("device_info").mtk_format_button.isEnabled()
    assert w.page("models").select_model("samsung_sm_a145f") is True
    assert not w.page("models").op_buttons["mtk_erase_frp"].isEnabled()

    page = w.page("settings")
    assert not page.enable_write.isChecked()

    # Declining confirmation keeps enable_write OFF
    monkeypatch.setattr(settings_mod, "confirm", lambda *a, **k: False)
    page.enable_write.setChecked(True)
    assert not page.enable_write.isChecked()
    assert changes == []

    # Accepting confirmation enables write mode
    monkeypatch.setattr(settings_mod, "confirm", lambda *a, **k: True)
    page.enable_write.setChecked(True)
    assert page.enable_write.isChecked()
    assert changes and changes[-1].enable_write is True
    w.close()
