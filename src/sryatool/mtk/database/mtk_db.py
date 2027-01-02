"""SYRIATOOL_MTK_DATABASE: local SQLite store for chips, devices, protocols, firmware & ops.

Implements Sections 15 & 22 of SYRIATOOL — MTK ENGINE V1.0.
Pure Python (no Qt). Records provenance source and verification date on every entry.
"""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

_SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS CHIPS (
    chip_id TEXT PRIMARY KEY,
    hardware_code TEXT NOT NULL,
    hardware_subcode TEXT NOT NULL DEFAULT '',
    hardware_revision TEXT NOT NULL DEFAULT '',
    soc_name TEXT NOT NULL,
    architecture TEXT NOT NULL DEFAULT '',
    storage_support TEXT NOT NULL DEFAULT '',
    da_protocol_generation TEXT NOT NULL DEFAULT 'Unknown',
    security_requirements TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    verification_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS DEVICES (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    manufacturer TEXT NOT NULL,
    model TEXT NOT NULL,
    board TEXT NOT NULL DEFAULT '',
    product_code TEXT NOT NULL DEFAULT '',
    soc TEXT NOT NULL DEFAULT '',
    storage_type TEXT NOT NULL DEFAULT 'Unknown',
    region TEXT NOT NULL DEFAULT '',
    firmware_family TEXT NOT NULL DEFAULT '',
    verified_status TEXT NOT NULL DEFAULT 'Pending Verification',
    source TEXT NOT NULL,
    verification_date TEXT NOT NULL,
    UNIQUE(manufacturer, model, board, region)
);

CREATE TABLE IF NOT EXISTS PROTOCOLS (
    protocol_name TEXT PRIMARY KEY,
    generation TEXT NOT NULL,
    supported_chip_families TEXT NOT NULL DEFAULT '',
    requirements TEXT NOT NULL DEFAULT '',
    limitations TEXT NOT NULL DEFAULT '',
    reference_source TEXT NOT NULL,
    verification_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS FIRMWARE (
    firmware_id TEXT PRIMARY KEY,
    manufacturer TEXT NOT NULL,
    model TEXT NOT NULL,
    board TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT '',
    android_version TEXT NOT NULL DEFAULT '',
    build_number TEXT NOT NULL DEFAULT '',
    region TEXT NOT NULL DEFAULT '',
    bootloader_revision TEXT NOT NULL DEFAULT '',
    partition_scheme TEXT NOT NULL DEFAULT 'GPT',
    source TEXT NOT NULL,
    signature_status TEXT NOT NULL DEFAULT 'Unknown',
    verification_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS FIRMWARE_FILES (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    firmware_id TEXT NOT NULL REFERENCES FIRMWARE(firmware_id) ON DELETE CASCADE,
    partition_name TEXT NOT NULL,
    file_name TEXT NOT NULL,
    file_size INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT NOT NULL DEFAULT '',
    compatibility_status TEXT NOT NULL DEFAULT 'Unverified',
    UNIQUE(firmware_id, partition_name)
);

CREATE TABLE IF NOT EXISTS OPERATIONS (
    operation_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    operation_type TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    error_code TEXT NOT NULL DEFAULT '',
    report_path TEXT NOT NULL DEFAULT '',
    tested_mode TEXT NOT NULL DEFAULT '',
    tested_ops_json TEXT NOT NULL DEFAULT '[]',
    unsupported_ops_json TEXT NOT NULL DEFAULT '[]',
    firmware_version TEXT NOT NULL DEFAULT ''
);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class CompatibilityRow:
    model: str
    board: str
    chipset: str
    storage_type: str
    connection_mode: str
    tested_operations: tuple[str, ...]
    unsupported_operations: tuple[str, ...]
    firmware_version: str
    result: str
    test_date: str


class MtkDatabase:
    """SQLite database manager for SYRIATOOL_MTK_DATABASE."""

    def __init__(self, db_path: str):
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.db_path = db_path
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA_SQL)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> MtkDatabase:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def table_names(self) -> set[str]:
        rows = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        return {str(r["name"]) for r in rows}

    def upsert_chip(
        self,
        *,
        chip_id: str,
        hardware_code: str,
        soc_name: str,
        source: str,
        hardware_subcode: str = "",
        hardware_revision: str = "",
        architecture: str = "",
        storage_support: str = "",
        da_protocol_generation: str = "Unknown",
        security_requirements: str = "",
        verification_date: str | None = None,
    ) -> None:
        if not source.strip():
            raise ValueError("source is required for CHIPS")
        vdate = verification_date or utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO CHIPS (
                chip_id, hardware_code, hardware_subcode, hardware_revision,
                soc_name, architecture, storage_support, da_protocol_generation,
                security_requirements, source, verification_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(chip_id) DO UPDATE SET
                hardware_code=excluded.hardware_code,
                hardware_subcode=excluded.hardware_subcode,
                hardware_revision=excluded.hardware_revision,
                soc_name=excluded.soc_name,
                architecture=excluded.architecture,
                storage_support=excluded.storage_support,
                da_protocol_generation=excluded.da_protocol_generation,
                security_requirements=excluded.security_requirements,
                source=excluded.source,
                verification_date=excluded.verification_date
            """,
            (
                chip_id, hardware_code, hardware_subcode, hardware_revision,
                soc_name, architecture, storage_support, da_protocol_generation,
                security_requirements, source.strip(), vdate,
            ),
        )
        self._conn.commit()

    def upsert_device(
        self,
        *,
        manufacturer: str,
        model: str,
        source: str,
        board: str = "",
        product_code: str = "",
        soc: str = "",
        storage_type: str = "Unknown",
        region: str = "",
        firmware_family: str = "",
        verified_status: str = "Pending Verification",
        verification_date: str | None = None,
    ) -> None:
        if not source.strip():
            raise ValueError("source is required for DEVICES")
        vdate = verification_date or utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO DEVICES (
                manufacturer, model, board, product_code, soc, storage_type,
                region, firmware_family, verified_status, source, verification_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(manufacturer, model, board, region) DO UPDATE SET
                product_code=excluded.product_code,
                soc=excluded.soc,
                storage_type=excluded.storage_type,
                firmware_family=excluded.firmware_family,
                verified_status=excluded.verified_status,
                source=excluded.source,
                verification_date=excluded.verification_date
            """,
            (
                manufacturer, model, board, product_code, soc, storage_type,
                region, firmware_family, verified_status, source.strip(), vdate,
            ),
        )
        self._conn.commit()

    def upsert_protocol(
        self,
        *,
        protocol_name: str,
        generation: str,
        reference_source: str,
        supported_chip_families: str = "",
        requirements: str = "",
        limitations: str = "",
        verification_date: str | None = None,
    ) -> None:
        if not reference_source.strip():
            raise ValueError("reference_source is required for PROTOCOLS")
        vdate = verification_date or utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO PROTOCOLS (
                protocol_name, generation, supported_chip_families,
                requirements, limitations, reference_source, verification_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(protocol_name) DO UPDATE SET
                generation=excluded.generation,
                supported_chip_families=excluded.supported_chip_families,
                requirements=excluded.requirements,
                limitations=excluded.limitations,
                reference_source=excluded.reference_source,
                verification_date=excluded.verification_date
            """,
            (
                protocol_name, generation, supported_chip_families,
                requirements, limitations, reference_source.strip(), vdate,
            ),
        )
        self._conn.commit()

    def record_firmware(
        self,
        *,
        firmware_id: str,
        manufacturer: str,
        model: str,
        source: str,
        board: str = "",
        version: str = "",
        android_version: str = "",
        build_number: str = "",
        region: str = "",
        bootloader_revision: str = "",
        partition_scheme: str = "GPT",
        signature_status: str = "Unknown",
        verification_date: str | None = None,
        files: list[dict[str, Any]] | None = None,
    ) -> None:
        if not source.strip():
            raise ValueError("source is required for FIRMWARE")
        vdate = verification_date or utc_now_iso()
        self._conn.execute(
            """
            INSERT OR REPLACE INTO FIRMWARE (
                firmware_id, manufacturer, model, board, version, android_version,
                build_number, region, bootloader_revision, partition_scheme,
                source, signature_status, verification_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                firmware_id, manufacturer, model, board, version, android_version,
                build_number, region, bootloader_revision, partition_scheme,
                source.strip(), signature_status, vdate,
            ),
        )
        for item in files or []:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO FIRMWARE_FILES (
                    firmware_id, partition_name, file_name, file_size, sha256, compatibility_status
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    firmware_id,
                    str(item["partition_name"]),
                    str(item["file_name"]),
                    int(item.get("file_size", 0)),
                    str(item.get("sha256", "")),
                    str(item.get("compatibility_status", "Unverified")),
                ),
            )
        self._conn.commit()

    def record_operation(
        self,
        *,
        operation_id: str,
        device_id: str,
        operation_type: str,
        start_time: str,
        status: str,
        end_time: str = "",
        error_code: str = "",
        report_path: str = "",
        tested_mode: str = "",
        tested_operations: list[str] | tuple[str, ...] = (),
        unsupported_operations: list[str] | tuple[str, ...] = (),
        firmware_version: str = "",
    ) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO OPERATIONS (
                operation_id, device_id, operation_type, start_time, end_time,
                status, error_code, report_path, tested_mode,
                tested_ops_json, unsupported_ops_json, firmware_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                operation_id, device_id, operation_type, start_time, end_time,
                status, error_code, report_path, tested_mode,
                json.dumps(list(tested_operations), ensure_ascii=False),
                json.dumps(list(unsupported_operations), ensure_ascii=False),
                firmware_version,
            ),
        )
        self._conn.commit()

    def compatibility_rows(self) -> list[CompatibilityRow]:
        rows = self._conn.execute(
            """
            SELECT d.model, d.board, d.soc, d.storage_type,
                   o.tested_mode, o.tested_ops_json, o.unsupported_ops_json,
                   o.firmware_version, o.status, o.start_time
            FROM OPERATIONS o
            LEFT JOIN DEVICES d ON d.model = o.device_id OR d.board = o.device_id
            ORDER BY o.start_time DESC
            """
        ).fetchall()
        out: list[CompatibilityRow] = []
        for r in rows:
            out.append(
                CompatibilityRow(
                    model=str(r["model"] or "Pending Verification"),
                    board=str(r["board"] or ""),
                    chipset=str(r["soc"] or "Unknown"),
                    storage_type=str(r["storage_type"] or "Unknown"),
                    connection_mode=str(r["tested_mode"] or "Unknown"),
                    tested_operations=tuple(json.loads(r["tested_ops_json"] or "[]")),
                    unsupported_operations=tuple(json.loads(r["unsupported_ops_json"] or "[]")),
                    firmware_version=str(r["firmware_version"] or ""),
                    result=str(r["status"] or "NOT_VERIFIED"),
                    test_date=str(r["start_time"] or ""),
                )
            )
        return out

    def export_compatibility_table(self, out_md_path: str) -> str:
        """Write a Markdown compatibility matrix (Section 22) and return its path."""
        parent = os.path.dirname(os.path.abspath(out_md_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        rows = self.compatibility_rows()
        lines = [
            "| Model | Board | Chipset | Storage | Mode | Tested Ops | Unsupported Ops | Firmware | Result | Date |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for row in rows:
            lines.append(
                f"| {row.model} | {row.board} | {row.chipset} | {row.storage_type} | "
                f"{row.connection_mode} | {', '.join(row.tested_operations) or '-'} | "
                f"{', '.join(row.unsupported_operations) or '-'} | {row.firmware_version or '-'} | "
                f"{row.result} | {row.test_date} |"
            )
        with open(out_md_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")
        return out_md_path
