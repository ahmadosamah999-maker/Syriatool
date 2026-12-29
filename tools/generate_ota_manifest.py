#!/usr/bin/env python3
"""Generate config/ota_manifest.json with exact SHA-256 hashes and byte sizes.

Run after editing config/models_db.json or loaders/spd_profiles.json:
    python3 tools/generate_ota_manifest.py
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_BASE_RAW_URL = (
    "https://raw.githubusercontent.com/ahmadosamah999-maker/Syriatool/pro-engine"
)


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

    manifest = {
        "schema_version": 1,
        "channel": "pro-engine",
        "updated_at": stamp,
        "min_app_version": "0.3.0",
        "models_db": _file_meta(models_path, f"{base}/config/models_db.json", version_tag),
        "spd_profiles": _file_meta(spd_path, f"{base}/loaders/spd_profiles.json", version_tag),
        "loaders": existing_loaders if loaders is None else loaders,
    }
    return manifest


def write_ota_manifest(
    repo_root: Path | str,
    base_raw_url: str = DEFAULT_BASE_RAW_URL,
    updated_at: str | None = None,
    loaders: list[dict] | None = None,
) -> Path:
    root = Path(repo_root)
    manifest = build_ota_manifest(root, base_raw_url=base_raw_url, updated_at=updated_at, loaders=loaders)
    out = root / "config" / "ota_manifest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return out


if __name__ == "__main__":
    out_path = write_ota_manifest(Path(__file__).resolve().parents[1])
    print(f"[+] Wrote {out_path}")
