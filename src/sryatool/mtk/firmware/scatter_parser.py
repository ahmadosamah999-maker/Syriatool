"""MTK_SCATTER_PARSER & FirmwareComparator (Sections 8 & 10).

Safely parses MediaTek Scatter files without executing any embedded content,
validates image files and sizes, and compares Scatter against the live device
GPT/PMT partition map — blocking writes on any unresolved conflict.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any

from sryatool.mtk.errors import MtkEngineError, MtkErrorCode, MtkErrorDetail, make_error
from sryatool.mtk.storage.partition_reader import PartitionEntry

_KV_RE = re.compile(r"^\s*-?\s*([A-Za-z0-9_]+)\s*:\s*(.*?)\s*$")


@dataclass(frozen=True)
class ScatterDocument:
    platform: str
    storage_type: str
    partitions: tuple[PartitionEntry, ...]
    missing_files: tuple[str, ...] = ()
    oversized_files: tuple[str, ...] = ()
    duplicate_partitions: tuple[str, ...] = ()

    @property
    def has_file_issues(self) -> bool:
        return bool(self.missing_files or self.oversized_files or self.duplicate_partitions)

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "storage_type": self.storage_type,
            "partition_count": len(self.partitions),
            "missing_files": list(self.missing_files),
            "oversized_files": list(self.oversized_files),
            "duplicate_partitions": list(self.duplicate_partitions),
            "partitions": [p.to_dict() for p in self.partitions],
        }


@dataclass(frozen=True)
class PartitionComparisonReport:
    compatible: bool
    write_allowed: bool
    matched_partitions: tuple[str, ...] = ()
    address_mismatches: tuple[str, ...] = ()
    size_mismatches: tuple[str, ...] = ()
    missing_on_device: tuple[str, ...] = ()
    duplicate_names: tuple[str, ...] = ()
    boundary_overflows: tuple[str, ...] = ()
    errors: tuple[MtkErrorDetail, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "compatible": self.compatible,
            "write_allowed": self.write_allowed,
            "matched_partitions": list(self.matched_partitions),
            "address_mismatches": list(self.address_mismatches),
            "size_mismatches": list(self.size_mismatches),
            "missing_on_device": list(self.missing_on_device),
            "duplicate_names": list(self.duplicate_names),
            "boundary_overflows": list(self.boundary_overflows),
            "errors": [e.code.value for e in self.errors],
        }


def _parse_int(raw: str | None) -> int | None:
    if not raw:
        return None
    s = raw.strip().strip('"').strip("'")
    if not s:
        return None
    try:
        return int(s, 16 if s.lower().startswith("0x") else 10)
    except ValueError:
        return None


def parse_scatter_text(text: str, *, firmware_dir: str | None = None) -> ScatterDocument:
    """Parse a MediaTek Scatter text file strictly (rejects corrupt/empty files)."""
    if not text or not text.strip():
        raise MtkEngineError(
            make_error(MtkErrorCode.FIRMWARE_COMPATIBILITY_FAILED, "scatter_parse", raw_detail="Empty scatter file")
        )

    platform = ""
    storage_type = "Unknown"
    raw_blocks: list[dict[str, str]] = []
    current: dict[str, str] | None = None

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m = _KV_RE.match(line)
        if not m:
            continue
        key, val = m.group(1).strip(), m.group(2).strip().strip('"').strip("'")
        if key == "platform" and not platform:
            platform = val
        elif key == "storage" and storage_type == "Unknown":
            storage_type = val
        elif key == "partition_index":
            if current is not None:
                raw_blocks.append(current)
            current = {key: val}
        elif current is not None:
            current[key] = val

    if current is not None:
        raw_blocks.append(current)

    if not platform or not raw_blocks:
        raise MtkEngineError(
            make_error(
                MtkErrorCode.FIRMWARE_COMPATIBILITY_FAILED,
                "scatter_parse",
                raw_detail="Corrupt or non-MediaTek scatter (missing platform or partition blocks)",
            )
        )

    entries: list[PartitionEntry] = []
    seen_names: set[str] = set()
    duplicates: list[str] = []
    missing_files: list[str] = []
    oversized_files: list[str] = []

    for blk in raw_blocks:
        name = blk.get("partition_name", "").strip()
        start = _parse_int(blk.get("linear_start_addr") or blk.get("physical_start_addr"))
        size = _parse_int(blk.get("partition_size"))
        if not name or start is None or size is None or size < 0:
            raise MtkEngineError(
                make_error(
                    MtkErrorCode.FIRMWARE_COMPATIBILITY_FAILED,
                    "scatter_parse",
                    raw_detail=f"Invalid partition block in scatter: {blk}",
                )
            )
        low_name = name.lower()
        if low_name in seen_names:
            duplicates.append(name)
        seen_names.add(low_name)

        file_name = blk.get("file_name", "").strip()
        is_download = blk.get("is_download", "").strip().lower() in ("true", "1", "yes")
        if is_download and file_name and file_name.upper() != "NONE" and firmware_dir:
            img_path = os.path.join(firmware_dir, file_name)
            if not os.path.isfile(img_path):
                missing_files.append(f"{name}:{file_name}")
            elif size > 0 and os.path.getsize(img_path) > size:
                oversized_files.append(f"{name}:{file_name} ({os.path.getsize(img_path)} > {size})")

        end_addr = start + size - 1 if size > 0 else start
        entries.append(
            PartitionEntry(
                partition_name=name,
                start_address=start,
                partition_size=size,
                end_address=end_addr,
                region=blk.get("region", "USER") or "USER",
                storage_type=storage_type,
                partition_type=blk.get("type", "NORMAL") or "NORMAL",
                image_file="" if file_name.upper() == "NONE" else file_name,
                read_status="From Scatter",
                source="Scatter",
                verification_status="Unverified Against Device",
            )
        )

    return ScatterDocument(
        platform=platform,
        storage_type=storage_type,
        partitions=tuple(entries),
        missing_files=tuple(missing_files),
        oversized_files=tuple(oversized_files),
        duplicate_partitions=tuple(duplicates),
    )


def compare_partition_maps(
    device_partitions: list[PartitionEntry] | tuple[PartitionEntry, ...],
    scatter_doc: ScatterDocument,
    *,
    storage_capacity_bytes: int | None = None,
) -> PartitionComparisonReport:
    """Compare live device GPT/PMT against Scatter and block writes on any conflict."""
    dev_by_name: dict[str, PartitionEntry] = {}
    dup_names: list[str] = list(scatter_doc.duplicate_partitions)
    for dp in device_partitions:
        k = dp.partition_name.lower()
        if k in dev_by_name:
            dup_names.append(dp.partition_name)
        dev_by_name[k] = dp

    matched: list[str] = []
    addr_mismatches: list[str] = []
    size_mismatches: list[str] = []
    missing_on_dev: list[str] = []
    overflows: list[str] = []

    for sp in scatter_doc.partitions:
        if storage_capacity_bytes is not None and sp.end_address >= storage_capacity_bytes:
            overflows.append(f"{sp.partition_name} (end {hex(sp.end_address)} >= capacity)")
        dp = dev_by_name.get(sp.partition_name.lower())
        if dp is None:
            missing_on_dev.append(sp.partition_name)
            continue
        ok_here = True
        if dp.start_address != sp.start_address:
            addr_mismatches.append(
                f"{sp.partition_name}: device={hex(dp.start_address)} vs scatter={hex(sp.start_address)}"
            )
            ok_here = False
        if dp.partition_size != sp.partition_size:
            size_mismatches.append(
                f"{sp.partition_name}: device={hex(dp.partition_size)} vs scatter={hex(sp.partition_size)}"
            )
            ok_here = False
        if ok_here:
            matched.append(sp.partition_name)

    has_conflict = bool(
        addr_mismatches or size_mismatches or missing_on_dev or dup_names or overflows or scatter_doc.has_file_issues
    )
    errors: tuple[MtkErrorDetail, ...] = ()
    if has_conflict:
        detail_parts = addr_mismatches + size_mismatches + missing_on_dev + dup_names + overflows
        errors = (
            make_error(
                MtkErrorCode.PARTITION_MAP_MISMATCH,
                "partition_compare",
                raw_detail="; ".join(detail_parts[:5]),
            ),
        )

    return PartitionComparisonReport(
        compatible=not has_conflict,
        write_allowed=not has_conflict and bool(device_partitions),
        matched_partitions=tuple(matched),
        address_mismatches=tuple(addr_mismatches),
        size_mismatches=tuple(size_mismatches),
        missing_on_device=tuple(missing_on_dev),
        duplicate_names=tuple(dict.fromkeys(dup_names)),
        boundary_overflows=tuple(overflows),
        errors=errors,
    )
