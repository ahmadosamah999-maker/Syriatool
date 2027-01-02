"""Package D acceptance tests: SYRIATOOL_MTK_DATABASE (6 tables, provenance & compatibility export)."""

from __future__ import annotations

from pathlib import Path

import pytest

from sryatool.mtk.database import MtkDatabase


def test_mtk_database_creates_all_six_tables_and_enforces_source(tmp_path: Path) -> None:
    db_path = tmp_path / "MTK_Engine.db"
    with MtkDatabase(str(db_path)) as db:
        assert {"CHIPS", "DEVICES", "PROTOCOLS", "FIRMWARE", "FIRMWARE_FILES", "OPERATIONS"} <= db.table_names()

        with pytest.raises(ValueError):
            db.upsert_chip(chip_id="c1", hardware_code="0x0707", soc_name="MT6768", source="  ")

        db.upsert_chip(
            chip_id="0x0707_8a00",
            hardware_code="0x0707",
            hardware_subcode="0x8a00",
            soc_name="MT6768",
            architecture="ARMv8-A",
            storage_support="eMMC",
            da_protocol_generation="XFlash V5",
            source="Direct Chip Read",
            verification_date="2027-01-02T00:00:00Z",
        )
        db.upsert_device(
            manufacturer="Infinix",
            model="X6833B",
            board="X6833B",
            soc="MT6789",
            storage_type="UFS",
            region="MEA",
            verified_status="Pending Verification",
            source="Local Database Match",
            verification_date="2027-01-02T00:00:00Z",
        )
        db.upsert_protocol(
            protocol_name="MTK_XML_V6",
            generation="XML V6",
            supported_chip_families="Helio G99,Dimensity",
            reference_source="Official Vendor DA",
            verification_date="2027-01-02T00:00:00Z",
        )
        db.record_firmware(
            firmware_id="FW_X6833B_001",
            manufacturer="Infinix",
            model="X6833B",
            board="X6833B",
            version="X6833B-H978-T-240101",
            source="Official Package",
            signature_status="Signed",
            verification_date="2027-01-02T00:00:00Z",
            files=[
                {
                    "partition_name": "boot",
                    "file_name": "boot.img",
                    "file_size": 33554432,
                    "sha256": "a" * 64,
                    "compatibility_status": "Verified",
                }
            ],
        )
        db.record_operation(
            operation_id="OP-001",
            device_id="X6833B",
            operation_type="READ_AND_BACKUP",
            start_time="2027-01-02T12:00:00Z",
            end_time="2027-01-02T12:01:10Z",
            status="SUCCESS_VERIFIED",
            report_path="reports/op_001.json",
            tested_mode="DA Session",
            tested_operations=("read_info", "partition_map", "backup_nv"),
            unsupported_operations=("sla_bypass",),
            firmware_version="X6833B-H978-T-240101",
        )

        md_path = tmp_path / "compatibility_matrix.md"
        db.export_compatibility_table(str(md_path))
        content = md_path.read_text(encoding="utf-8")
        assert "X6833B" in content
        assert "SUCCESS_VERIFIED" in content
        assert "sla_bypass" in content
