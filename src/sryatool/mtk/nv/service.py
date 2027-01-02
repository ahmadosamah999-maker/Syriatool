"""MTK_FIRMWARE_READ_ENGINE & MTK_NV_SERVICE_ENGINE (Sections 9 & 11).

Implements:
* Structured ``SYRIATOOL_MTK_BACKUP/`` layout with 5 directories:
  ``DEVICE_INFO/``, ``PARTITION_MAP/``, ``FIRMWARE/``, ``DEVICE_DATA/``, ``MANIFEST/``.
* Separation of general firmware images from sensitive NV/calibration partitions.
* Authenticated encryption (SHA-256 CTR + HMAC-SHA256, pure stdlib) for ``DEVICE_DATA/``.
* Strict original-device binding for NV restore (blocks cross-device NV restore).
* Non-destructive NV diagnostics; no generic NV wipe and no IMEI/identity editing.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sryatool.mtk.errors import (
    MtkEngineError,
    MtkErrorCode,
    MtkErrorDetail,
    VerificationOutcome,
    make_error,
)

BACKUP_ROOT_NAME = "SYRIATOOL_MTK_BACKUP"
NV_PARTITION_NAMES = frozenset({
    "nvram",
    "nvdata",
    "proinfo",
    "protect_f",
    "protect_s",
    "protect1",
    "protect2",
    "persist",
    "seccfg",
    "nvcfg",
})
_ENC_MAGIC = b"SRYANV01"


@dataclass(frozen=True)
class DeviceBinding:
    """Original device identity bound to every NV/firmware backup."""

    device_fingerprint: str
    hw_code: str
    soc_model: str
    device_model: str
    storage_type: str
    partition_map_hash: str

    def to_dict(self) -> dict[str, str]:
        return {
            "device_fingerprint": self.device_fingerprint,
            "hw_code": self.hw_code,
            "soc_model": self.soc_model,
            "device_model": self.device_model,
            "storage_type": self.storage_type,
            "partition_map_hash": self.partition_map_hash,
        }


@dataclass(frozen=True)
class BackupVerificationResult:
    outcome: VerificationOutcome
    verified_files: tuple[str, ...] = ()
    missing_files: tuple[str, ...] = ()
    corrupted_files: tuple[str, ...] = ()
    errors: tuple[MtkErrorDetail, ...] = ()


@dataclass(frozen=True)
class NvRestoreCheck:
    allowed: bool
    warnings: tuple[str, ...] = ()
    errors: tuple[MtkErrorDetail, ...] = ()


@dataclass(frozen=True)
class NvDiagnosticReport:
    present_nv_partitions: tuple[str, ...]
    missing_common_nv: tuple[str, ...]
    protected_or_unreadable: tuple[str, ...]
    healthy: bool
    notes: tuple[str, ...] = ()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _derive_keys(secret_key: bytes, salt: bytes) -> tuple[bytes, bytes]:
    enc_key = hashlib.sha256(secret_key + b":enc:" + salt).digest()
    mac_key = hashlib.sha256(secret_key + b":mac:" + salt).digest()
    return enc_key, mac_key


def _xor_keystream(data: bytes, enc_key: bytes, nonce: bytes) -> bytes:
    out = bytearray(len(data))
    counter = 0
    pos = 0
    total = len(data)
    while pos < total:
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest()
        take = min(32, total - pos)
        for i in range(take):
            out[pos + i] = data[pos + i] ^ block[i]
        pos += take
        counter += 1
    return bytes(out)


def encrypt_sensitive_bytes(plaintext: bytes, secret_key: bytes) -> bytes:
    """Encrypt sensitive NV backup bytes with SHA-256 CTR + HMAC-SHA256."""
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(16)
    enc_key, mac_key = _derive_keys(secret_key, salt)
    ciphertext = _xor_keystream(plaintext, enc_key, nonce)
    header = _ENC_MAGIC + salt + nonce
    tag = hmac.new(mac_key, header + ciphertext, hashlib.sha256).digest()
    return header + tag + ciphertext


def decrypt_sensitive_bytes(blob: bytes, secret_key: bytes) -> bytes:
    """Decrypt and authenticate an encrypted NV backup blob; raises on tamper/wrong key."""
    min_len = len(_ENC_MAGIC) + 16 + 16 + 32
    if len(blob) < min_len or not blob.startswith(_ENC_MAGIC):
        raise MtkEngineError(
            make_error(MtkErrorCode.IMAGE_HASH_MISMATCH, "nv_decrypt", raw_detail="Invalid encrypted NV header")
        )
    off = len(_ENC_MAGIC)
    salt = blob[off : off + 16]
    nonce = blob[off + 16 : off + 32]
    tag = blob[off + 32 : off + 64]
    ciphertext = blob[off + 64 :]
    enc_key, mac_key = _derive_keys(secret_key, salt)
    expected_tag = hmac.new(mac_key, blob[: off + 32] + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise MtkEngineError(
            make_error(MtkErrorCode.IMAGE_HASH_MISMATCH, "nv_decrypt", raw_detail="Encrypted NV MAC verification failed")
        )
    return _xor_keystream(ciphertext, enc_key, nonce)


def is_nv_partition(name: str) -> bool:
    low = (name or "").strip().lower()
    return low in NV_PARTITION_NAMES or low.startswith(("nvram", "nvdata", "protect"))


def create_structured_backup(
    base_dir: str,
    binding: DeviceBinding,
    *,
    chip_info: dict[str, Any],
    device_info: dict[str, Any],
    connection_report: dict[str, Any],
    partition_map: list[dict[str, Any]],
    partition_blobs: dict[str, bytes],
    expected_sizes: dict[str, int] | None = None,
    unreadable_partitions: dict[str, str] | None = None,
    encryption_key: bytes | None = None,
) -> str:
    """Create a complete ``SYRIATOOL_MTK_BACKUP/`` tree with hashes, manifest, and encrypted NV."""
    root = os.path.join(base_dir, BACKUP_ROOT_NAME)
    dirs = {
        "device_info": os.path.join(root, "DEVICE_INFO"),
        "partition_map": os.path.join(root, "PARTITION_MAP"),
        "firmware": os.path.join(root, "FIRMWARE"),
        "device_data": os.path.join(root, "DEVICE_DATA"),
        "manifest": os.path.join(root, "MANIFEST"),
    }
    for d in dirs.values():
        os.makedirs(d, exist_ok=True)

    for fname, payload in (
        ("chip_info.json", chip_info),
        ("device_info.json", device_info),
        ("connection_report.json", connection_report),
    ):
        with open(os.path.join(dirs["device_info"], fname), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)

    with open(os.path.join(dirs["partition_map"], "partition_map.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(partition_map, fh, ensure_ascii=False, indent=2)
    report_lines = [
        f"{p.get('PartitionName', '?'):20s} start={p.get('StartAddress', '?')} size={p.get('PartitionSize', '?')}"
        for p in partition_map
    ]
    with open(os.path.join(dirs["partition_map"], "partition_report.txt"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(report_lines) + "\n")

    exp_map = expected_sizes or {}
    file_hashes: dict[str, dict[str, Any]] = {}
    read_status: dict[str, dict[str, Any]] = {}
    secret = encryption_key or hashlib.sha256(
        f"sryatool:{binding.device_fingerprint}:{binding.hw_code}".encode("utf-8")
    ).digest()

    for part_name, raw in sorted(partition_blobs.items()):
        exp_size = exp_map.get(part_name, len(raw))
        complete = len(raw) == exp_size and len(raw) > 0
        sensitive = is_nv_partition(part_name)

        if sensitive:
            rel_path = f"DEVICE_DATA/{part_name}.bin.enc"
            disk_bytes = encrypt_sensitive_bytes(raw, secret)
        else:
            rel_path = f"FIRMWARE/{part_name}.bin"
            disk_bytes = raw

        full_path = os.path.join(root, rel_path)
        with open(full_path, "wb") as fh:
            fh.write(disk_bytes)

        file_hashes[rel_path] = {
            "partition": part_name,
            "sensitive": sensitive,
            "encrypted": sensitive,
            "plaintext_size": len(raw),
            "expected_size": exp_size,
            "disk_size": len(disk_bytes),
            "plaintext_sha256": sha256_bytes(raw),
            "disk_sha256": sha256_bytes(disk_bytes),
            "complete": complete,
        }
        read_status[part_name] = {
            "status": "Complete" if complete else "Partial",
            "expected_size": exp_size,
            "read_size": len(raw),
            "relative_path": rel_path,
        }

    for part_name, reason in sorted((unreadable_partitions or {}).items()):
        read_status[part_name] = {
            "status": "Protected / Unreadable",
            "reason": reason,
        }

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = {
        "schema_version": 1,
        "created_at": now_iso,
        "binding": binding.to_dict(),
        "total_files": len(file_hashes),
        "complete": all(v["complete"] for v in file_hashes.values()) and not unreadable_partitions,
    }
    for fname, payload in (
        ("file_hashes.json", file_hashes),
        ("read_status.json", read_status),
        ("backup_manifest.json", manifest),
    ):
        with open(os.path.join(dirs["manifest"], fname), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)

    return root


def verify_backup(backup_root: str) -> BackupVerificationResult:
    """Verify manifest, file existence, completeness, and SHA-256 of every archived file."""
    hashes_path = os.path.join(backup_root, "MANIFEST", "file_hashes.json")
    manifest_path = os.path.join(backup_root, "MANIFEST", "backup_manifest.json")
    if not os.path.isfile(hashes_path) or not os.path.isfile(manifest_path):
        return BackupVerificationResult(
            outcome=VerificationOutcome.FAILED,
            errors=(make_error(MtkErrorCode.BACKUP_INCOMPLETE, "backup_verify", raw_detail="Missing manifest files"),),
        )

    with open(hashes_path, encoding="utf-8") as fh:
        file_hashes = json.load(fh)

    verified: list[str] = []
    missing: list[str] = []
    corrupted: list[str] = []
    partial_found = False

    for rel_path, meta in file_hashes.items():
        full_path = os.path.join(backup_root, rel_path)
        if not os.path.isfile(full_path):
            missing.append(rel_path)
            continue
        if not meta.get("complete", False):
            partial_found = True
        if sha256_file(full_path) != meta.get("disk_sha256"):
            corrupted.append(rel_path)
            continue
        verified.append(rel_path)

    if corrupted:
        return BackupVerificationResult(
            outcome=VerificationOutcome.FAILED,
            verified_files=tuple(verified),
            missing_files=tuple(missing),
            corrupted_files=tuple(corrupted),
            errors=(make_error(MtkErrorCode.IMAGE_HASH_MISMATCH, "backup_verify", raw_detail=", ".join(corrupted)),),
        )
    if missing or partial_found:
        return BackupVerificationResult(
            outcome=VerificationOutcome.PARTIAL if verified else VerificationOutcome.FAILED,
            verified_files=tuple(verified),
            missing_files=tuple(missing),
            errors=(make_error(MtkErrorCode.BACKUP_INCOMPLETE, "backup_verify", raw_detail="Missing or partial files"),),
        )
    return BackupVerificationResult(
        outcome=VerificationOutcome.SUCCESS_VERIFIED,
        verified_files=tuple(verified),
    )


def validate_nv_restore(
    backup_root: str,
    target_device: DeviceBinding,
    *,
    user_confirmed_risk: bool,
) -> NvRestoreCheck:
    """Enforce Section 11: allow NV restore ONLY to the exact original device with consent."""
    ver = verify_backup(backup_root)
    if ver.outcome is not VerificationOutcome.SUCCESS_VERIFIED:
        return NvRestoreCheck(allowed=False, errors=ver.errors)

    manifest_path = os.path.join(backup_root, "MANIFEST", "backup_manifest.json")
    with open(manifest_path, encoding="utf-8") as fh:
        manifest = json.load(fh)
    src = manifest.get("binding") or {}

    mismatches: list[str] = []
    if src.get("device_fingerprint") != target_device.device_fingerprint:
        mismatches.append("device_fingerprint mismatch (cross-device NV restore is strictly forbidden)")
    if src.get("hw_code") != target_device.hw_code:
        mismatches.append(f"hw_code mismatch ({src.get('hw_code')} != {target_device.hw_code})")
    if src.get("storage_type") != target_device.storage_type:
        mismatches.append(f"storage_type mismatch ({src.get('storage_type')} != {target_device.storage_type})")
    if src.get("device_model") and target_device.device_model and src.get("device_model") != target_device.device_model:
        mismatches.append(f"model mismatch ({src.get('device_model')} != {target_device.device_model})")

    if mismatches:
        return NvRestoreCheck(
            allowed=False,
            errors=(
                make_error(
                    MtkErrorCode.FIRMWARE_COMPATIBILITY_FAILED,
                    "nv_restore_check",
                    raw_detail="; ".join(mismatches),
                ),
            ),
        )

    if not user_confirmed_risk:
        return NvRestoreCheck(
            allowed=False,
            warnings=("تحذير: استعادة بيانات NV قد تؤثر على المعايرة والشبكة؛ يلزم تأكيد صريح.",),
            errors=(
                make_error(
                    MtkErrorCode.OPERATION_CANCELLED,
                    "nv_restore_check",
                    raw_detail="Explicit user consent required before NV restore",
                ),
            ),
        )

    return NvRestoreCheck(
        allowed=True,
        warnings=("تم التحقق من تطابق هوية الجهاز الأصلي وبصمة النسخة الاحتياطية.",),
    )


def diagnose_nv_partitions(
    available_partitions: list[str] | tuple[str, ...],
    unreadable_partitions: list[str] | tuple[str, ...] = (),
) -> NvDiagnosticReport:
    """Read-only NV diagnostics identifying present, missing, and protected NV regions."""
    avail_low = {p.lower(): p for p in available_partitions}
    unreadable_set = {p.lower() for p in unreadable_partitions}

    present = tuple(sorted(orig for low, orig in avail_low.items() if is_nv_partition(low)))
    common = ("nvram", "nvdata", "proinfo", "persist")
    missing = tuple(c for c in common if c not in avail_low)
    protected = tuple(sorted(p for p in present if p.lower() in unreadable_set))

    notes: list[str] = []
    if not present:
        notes.append("لم يُعثر على أقسام NV في خريطة الأقسام الحالية.")
    if protected:
        notes.append(f"الأقسام المحمية من القراءة: {', '.join(protected)}")
    return NvDiagnosticReport(
        present_nv_partitions=present,
        missing_common_nv=missing,
        protected_or_unreadable=protected,
        healthy=bool(present) and not protected,
        notes=tuple(notes),
    )
