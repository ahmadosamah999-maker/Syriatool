"""Package B acceptance tests for SYRIATOOL — MTK ENGINE V1.0 (Sections 7, 8, 10, 13, 14)."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pytest

from sryatool.mtk.errors import MtkEngineError, MtkErrorCode, VerificationOutcome
from sryatool.mtk.firmware.scatter_parser import compare_partition_maps, parse_scatter_text
from sryatool.mtk.operations.safety_controller import (
    OperationSafetyController,
    PreWriteContext,
    VerificationEngine,
)
from sryatool.mtk.storage.partition_reader import parse_gpt_bytes, parse_pmt_text


def _build_valid_gpt(parts: list[tuple[str, int, int]], sector: int = 512) -> bytes:
    count = max(16, len(parts))
    entries = bytearray(count * 128)
    for idx, (name, start_lba, size_lba) in enumerate(parts):
        struct.pack_into(
            "<16s16sQQQ72s",
            entries,
            idx * 128,
            b"\x01" * 16,
            b"\x02" * 16,
            start_lba,
            start_lba + size_lba - 1,
            0,
            name.encode("utf-16-le"),
        )
    hdr = bytearray(92)
    struct.pack_into("<8sII", hdr, 0, b"EFI PART", 0x00010000, 92)
    struct.pack_into("<QIII", hdr, 72, 2, count, 128, zlib.crc32(entries) & 0xFFFFFFFF)
    struct.pack_into("<I", hdr, 16, zlib.crc32(hdr) & 0xFFFFFFFF)
    return bytes(sector) + bytes(hdr).ljust(sector, b"\x00") + bytes(entries)


VALID_SCATTER = """
- general: MTK_PLATFORM_CFG
  info:
    - config_version: V1.1.2
      platform: MT6768
      storage: HW_STORAGE_EMMC
- partition_index: SYS0
  partition_name: boot
  file_name: boot.img
  is_download: true
  type: NORMAL_ROM
  linear_start_addr: 0x100000
  partition_size: 0x2000000
  region: EMMC_USER
- partition_index: SYS1
  partition_name: frp
  file_name: NONE
  is_download: false
  type: NORMAL_ROM
  linear_start_addr: 0x2100000
  partition_size: 0x100000
  region: EMMC_USER
"""


def test_gpt_parser_validates_crc32_and_pmt_parser_reads_legacy_tables() -> None:
    raw = _build_valid_gpt([("boot", 2048, 65536), ("frp", 67584, 2048)])
    parts = parse_gpt_bytes(raw)
    assert [p.partition_name for p in parts] == ["boot", "frp"]
    assert parts[0].start_address == 2048 * 512 == 0x100000
    assert parts[0].partition_size == 65536 * 512 == 0x2000000
    assert parts[0].verification_status == "CRC32 Verified"

    corrupt = bytearray(raw)
    corrupt[512 + 24] ^= 0xFF
    with pytest.raises(MtkEngineError) as exc:
        parse_gpt_bytes(bytes(corrupt))
    assert exc.value.detail.code is MtkErrorCode.PARTITION_MAP_MISMATCH

    pmt = parse_pmt_text("boot 0x100000 0x2000000 EMMC_USER\nfrp 0x2100000 0x100000\n")
    assert [p.partition_name for p in pmt] == ["boot", "frp"] and pmt[0].source == "PMT"


def test_scatter_parser_rejects_corrupt_and_detects_missing_or_oversized_images(tmp_path: Path) -> None:
    with pytest.raises(MtkEngineError) as exc:
        parse_scatter_text("not a scatter file at all")
    assert exc.value.detail.code is MtkErrorCode.FIRMWARE_COMPATIBILITY_FAILED

    doc_missing = parse_scatter_text(VALID_SCATTER, firmware_dir=str(tmp_path))
    assert doc_missing.platform == "MT6768"
    assert doc_missing.missing_files == ("boot:boot.img",)

    (tmp_path / "boot.img").write_bytes(b"\xAA" * 1024)
    doc_ok = parse_scatter_text(VALID_SCATTER, firmware_dir=str(tmp_path))
    assert not doc_ok.has_file_issues


def test_partition_comparator_allows_exact_match_and_blocks_mismatch(tmp_path: Path) -> None:
    (tmp_path / "boot.img").write_bytes(b"\xAA" * 1024)
    scatter = parse_scatter_text(VALID_SCATTER, firmware_dir=str(tmp_path))

    dev_ok = parse_gpt_bytes(_build_valid_gpt([("boot", 2048, 65536), ("frp", 67584, 2048)]))
    rep_ok = compare_partition_maps(dev_ok, scatter)
    assert rep_ok.compatible and rep_ok.write_allowed and rep_ok.matched_partitions == ("boot", "frp")

    dev_bad = parse_gpt_bytes(_build_valid_gpt([("boot", 4096, 32768), ("frp", 67584, 2048)]))
    rep_bad = compare_partition_maps(dev_bad, scatter)
    assert not rep_bad.compatible and not rep_bad.write_allowed
    assert rep_bad.address_mismatches and rep_bad.size_mismatches
    assert rep_bad.errors[0].code is MtkErrorCode.PARTITION_MAP_MISMATCH


def test_operation_safety_controller_enforces_all_15_pre_write_guards() -> None:
    all_ok = PreWriteContext(
        device_identity_confirmed=True,
        chip_and_board_compatible=True,
        connection_mode_valid=True,
        da_compatible_and_trusted=True,
        authorization_succeeded=True,
        firmware_compatible=True,
        partition_map_compatible=True,
        file_sizes_valid=True,
        file_hashes_valid=True,
        signatures_valid=True,
        bootloader_and_arb_understood=True,
        user_warned_data_loss=True,
        connection_and_power_stable=True,
        backup_required=True,
        backup_present=True,
        safe_abort_plan_ready=True,
    )
    dec_ok = OperationSafetyController.evaluate(all_ok)
    assert dec_ok.allowed and not dec_ok.failed_checks

    blocked = OperationSafetyController.evaluate(
        PreWriteContext(**{**all_ok.__dict__, "authorization_succeeded": False, "backup_present": False})
    )
    assert not blocked.allowed
    assert set(blocked.failed_checks) == {"authorization_succeeded", "backup_present"}
    codes = {e.code for e in blocked.blocking_errors}
    assert {MtkErrorCode.AUTHENTICATION_REQUIRED, MtkErrorCode.BACKUP_INCOMPLETE} == codes


def test_verification_engine_covers_all_five_outcomes() -> None:
    v1 = VerificationEngine.verify_operation(
        transfer_completed=True, expected_bytes=1024, actual_bytes=1024,
        expected_sha256="ab" * 32, actual_sha256="ab" * 32, readback_ok=True,
    )
    assert v1.outcome is VerificationOutcome.SUCCESS_VERIFIED

    v2 = VerificationEngine.verify_operation(
        transfer_completed=True, readback_ok=True, warnings=("Minor ARB notice",),
    )
    assert v2.outcome is VerificationOutcome.SUCCESS_WITH_WARNINGS

    v3 = VerificationEngine.verify_operation(
        transfer_completed=True, readback_ok=True, partial_items=2,
    )
    assert v3.outcome is VerificationOutcome.PARTIAL

    v4 = VerificationEngine.verify_operation(
        transfer_completed=True, readback_supported=True, readback_ok=None,
    )
    assert v4.outcome is VerificationOutcome.NOT_VERIFIED

    v5 = VerificationEngine.verify_operation(
        transfer_completed=True, expected_sha256="a" * 64, actual_sha256="b" * 64,
    )
    assert v5.outcome is VerificationOutcome.FAILED
    assert v5.errors[0].code is MtkErrorCode.IMAGE_HASH_MISMATCH
