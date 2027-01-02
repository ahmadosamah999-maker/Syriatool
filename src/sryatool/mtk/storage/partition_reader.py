"""MTK_STORAGE_INFORMATION_ENGINE & MTK_PARTITION_READER (GPT / PMT).

Implements Sections 7 & 8 of SYRIATOOL — MTK ENGINE V1.0.
Pure Python (no Qt). Parses binary EFI GPT tables (with CRC32 validation) and
legacy MediaTek PMT tables, and models eMMC/UFS storage metadata with explicit
provenance.
"""

from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass, field
from typing import Any

from sryatool.mtk.errors import MtkEngineError, MtkErrorCode, make_error
from sryatool.mtk.models import FieldSource, ProvenanceField

_GPT_SIG = b"EFI PART"
_PMT_LINE_RE = re.compile(
    r"^\s*([A-Za-z0-9_.-]+)\s+(0x[0-9a-fA-F]+)\s+(0x[0-9a-fA-F]+)(?:\s+(\S+))?\s*$"
)


@dataclass(frozen=True)
class StorageInfo:
    """Section 7 storage metadata with explicit read-source distinction."""

    storage_type: ProvenanceField[str] = field(default_factory=lambda: ProvenanceField(None, FieldSource.UNKNOWN))
    capacity_bytes: ProvenanceField[int] = field(default_factory=lambda: ProvenanceField(None, FieldSource.UNKNOWN))
    logical_units: tuple[str, ...] = ()
    block_size: int = 512
    health_info: ProvenanceField[str] = field(default_factory=lambda: ProvenanceField(None, FieldSource.UNKNOWN))
    partition_table_type: ProvenanceField[str] = field(default_factory=lambda: ProvenanceField(None, FieldSource.UNKNOWN))
    read_access_status: str = "Unknown"

    def to_dict(self) -> dict[str, Any]:
        return {
            "StorageType": self.storage_type.to_dict(),
            "CapacityBytes": self.capacity_bytes.to_dict(),
            "LogicalUnits": list(self.logical_units),
            "BlockSize": self.block_size,
            "StorageHealthInfo": self.health_info.to_dict(),
            "PartitionTableType": self.partition_table_type.to_dict(),
            "ReadAccessStatus": self.read_access_status,
        }


@dataclass(frozen=True)
class PartitionEntry:
    """All 11 Partition Map fields required by Section 8."""

    partition_name: str
    start_address: int
    partition_size: int
    end_address: int
    region: str = "USER"
    storage_type: str = "Unknown"
    partition_type: str = "NORMAL"
    image_file: str = ""
    read_status: str = "Unknown"
    source: str = "Unknown"
    verification_status: str = "Not Verified"

    def to_dict(self) -> dict[str, Any]:
        return {
            "PartitionName": self.partition_name,
            "StartAddress": hex(self.start_address),
            "PartitionSize": hex(self.partition_size),
            "EndAddress": hex(self.end_address),
            "Region": self.region,
            "StorageType": self.storage_type,
            "PartitionType": self.partition_type,
            "ImageFile": self.image_file,
            "ReadStatus": self.read_status,
            "Source": self.source,
            "VerificationStatus": self.verification_status,
        }


def parse_gpt_bytes(
    raw: bytes,
    *,
    sector_size: int = 512,
    storage_type: str = "eMMC",
    region: str = "USER",
) -> list[PartitionEntry]:
    """Parse a binary EFI GPT image (protective MBR + header + entries) with CRC32 checks."""
    if len(raw) < sector_size * 2:
        raise MtkEngineError(
            make_error(MtkErrorCode.PARTITION_MAP_MISMATCH, "gpt_parse", raw_detail="GPT buffer too short")
        )

    hdr_offset = sector_size if raw[sector_size : sector_size + 8] == _GPT_SIG else 0
    if raw[hdr_offset : hdr_offset + 8] != _GPT_SIG:
        raise MtkEngineError(
            make_error(MtkErrorCode.PARTITION_MAP_MISMATCH, "gpt_parse", raw_detail="Missing EFI PART signature")
        )

    hdr_size = struct.unpack_from("<I", raw, hdr_offset + 12)[0]
    if hdr_size < 92 or hdr_offset + hdr_size > len(raw):
        raise MtkEngineError(
            make_error(MtkErrorCode.PARTITION_MAP_MISMATCH, "gpt_parse", raw_detail="Invalid GPT header size")
        )

    stored_hdr_crc = struct.unpack_from("<I", raw, hdr_offset + 16)[0]
    hdr_copy = bytearray(raw[hdr_offset : hdr_offset + hdr_size])
    struct.pack_into("<I", hdr_copy, 16, 0)
    if (zlib.crc32(hdr_copy) & 0xFFFFFFFF) != stored_hdr_crc:
        raise MtkEngineError(
            make_error(MtkErrorCode.PARTITION_MAP_MISMATCH, "gpt_parse", raw_detail="GPT header CRC32 mismatch")
        )

    part_lba, num_entries, entry_size, stored_arr_crc = struct.unpack_from("<QIII", raw, hdr_offset + 72)
    arr_offset = (part_lba * sector_size) if hdr_offset == sector_size else sector_size
    arr_len = num_entries * entry_size
    if entry_size < 128 or arr_offset + arr_len > len(raw):
        raise MtkEngineError(
            make_error(MtkErrorCode.PARTITION_MAP_MISMATCH, "gpt_parse", raw_detail="GPT entry array out of bounds")
        )

    arr_bytes = raw[arr_offset : arr_offset + arr_len]
    if (zlib.crc32(arr_bytes) & 0xFFFFFFFF) != stored_arr_crc:
        raise MtkEngineError(
            make_error(MtkErrorCode.PARTITION_MAP_MISMATCH, "gpt_parse", raw_detail="GPT entries CRC32 mismatch")
        )

    entries: list[PartitionEntry] = []
    for idx in range(num_entries):
        base = idx * entry_size
        type_guid = arr_bytes[base : base + 16]
        if type_guid == b"\x00" * 16:
            continue
        first_lba, last_lba, _attrs = struct.unpack_from("<QQQ", arr_bytes, base + 32)
        name_raw = arr_bytes[base + 56 : base + 128]
        name = name_raw.decode("utf-16-le", errors="ignore").split("\x00", 1)[0].strip()
        if not name or last_lba < first_lba:
            continue
        start_addr = first_lba * sector_size
        size_bytes = (last_lba - first_lba + 1) * sector_size
        entries.append(
            PartitionEntry(
                partition_name=name,
                start_address=start_addr,
                partition_size=size_bytes,
                end_address=start_addr + size_bytes - 1,
                region=region,
                storage_type=storage_type,
                partition_type="GPT",
                read_status="Readable",
                source="GPT",
                verification_status="CRC32 Verified",
            )
        )
    return entries


def parse_pmt_text(text: str, *, storage_type: str = "eMMC") -> list[PartitionEntry]:
    """Parse legacy MediaTek PMT text dump (`name 0xstart 0xsize [region]`)."""
    entries: list[PartitionEntry] = []
    for line in (text or "").splitlines():
        m = _PMT_LINE_RE.match(line)
        if not m:
            continue
        name = m.group(1)
        start = int(m.group(2), 16)
        size = int(m.group(3), 16)
        region = m.group(4) or "USER"
        if size <= 0:
            continue
        entries.append(
            PartitionEntry(
                partition_name=name,
                start_address=start,
                partition_size=size,
                end_address=start + size - 1,
                region=region,
                storage_type=storage_type,
                partition_type="PMT",
                read_status="Readable",
                source="PMT",
                verification_status="Parsed",
            )
        )
    return entries
