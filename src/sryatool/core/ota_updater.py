"""OTA Cloud Updater for models_db.json, spd_profiles.json, and signed curated loaders.

Pure Python (no Qt). Enforces strict integrity and cryptographic trust checks
before any file on disk is touched:
* HTTPS-only URLs (rejects http://, file://, etc.);
* bounded download sizes (manifest <= 1 MiB, JSON <= 5 MiB, loaders <= 64 MiB);
* Ed25519 cryptographic signature verification (RFC 8032) over canonical manifest JSON;
* binary loaders (mtk_da, mtk_preloader, spd_fdl) are NEVER installed unless the
  manifest passes Ed25519 signature verification against a pinned public key;
* mandatory 64-hex SHA-256 verification on every downloaded artifact;
* schema & binary header validation BEFORE atomic os.replace() swap;
* skips downloading files whose local SHA-256 already matches the manifest;
* rejects encrypted Pandora PND_SPRD/ustar archives for SPD FDL files.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from sryatool.core.ed25519_pure import sign as ed25519_sign
from sryatool.core.ed25519_pure import verify as ed25519_verify
from sryatool.core.loaders import import_da_folder
from sryatool.core.models_db import default_models_db_path, load_models_db
from sryatool.core.pac_extractor import chip_folder_slug
from sryatool.engines.spd_backend import is_encrypted_fdl, normalize_hex_addr

DEFAULT_OTA_MANIFEST_URL = (
    "https://raw.githubusercontent.com/ahmadosamah999-maker/Syriatool/"
    "pro-engine/config/ota_manifest.json"
)
# Pinned 64-hex (32-byte) Ed25519 public key. Generate via:
#   python3 tools/generate_ota_manifest.py --keygen
# Once set, every manifest must carry a valid Ed25519 signature.
OTA_PUBLIC_KEY_HEX = ""

_USER_AGENT = "Syriatool/0.5.8"
_MAX_MANIFEST_BYTES = 1 * 1024 * 1024
_MAX_JSON_BYTES = 5 * 1024 * 1024
_MAX_LOADER_BYTES = 64 * 1024 * 1024

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ED25519_SIG_RE = re.compile(r"^[0-9a-f]{128}$")
_ED25519_KEY_RE = re.compile(r"^[0-9a-f]{64}$")
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_VALID_LOADER_KINDS = frozenset({"mtk_da", "mtk_preloader", "spd_fdl"})
_DA_MAGIC = b"MTK_DOWNLOAD_AGENT"
_PRELOADER_MAGIC = b"MTK_BLOADER_INFO_v"


class OtaError(ValueError):
    """Raised when an OTA manifest or downloaded payload fails verification."""


@dataclass(frozen=True)
class OtaArtifact:
    version: str
    url: str
    sha256: str
    size: int = 0


@dataclass(frozen=True)
class OtaLoaderItem:
    id: str
    kind: str  # "mtk_da" | "mtk_preloader" | "spd_fdl"
    target: str  # platform/chip name (e.g. "MT6768", "T603")
    filename: str
    url: str
    sha256: str
    size: int = 0


@dataclass(frozen=True)
class OtaManifest:
    schema_version: int
    channel: str
    updated_at: str
    min_app_version: str
    models_db: OtaArtifact | None
    spd_profiles: OtaArtifact | None
    loaders: tuple[OtaLoaderItem, ...] = ()
    signature: str | None = None


@dataclass
class OtaUpdateResult:
    ok: bool
    manifest_updated_at: str = ""
    models_updated: bool = False
    models_count: int = 0
    spd_profiles_updated: bool = False
    loaders_added: list[str] = field(default_factory=list)
    loaders_skipped: int = 0
    already_up_to_date: bool = False
    signature_verified: bool = False
    error: str | None = None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str | None:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def canonical_manifest_bytes(data: dict) -> bytes:
    """Deterministic UTF-8 JSON bytes of ``data`` excluding ``signature`` for Ed25519."""
    body = {k: v for k, v in data.items() if k != "signature"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign_manifest_dict(data: dict, private_seed_hex: str) -> dict:
    """Return a copy of manifest ``data`` signed with a 64-hex Ed25519 private seed."""
    seed_hex = (private_seed_hex or "").strip().lower()
    if not _ED25519_KEY_RE.fullmatch(seed_hex):
        raise OtaError("invalid Ed25519 private seed (expected 64 hex chars)")
    payload = canonical_manifest_bytes(data)
    sig_hex = ed25519_sign(payload, bytes.fromhex(seed_hex)).hex()
    signed = {k: v for k, v in data.items() if k != "signature"}
    signed["signature"] = sig_hex
    return signed


def verify_manifest_signature(raw: bytes | str, public_key_hex: str) -> bool:
    """Verify the Ed25519 ``signature`` field of an OTA manifest against ``public_key_hex``."""
    key_hex = (public_key_hex or "").strip().lower()
    if not _ED25519_KEY_RE.fullmatch(key_hex):
        return False
    try:
        text = raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw
        data = json.loads(text)
    except (UnicodeDecodeError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    sig_hex = str(data.get("signature") or "").strip().lower()
    if not _ED25519_SIG_RE.fullmatch(sig_hex):
        return False
    return ed25519_verify(
        canonical_manifest_bytes(data),
        bytes.fromhex(sig_hex),
        bytes.fromhex(key_hex),
    )


def validate_https_url(url: str) -> str:
    cleaned = (url or "").strip()
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise OtaError(f"OTA URL must use HTTPS with a valid host: {url!r}")
    return cleaned


def _validate_sha256_hex(value: object, label: str) -> str:
    text = str(value or "").strip().lower()
    if not _SHA256_RE.fullmatch(text):
        raise OtaError(f"invalid SHA-256 hash for {label}: {value!r}")
    return text


def _validate_safe_filename(name: object, label: str) -> str:
    text = str(name or "").strip()
    if not text or text in (".", "..") or not _SAFE_FILENAME_RE.fullmatch(text):
        raise OtaError(f"unsafe filename for {label}: {name!r}")
    return text


def _parse_artifact(raw: object, label: str) -> OtaArtifact:
    if not isinstance(raw, dict):
        raise OtaError(f"{label} entry must be an object")
    url = validate_https_url(str(raw.get("url") or ""))
    digest = _validate_sha256_hex(raw.get("sha256"), label)
    version = str(raw.get("version") or "").strip()
    size = int(raw.get("size") or 0)
    if size < 0:
        raise OtaError(f"invalid size for {label}: {size}")
    return OtaArtifact(version=version, url=url, sha256=digest, size=size)


def parse_ota_manifest(raw: bytes | str) -> OtaManifest:
    """Parse and strictly validate an OTA manifest JSON payload."""
    try:
        text = raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw
        data = json.loads(text)
    except (UnicodeDecodeError, ValueError) as exc:
        raise OtaError(f"invalid OTA manifest JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise OtaError("OTA manifest root must be a JSON object")
    schema_version = data.get("schema_version")
    if schema_version != 1:
        raise OtaError(f"unsupported OTA manifest schema_version: {schema_version!r}")

    sig_raw = data.get("signature")
    signature: str | None = None
    if sig_raw is not None and str(sig_raw).strip() != "":
        sig_text = str(sig_raw).strip().lower()
        if not _ED25519_SIG_RE.fullmatch(sig_text):
            raise OtaError("invalid OTA manifest Ed25519 signature format (expected 128 hex chars)")
        signature = sig_text

    models_db = _parse_artifact(data["models_db"], "models_db") if data.get("models_db") else None
    spd_profiles = (
        _parse_artifact(data["spd_profiles"], "spd_profiles")
        if data.get("spd_profiles")
        else None
    )

    loaders_raw = data.get("loaders") or []
    if not isinstance(loaders_raw, list):
        raise OtaError("OTA manifest 'loaders' must be a list")
    loaders: list[OtaLoaderItem] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(loaders_raw, start=1):
        if not isinstance(entry, dict):
            raise OtaError(f"loader #{idx} must be an object")
        lid = str(entry.get("id") or f"loader_{idx}").strip()
        if not lid or lid in seen_ids:
            raise OtaError(f"missing or duplicate loader id: {lid!r}")
        seen_ids.add(lid)
        kind = str(entry.get("kind") or "").strip().lower()
        if kind not in _VALID_LOADER_KINDS:
            raise OtaError(f"loader {lid}: unsupported kind {kind!r}")
        target = str(entry.get("target") or entry.get("platform") or entry.get("chip") or "").strip()
        if not target:
            raise OtaError(f"loader {lid}: missing target platform/chip")
        filename = _validate_safe_filename(entry.get("filename"), lid)
        url = validate_https_url(str(entry.get("url") or ""))
        digest = _validate_sha256_hex(entry.get("sha256"), lid)
        size = int(entry.get("size") or 0)
        if size < 0 or size > _MAX_LOADER_BYTES:
            raise OtaError(f"loader {lid}: invalid size {size}")
        loaders.append(
            OtaLoaderItem(
                id=lid,
                kind=kind,
                target=target,
                filename=filename,
                url=url,
                sha256=digest,
                size=size,
            )
        )

    return OtaManifest(
        schema_version=1,
        channel=str(data.get("channel") or "pro-engine").strip(),
        updated_at=str(data.get("updated_at") or "").strip(),
        min_app_version=str(data.get("min_app_version") or "0.3.0").strip(),
        models_db=models_db,
        spd_profiles=spd_profiles,
        loaders=tuple(loaders),
        signature=signature,
    )


def _default_fetch(url: str, timeout: float, max_bytes: int) -> bytes:
    safe_url = validate_https_url(url)
    request = urllib.request.Request(
        safe_url,
        headers={"User-Agent": _USER_AGENT, "Cache-Control": "no-cache"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read(max_bytes + 1)
    if len(payload) > max_bytes:
        raise OtaError(f"download exceeded size cap ({max_bytes} bytes): {safe_url}")
    return payload


def _verify_payload(payload: bytes, expected_sha256: str, expected_size: int, label: str) -> None:
    if expected_size > 0 and len(payload) != expected_size:
        raise OtaError(
            f"{label}: size mismatch ({len(payload)} bytes != expected {expected_size})"
        )
    actual = sha256_bytes(payload)
    if actual != expected_sha256:
        raise OtaError(
            f"{label}: SHA-256 verification failed (expected {expected_sha256[:12]}…, got {actual[:12]}…)"
        )


def _atomic_write_bytes(path: str | Path, data: bytes) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".ota.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, target)
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise


def _validate_spd_profiles_bytes(data: bytes) -> None:
    try:
        parsed = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise OtaError(f"invalid spd_profiles.json: {exc}") from exc
    presets = parsed.get("presets") if isinstance(parsed, dict) else None
    if not isinstance(presets, list) or not presets:
        raise OtaError("spd_profiles.json must contain a non-empty 'presets' list")
    for item in presets:
        if not isinstance(item, dict) or not str(item.get("chip") or "").strip():
            raise OtaError("spd_profiles.json contains an entry without a chip name")
        normalize_hex_addr(str(item.get("fdl1_addr") or ""))
        normalize_hex_addr(str(item.get("fdl2_addr") or ""))


def resolve_models_db_path(
    user_config_dir: str | None = None,
    bundle_dir: str | None = None,
) -> str:
    """Return user OTA models_db.json if valid, otherwise fall back safely to bundled copy."""
    if user_config_dir:
        candidate = os.path.join(user_config_dir, "models_db.json")
        if os.path.isfile(candidate):
            try:
                load_models_db(candidate)
                return candidate
            except (OSError, ValueError):
                pass
    return default_models_db_path(bundle_dir)


def run_ota_update(
    user_config_dir: str,
    loaders_dir: str,
    manifest_url: str = "",
    fetch: Callable[[str, float, int], bytes] | None = None,
    timeout: float = 45.0,
    include_loaders: bool = False,
    public_key_hex: str | None = None,
    require_signature: bool = False,
) -> OtaUpdateResult:
    """Fetch OTA manifest, verify Ed25519 signature & SHA-256 hashes, validate & install atomically.

    Security invariant: binary loaders (DA / Preloader / FDL) are NEVER installed
    unless the manifest carries a verified Ed25519 signature against a trusted public key.
    """
    url = (manifest_url or "").strip() or DEFAULT_OTA_MANIFEST_URL
    downloader = fetch or _default_fetch
    trusted_key = (OTA_PUBLIC_KEY_HEX if public_key_hex is None else public_key_hex).strip().lower()
    signature_verified = False

    try:
        validate_https_url(url)
        raw_manifest = downloader(url, timeout, _MAX_MANIFEST_BYTES)
        manifest = parse_ota_manifest(raw_manifest)
        if trusted_key:
            if not verify_manifest_signature(raw_manifest, trusted_key):
                raise OtaError("OTA manifest Ed25519 signature is missing or invalid")
            signature_verified = True
        elif require_signature:
            raise OtaError("Ed25519 OTA signature required but no trusted public key is configured")
    except Exception as exc:
        return OtaUpdateResult(False, error=str(exc) or type(exc).__name__)

    models_updated = False
    models_count = 0
    spd_profiles_updated = False
    loaders_added: list[str] = []
    loaders_skipped = 0

    try:
        os.makedirs(user_config_dir, exist_ok=True)
        os.makedirs(loaders_dir, exist_ok=True)

        # 1. Update models_db.json if hash changed
        if manifest.models_db is not None:
            local_models = os.path.join(user_config_dir, "models_db.json")
            if sha256_file(local_models) != manifest.models_db.sha256:
                payload = downloader(manifest.models_db.url, timeout, _MAX_JSON_BYTES)
                _verify_payload(payload, manifest.models_db.sha256, manifest.models_db.size, "models_db.json")
                with tempfile.TemporaryDirectory(dir=user_config_dir) as tmpdir:
                    staged = os.path.join(tmpdir, "models_db.json")
                    Path(staged).write_bytes(payload)
                    catalog = load_models_db(staged)  # strict validation before swap
                    models_count = len(catalog)
                _atomic_write_bytes(local_models, payload)
                models_updated = True
            else:
                models_count = len(load_models_db(local_models))

        # 2. Update spd_profiles.json if hash changed
        if manifest.spd_profiles is not None:
            local_spd = os.path.join(loaders_dir, "spd_profiles.json")
            if sha256_file(local_spd) != manifest.spd_profiles.sha256:
                payload = downloader(manifest.spd_profiles.url, timeout, _MAX_JSON_BYTES)
                _verify_payload(
                    payload, manifest.spd_profiles.sha256, manifest.spd_profiles.size, "spd_profiles.json"
                )
                _validate_spd_profiles_bytes(payload)
                _atomic_write_bytes(local_spd, payload)
                spd_profiles_updated = True

        # 3. Binary loaders are ONLY installed from an Ed25519-signed manifest!
        if include_loaders and manifest.loaders:
            if not signature_verified:
                raise OtaError(
                    "refused to install binary loaders from an unsigned OTA manifest "
                    "(Ed25519 signature verification required)"
                )
            with tempfile.TemporaryDirectory(dir=loaders_dir) as stage_root:
                da_stage = os.path.join(stage_root, "da")
                staged_da = False

                for item in manifest.loaders:
                    if item.kind == "mtk_preloader":
                        dest = os.path.join(loaders_dir, "preloaders", item.filename)
                        if sha256_file(dest) == item.sha256:
                            loaders_skipped += 1
                            continue
                        payload = downloader(item.url, timeout, _MAX_LOADER_BYTES)
                        _verify_payload(payload, item.sha256, item.size, item.filename)
                        if _PRELOADER_MAGIC not in payload:
                            raise OtaError(f"{item.filename}: invalid MTK preloader header")
                        _atomic_write_bytes(dest, payload)
                        loaders_added.append(item.filename)

                    elif item.kind == "spd_fdl":
                        slug = chip_folder_slug(item.target)
                        dest = os.path.join(loaders_dir, "spd", slug, item.filename)
                        if sha256_file(dest) == item.sha256:
                            loaders_skipped += 1
                            continue
                        payload = downloader(item.url, timeout, _MAX_LOADER_BYTES)
                        _verify_payload(payload, item.sha256, item.size, item.filename)
                        tmp_fdl = os.path.join(stage_root, f"check_{item.filename}")
                        Path(tmp_fdl).write_bytes(payload)
                        if is_encrypted_fdl(tmp_fdl):
                            raise OtaError(
                                f"{item.filename}: encrypted Pandora PND_SPRD/ustar archive refused"
                            )
                        _atomic_write_bytes(dest, payload)
                        loaders_added.append(f"{slug}/{item.filename}")

                    elif item.kind == "mtk_da":
                        chip_dir = chip_folder_slug(item.target)
                        existing = os.path.join(loaders_dir, chip_dir, item.filename)
                        existing_aio = os.path.join(loaders_dir, "allinone", item.filename)
                        if sha256_file(existing) == item.sha256 or sha256_file(existing_aio) == item.sha256:
                            loaders_skipped += 1
                            continue
                        payload = downloader(item.url, timeout, _MAX_LOADER_BYTES)
                        _verify_payload(payload, item.sha256, item.size, item.filename)
                        if not payload.startswith(_DA_MAGIC):
                            raise OtaError(f"{item.filename}: missing MTK_DOWNLOAD_AGENT header")
                        dest_stage = os.path.join(da_stage, chip_dir, item.filename)
                        Path(dest_stage).parent.mkdir(parents=True, exist_ok=True)
                        Path(dest_stage).write_bytes(payload)
                        staged_da = True

                if staged_da:
                    imp = import_da_folder(da_stage, loaders_dir)
                    loaders_added.extend(sorted({rel for rel, _chip in imp.added}))
                    loaders_skipped += len(imp.skipped)
    except Exception as exc:
        return OtaUpdateResult(
            False,
            manifest_updated_at=manifest.updated_at,
            models_updated=models_updated,
            models_count=models_count,
            spd_profiles_updated=spd_profiles_updated,
            loaders_added=loaders_added,
            loaders_skipped=loaders_skipped,
            signature_verified=signature_verified,
            error=str(exc) or type(exc).__name__,
        )

    up_to_date = not models_updated and not spd_profiles_updated and not loaders_added
    return OtaUpdateResult(
        ok=True,
        manifest_updated_at=manifest.updated_at,
        models_updated=models_updated,
        models_count=models_count,
        spd_profiles_updated=spd_profiles_updated,
        loaders_added=loaders_added,
        loaders_skipped=loaders_skipped,
        already_up_to_date=up_to_date,
        signature_verified=signature_verified,
    )


def ota_summary_text(result: OtaUpdateResult, lang: str = "ar") -> str:
    """Human-readable Arabic or English summary of an OTA update run."""
    if not result.ok:
        prefix = "✖ فشل التحديث السحابي (OTA)" if lang == "ar" else "✖ OTA update failed"
        return f"{prefix}: {result.error}"
    sig_tag = " [Ed25519 ✓]" if result.signature_verified else ""
    if result.already_up_to_date:
        if lang == "ar":
            return f"✔ قاعدة الموديلات واللودرات محدّثة بالفعل ({result.models_count} موديل){sig_tag}"
        return f"✔ Models DB & loaders are already up to date ({result.models_count} models){sig_tag}"
    parts: list[str] = []
    if result.models_updated:
        parts.append(
            f"تم تحديث قاعدة الموديلات ({result.models_count} موديل)"
            if lang == "ar"
            else f"Models DB updated ({result.models_count} models)"
        )
    if result.spd_profiles_updated:
        parts.append(
            "تم تحديث ملفات عناوين SPD" if lang == "ar" else "SPD profiles updated"
        )
    if result.loaders_added:
        parts.append(
            f"لودرات جديدة: {len(result.loaders_added)}"
            if lang == "ar"
            else f"New loaders: {len(result.loaders_added)}"
        )
    joined = " | ".join(parts)
    return f"✔ {joined}{sig_tag}"
