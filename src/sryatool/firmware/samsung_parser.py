"""Official Samsung Odin (.tar / .tar.md5) firmware parser & Anti-Rollback BIT validator.

Pure Python (no Qt). Streams .tar.md5 integrity digests without loading multi-GB
archives into RAM, classifies BL/AP/CP/CSC/HOME_CSC slots, extracts model & BIT
(SW REV), and flags protected EFS/calibration partitions.
"""

from __future__ import annotations

import hashlib
import os
import re
import tarfile
from dataclasses import dataclass, field
from pathlib import Path

from sryatool.core.security_inspector import parse_samsung_bit
from sryatool.scatter.parser import is_protected

_SLOT_PREFIX_RE = re.compile(r"^(HOME_CSC|BL|AP|CP|CSC)[_\-.]", re.IGNORECASE)
_MD5_FOOTER_RE = re.compile(rb"([0-9a-fA-F]{32})\s{1,2}([A-Za-z0-9._\-+ ()]+)\r?\n?$")
_MODEL_TOKEN_RE = re.compile(r"\b(SM-[A-Z]\d{3}[A-Z0-9]{0,3}|[A-Z]\d{3}[A-Z0-9]{1,3})(?=[A-Z]{2}[US][0-9A-Z]|[_.-]|$)")
_IO_CHUNK = 1024 * 1024  # 1 MiB streaming buffer


@dataclass(frozen=True)
class SamsungFirmwareEntry:
    member_name: str
    partition_name: str
    size: int
    compressed_lz4: bool
    is_pit: bool
    is_protected: bool


@dataclass(frozen=True)
class SamsungSlot:
    slot: str  # "BL" | "AP" | "CP" | "CSC" | "HOME_CSC" | "OTHER"
    path: str
    file_size: int
    md5_checked: bool
    md5_ok: bool
    md5_error: str | None
    model_hint: str | None
    bit_version: int | None
    entries: tuple[SamsungFirmwareEntry, ...] = ()

    @property
    def protected_entries(self) -> list[SamsungFirmwareEntry]:
        return [e for e in self.entries if e.is_protected]

    @property
    def writable_entries(self) -> list[SamsungFirmwareEntry]:
        return [e for e in self.entries if not e.is_protected and not e.is_pit]

    @property
    def pit_entries(self) -> list[SamsungFirmwareEntry]:
        return [e for e in self.entries if e.is_pit]


@dataclass(frozen=True)
class SamsungFirmwarePackage:
    slots: tuple[SamsungSlot, ...]
    model_hint: str | None = None
    bit_version: int | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors and bool(self.slots)


def detect_slot_type(filename: str) -> str:
    base = os.path.basename(filename)
    m = _SLOT_PREFIX_RE.match(base)
    return m.group(1).upper() if m else "OTHER"


def _extract_model_hint(filename: str) -> str | None:
    stem = os.path.basename(filename).upper()
    m = re.search(r"(SM-[A-Z]\d{3}[A-Z0-9]{0,3})", stem)
    if m:
        return m.group(1)
    # Standard Samsung PDA prefix like A145FXXU6CXA1 -> SM-A145F
    m2 = re.search(r"(?:^|[_.\-])([A-Z]\d{3}[A-Z0-9]{1,3})[A-Z]{2}[US][0-9A-Z]", stem)
    if m2:
        return f"SM-{m2.group(1)}"
    return None


def _partition_from_member(member_name: str) -> tuple[str, bool, bool]:
    base = os.path.basename(member_name)
    low = base.lower()
    is_pit = low.endswith(".pit")
    compressed_lz4 = low.endswith(".lz4")
    stem = low[:-4] if compressed_lz4 else low
    for ext in (".img", ".bin", ".mbn", ".elf", ".ext4", ".pit"):
        if stem.endswith(ext):
            stem = stem[: -len(ext)]
            break
    return stem, compressed_lz4, is_pit


def verify_tar_md5(path: str | Path) -> tuple[bool, str | None]:
    """Stream-verify the trailing MD5 line appended to an official Samsung ``.tar.md5`` file.

    Returns ``(True, None)`` if valid, or ``(False, reason)`` if corrupted/truncated.
    """
    p = Path(path)
    if not p.is_file():
        return False, f"file not found: {p}"
    total_size = p.stat().st_size
    if total_size < 64:
        return False, "file is too small to be a valid .tar.md5 archive"

    tail_len = min(512, total_size)
    with p.open("rb") as handle:
        handle.seek(total_size - tail_len)
        tail = handle.read(tail_len)

    # Locate trailing "<32-hex>  <filename>\n" right after the tar's 512-byte zero blocks
    m = _MD5_FOOTER_RE.search(tail)
    if not m:
        return False, "missing or invalid Samsung .tar.md5 trailing checksum footer"

    expected_md5 = m.group(1).decode("ascii").lower()
    footer_offset = total_size - tail_len + m.start()
    if footer_offset <= 0:
        return False, "empty tar payload before .tar.md5 footer"

    digest = hashlib.md5()
    remaining = footer_offset
    with p.open("rb") as handle:
        while remaining > 0:
            chunk = handle.read(min(_IO_CHUNK, remaining))
            if not chunk:
                break
            digest.update(chunk)
            remaining -= len(chunk)
    actual_md5 = digest.hexdigest().lower()
    if actual_md5 != expected_md5:
        return False, f"MD5 mismatch (expected {expected_md5[:12]}…, got {actual_md5[:12]}…)"
    return True, None


def parse_samsung_archive(path: str | Path, verify_md5: bool = True) -> SamsungSlot:
    """Inspect a single Samsung ``.tar`` or ``.tar.md5`` Odin archive."""
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"Samsung firmware archive not found: {p}")
    size = p.stat().st_size
    if size == 0:
        raise ValueError(f"Samsung firmware archive is empty: {p.name}")

    low = p.name.lower()
    is_md5 = low.endswith(".tar.md5")
    md5_checked = False
    md5_ok = True
    md5_error: str | None = None
    if is_md5 and verify_md5:
        md5_checked = True
        md5_ok, md5_error = verify_tar_md5(p)

    entries: list[SamsungFirmwareEntry] = []
    try:
        with tarfile.open(p, mode="r:*") as archive:
            for member in archive.getmembers():
                if not member.isfile():
                    continue
                part_name, is_lz4, is_pit = _partition_from_member(member.name)
                entries.append(
                    SamsungFirmwareEntry(
                        member_name=member.name,
                        partition_name=part_name,
                        size=member.size,
                        compressed_lz4=is_lz4,
                        is_pit=is_pit,
                        is_protected=is_protected(part_name, "samsung"),
                    )
                )
    except (tarfile.TarError, OSError) as exc:
        raise ValueError(f"corrupt Samsung tar archive {p.name}: {exc}") from exc

    if not entries:
        raise ValueError(f"Samsung archive {p.name} contains no firmware files")

    return SamsungSlot(
        slot=detect_slot_type(p.name),
        path=str(p.resolve()),
        file_size=size,
        md5_checked=md5_checked,
        md5_ok=md5_ok,
        md5_error=md5_error,
        model_hint=_extract_model_hint(p.name),
        bit_version=parse_samsung_bit(p.name),
        entries=tuple(entries),
    )


def parse_samsung_package(
    paths: list[str | Path],
    device_model: str | None = None,
    device_bit: int | None = None,
    verify_md5: bool = True,
) -> SamsungFirmwarePackage:
    """Inspect a full 1..4 file Samsung Odin firmware set with BIT Anti-Rollback & model guards."""
    slots: list[SamsungSlot] = []
    errors: list[str] = []
    warnings: list[str] = []

    if not paths:
        return SamsungFirmwarePackage((), errors=("لم يتم تحديد أي ملف فلاشة سامسونج (.tar / .tar.md5).",))

    for raw_path in paths:
        try:
            slot = parse_samsung_archive(raw_path, verify_md5=verify_md5)
            slots.append(slot)
            if slot.md5_checked and not slot.md5_ok:
                errors.append(f"{os.path.basename(slot.path)}: فشل التحقق من بصمة MD5 ({slot.md5_error})")
        except ValueError as exc:
            errors.append(str(exc))

    models = sorted({s.model_hint for s in slots if s.model_hint})
    bits = sorted({s.bit_version for s in slots if s.bit_version is not None})

    if len(models) > 1:
        errors.append(f"تعارض طراز الفلاشة بين الملفات المختارة: {', '.join(models)}")
    if len(bits) > 1:
        errors.append(f"تعارض رقم الحماية (BIT) بين ملفات الفلاشة: {', '.join(f'BIT {b}' for b in bits)}")

    pkg_model = models[0] if len(models) == 1 else None
    pkg_bit = bits[0] if len(bits) == 1 else None

    # Model compatibility guard
    if device_model and pkg_model:
        dev_norm = device_model.strip().upper()
        if not dev_norm.startswith("SM-") and re.match(r"^[A-Z]\d{3}", dev_norm):
            dev_norm = f"SM-{dev_norm}"
        if dev_norm != pkg_model.upper():
            errors.append(
                f"عدم تطابق الطراز: الجهاز المتصل ({dev_norm}) يختلف عن الفلاشة ({pkg_model})."
            )

    # Strict Anti-Rollback BIT Guard!
    if device_bit is not None and pkg_bit is not None and pkg_bit < device_bit:
        errors.append(
            f"منع خفض الحماية (Anti-Rollback): الهاتف على BIT {device_bit} ولا يمكن تفليش فلاشة BIT {pkg_bit}."
        )

    # Warn if protected EFS partitions appear inside any archive (they will be excluded from plan)
    protected_names = sorted({e.partition_name for s in slots for e in s.protected_entries})
    if protected_names:
        warnings.append(
            f"تم استبعاد الأقسام المحمية تلقائيًا من التفليش: {', '.join(protected_names)}"
        )

    slot_names = {s.slot for s in slots}
    if "CSC" in slot_names and "HOME_CSC" in slot_names:
        warnings.append("تم اختيار CSC وHOME_CSC معًا؛ اختر HOME_CSC للحفاظ على البيانات أو CSC للضبط الكامل.")

    return SamsungFirmwarePackage(
        slots=tuple(slots),
        model_hint=pkg_model,
        bit_version=pkg_bit,
        errors=tuple(errors),
        warnings=tuple(warnings),
    )
