#!/usr/bin/env python3
"""Generate (and optionally Ed25519-sign) config/ota_manifest.json with canonical LF SHA-256 hashes.

Pure Python stdlib (no venv/PyYAML required). Usage:
    python3 tools/generate_ota_manifest.py
    python3 tools/generate_ota_manifest.py --keygen
    python3 tools/generate_ota_manifest.py --sign-key path/to/ota_private.hex
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))

from sryatool.core.ed25519_pure import generate_keypair
from sryatool.core.ed25519_pure import sign as ed25519_sign

DEFAULT_BASE_RAW_URL = (
    "https://raw.githubusercontent.com/ahmadosamah999-maker/Syriatool/pro-engine"
)
_SEED_RE = re.compile(r"^[0-9a-f]{64}$")


def _sign_manifest(manifest: dict, private_seed_hex: str) -> dict:
    seed_hex = (private_seed_hex or "").strip().lower()
    if not _SEED_RE.fullmatch(seed_hex):
        raise ValueError("Ed25519 private seed must be exactly 64 hex characters")
    body = {k: v for k, v in manifest.items() if k != "signature"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    body["signature"] = ed25519_sign(canonical, bytes.fromhex(seed_hex)).hex()
    return body


def _file_meta(path: Path, raw_url: str, version: str) -> dict:
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return {
        "version": version,
        "url": raw_url,
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
    }


def build_ota_manifest(
    repo_root: Path | str,
    base_raw_url: str = DEFAULT_BASE_RAW_URL,
    updated_at: str | None = None,
    loaders: list[dict] | None = None,
    private_seed_hex: str | None = None,
) -> dict:
    root = Path(repo_root)
    base = base_raw_url.rstrip("/")
    now = datetime.now(timezone.utc)
    stamp = updated_at or now.strftime("%Y-%m-%dT%H:%M:%SZ")
    version_tag = stamp[:10].replace("-", ".")

    manifest_path = root / "config" / "ota_manifest.json"
    existing_loaders: list[dict] = []
    if loaders is None and manifest_path.is_file():
        try:
            old = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            if isinstance(old, dict) and isinstance(old.get("loaders"), list):
                existing_loaders = old["loaders"]
        except (OSError, ValueError):
            pass

    models_path = root / "config" / "models_db.json"
    spd_path = root / "loaders" / "spd_profiles.json"

    manifest: dict = {
        "schema_version": 1,
        "channel": "pro-engine",
        "updated_at": stamp,
        "min_app_version": "0.3.0",
        "models_db": _file_meta(models_path, f"{base}/config/models_db.json", version_tag),
        "spd_profiles": _file_meta(spd_path, f"{base}/loaders/spd_profiles.json", version_tag),
        "loaders": existing_loaders if loaders is None else loaders,
    }
    if private_seed_hex:
        manifest = _sign_manifest(manifest, private_seed_hex)
    return manifest


def write_ota_manifest(
    repo_root: Path | str,
    base_raw_url: str = DEFAULT_BASE_RAW_URL,
    updated_at: str | None = None,
    loaders: list[dict] | None = None,
    private_seed_hex: str | None = None,
) -> Path:
    root = Path(repo_root)
    manifest = build_ota_manifest(
        root,
        base_raw_url=base_raw_url,
        updated_at=updated_at,
        loaders=loaders,
        private_seed_hex=private_seed_hex,
    )
    out = root / "config" / "ota_manifest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate and optionally Ed25519-sign ota_manifest.json")
    parser.add_argument("--keygen", action="store_true", help="Print a new Ed25519 keypair and exit")
    parser.add_argument("--sign-key", default="", help="Path to 64-hex Ed25519 private seed file (or env SRYATOOL_OTA_SIGN_KEY)")
    args = parser.parse_args()

    if args.keygen:
        seed, pub = generate_keypair()
        print("PRIVATE_SEED_HEX (keep secret, NEVER commit!):", seed.hex())
        print("PUBLIC_KEY_HEX   (paste into OTA_PUBLIC_KEY_HEX):", pub.hex())
        return

    seed_hex = ""
    if args.sign_key:
        seed_hex = Path(args.sign_key).read_text(encoding="utf-8").strip()
    elif os.environ.get("SRYATOOL_OTA_SIGN_KEY"):
        seed_hex = os.environ["SRYATOOL_OTA_SIGN_KEY"].strip()

    out_path = write_ota_manifest(_REPO_ROOT, private_seed_hex=seed_hex or None)
    status = "signed (Ed25519)" if seed_hex else "unsigned (JSON-only mode)"
    print(f"[+] Wrote {out_path} [{status}]")


if __name__ == "__main__":
    main()
