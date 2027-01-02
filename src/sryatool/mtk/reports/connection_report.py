"""Automatic MTK session ConnectionReport builder & non-destructive report archiver.

Implements Section 17 & Section 20 of SYRIATOOL — MTK ENGINE V1.0.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sryatool.mtk.errors import CapabilityState, MtkErrorDetail
from sryatool.mtk.models import (
    ChipIdentity,
    CompositeDeviceSession,
    FieldSource,
    MtkBootMode,
    MtkConnectionStatus,
)


@dataclass(frozen=True)
class ConnectionReport:
    timestamp: str
    usb_device_instance_id: str
    vid_pid: str
    interface: str
    driver_status: str
    detected_boot_mode: str
    detected_protocol: str
    chip_identification: ChipIdentity
    da_generation: str
    da_compatibility: str
    authorization_status: str
    storage_type: str
    partition_map_status: str
    available_operations: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    errors: tuple[MtkErrorDetail, ...] = ()
    capability_states: tuple[CapabilityState, ...] = ()

    def provenance_buckets(self) -> dict[str, list[str]]:
        """Group chip fields into Direct Read vs Database/Inferred vs Unknown."""
        direct: list[str] = []
        derived: list[str] = []
        unknown: list[str] = []
        for name, pf in self.chip_identification.all_fields().items():
            if pf.is_direct_read:
                direct.append(f"{name}={pf.value} ({pf.source.value})")
            elif pf.source in (FieldSource.LOCAL_DATABASE_MATCH, FieldSource.INFERRED):
                derived.append(f"{name}={pf.value} ({pf.source.value})")
            else:
                unknown.append(name)
        return {"direct_read": direct, "derived_or_db": derived, "unknown": unknown}

    def to_dict(self) -> dict[str, Any]:
        return {
            "Timestamp": self.timestamp,
            "USBDeviceInstanceID": self.usb_device_instance_id,
            "VID_PID": self.vid_pid,
            "Interface": self.interface,
            "DriverStatus": self.driver_status,
            "DetectedBootMode": self.detected_boot_mode,
            "DetectedProtocol": self.detected_protocol,
            "ChipIdentification": self.chip_identification.to_dict(),
            "DAGeneration": self.da_generation,
            "DACompatibility": self.da_compatibility,
            "AuthorizationStatus": self.authorization_status,
            "StorageType": self.storage_type,
            "PartitionMapStatus": self.partition_map_status,
            "AvailableOperations": list(self.available_operations),
            "Warnings": list(self.warnings),
            "Errors": [e.to_dict() for e in self.errors],
            "CapabilityStates": [c.value for c in self.capability_states],
            "ProvenanceSummary": self.provenance_buckets(),
        }

    def format_text(self) -> str:
        buckets = self.provenance_buckets()
        lines = [
            "=== SYRIATOOL MTK CONNECTION REPORT (V1.0) ===",
            f"Timestamp              : {self.timestamp}",
            f"USB Device Instance ID : {self.usb_device_instance_id}",
            f"VID / PID              : {self.vid_pid}",
            f"Interface              : {self.interface}",
            f"Driver Status          : {self.driver_status}",
            f"Detected Boot Mode     : {self.detected_boot_mode}",
            f"Detected Protocol      : {self.detected_protocol}",
            f"DA Generation          : {self.da_generation}",
            f"DA Compatibility       : {self.da_compatibility}",
            f"Authorization Status   : {self.authorization_status}",
            f"Storage Type           : {self.storage_type}",
            f"Partition Map Status   : {self.partition_map_status}",
            f"Model Verification     : {self.chip_identification.model_verification_status}",
            f"Capability States      : {', '.join(c.value for c in self.capability_states) or 'None'}",
            f"Available Operations   : {', '.join(self.available_operations) or 'None'}",
            "",
            "-- Provenance Breakdown --",
            f"Direct Read Fields     : {', '.join(buckets['direct_read']) or 'None'}",
            f"Database / Inferred    : {', '.join(buckets['derived_or_db']) or 'None'}",
            f"Unknown Fields         : {', '.join(buckets['unknown']) or 'None'}",
        ]
        if self.warnings:
            lines.append("")
            lines.append("-- Warnings --")
            lines.extend(f"  [WARN] {w}" for w in self.warnings)
        if self.errors:
            lines.append("")
            lines.append("-- Errors --")
            for err in self.errors:
                lines.append(f"  [{err.code.value}] ({err.failed_stage}) {err.message_en}")
                lines.append(f"    Recovery: {err.recovery_suggestion_en}")
        return "\n".join(lines) + "\n"


def _protocol_for_mode(mode: MtkBootMode, da_gen: str) -> str:
    if mode is MtkBootMode.BROM:
        return f"MTK BootROM ({da_gen})" if da_gen != "Unknown" else "MTK BootROM"
    if mode is MtkBootMode.PRELOADER:
        return f"MTK Preloader VCOM ({da_gen})" if da_gen != "Unknown" else "MTK Preloader VCOM"
    if mode is MtkBootMode.DA_SESSION:
        return f"MTK Download Agent ({da_gen})"
    if mode is MtkBootMode.ANDROID_ADB:
        return "Android Debug Bridge (ADB)"
    return "Unknown"


def build_connection_report(
    session: CompositeDeviceSession,
    chip: ChipIdentity,
    *,
    da_compatibility: str = "Not Checked",
    partition_map_status: str = "Not Read",
    available_operations: tuple[str, ...] = (),
    warnings: tuple[str, ...] = (),
    errors: tuple[MtkErrorDetail, ...] = (),
    authorized: bool = False,
    readable: bool = False,
    writable: bool = False,
    verified: bool = False,
    timestamp: str | None = None,
) -> ConnectionReport:
    """Assemble a complete Section 17 ``ConnectionReport`` from session + chip identity."""
    primary = session.primary_interface
    ts = timestamp or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    iface_parts = [f"MI_{primary.interface_number:02X}" if primary.interface_number is not None else "Single"]
    if primary.com_port:
        iface_parts.append(primary.com_port)
    if primary.friendly_name:
        iface_parts.append(primary.friendly_name)
    iface_desc = " | ".join(iface_parts)

    drv_parts = [primary.driver_status]
    if primary.driver_provider:
        drv_parts.append(primary.driver_provider)
    if primary.driver_version:
        drv_parts.append(f"v{primary.driver_version}")
    driver_desc = " — ".join(drv_parts)

    da_gen = chip.da_generation.display("Unknown")
    auth_status = chip.authorization_state.display("Unknown")
    storage = chip.storage_type.display("Unknown")
    if chip.storage_type.is_known:
        storage = f"{storage} [{chip.storage_type.source.value}]"

    caps: list[CapabilityState] = [CapabilityState.DETECTED]
    if chip.hardware_code.is_direct_read or chip.device_model.is_direct_read:
        caps.append(CapabilityState.IDENTIFIED)
    if session.connection_status in (
        MtkConnectionStatus.CONNECTED,
        MtkConnectionStatus.INTERFACE_CHANGED,
    ):
        caps.append(CapabilityState.CONNECTED)
    if authorized:
        caps.append(CapabilityState.AUTHORIZED)
    if readable:
        caps.append(CapabilityState.READABLE)
    if writable:
        caps.append(CapabilityState.WRITABLE)
    if verified:
        caps.append(CapabilityState.VERIFIED)

    return ConnectionReport(
        timestamp=ts,
        usb_device_instance_id=primary.device_instance_id,
        vid_pid=primary.vid_pid,
        interface=iface_desc,
        driver_status=driver_desc,
        detected_boot_mode=session.detected_mode.value,
        detected_protocol=_protocol_for_mode(session.detected_mode, da_gen),
        chip_identification=chip,
        da_generation=da_gen,
        da_compatibility=da_compatibility,
        authorization_status=auth_status,
        storage_type=storage,
        partition_map_status=partition_map_status,
        available_operations=tuple(available_operations),
        warnings=tuple(warnings),
        errors=tuple(errors),
        capability_states=tuple(caps),
    )


def save_connection_report(report: ConnectionReport, out_dir: str) -> tuple[str, str]:
    """Save JSON + TXT reports atomically without deleting previous historical reports."""
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    while True:
        uniq = f"{stamp}_{uuid.uuid4().hex[:8]}"
        json_path = os.path.join(out_dir, f"connection_report_{uniq}.json")
        txt_path = os.path.join(out_dir, f"connection_report_{uniq}.txt")
        if not os.path.exists(json_path) and not os.path.exists(txt_path):
            break

    tmp_json = f"{json_path}.tmp"
    tmp_txt = f"{txt_path}.tmp"
    with open(tmp_json, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(report.to_dict(), fh, ensure_ascii=False, indent=2)
    os.replace(tmp_json, json_path)

    with open(tmp_txt, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(report.format_text())
    os.replace(tmp_txt, txt_path)

    return json_path, txt_path
