"""SYRIATOOL — MTK ENGINE V1.0 (Package A: Errors, Provenance Models, USB Detector, Chip ID, Reports)."""

from sryatool.mtk.chip.identifier import MtkChipIdentifier, parse_chip_telemetry_log
from sryatool.mtk.errors import (
    CapabilityState,
    MtkEngineError,
    MtkErrorCode,
    MtkErrorDetail,
    VerificationOutcome,
    classify_mtk_log_error,
    make_error,
)
from sryatool.mtk.models import (
    ChipIdentity,
    CompositeDeviceSession,
    DaGeneration,
    FieldSource,
    MtkBootMode,
    MtkConnectionStatus,
    ProvenanceField,
    UsbInterfaceRecord,
)
from sryatool.mtk.reports.connection_report import (
    ConnectionReport,
    build_connection_report,
    save_connection_report,
)
from sryatool.mtk.usb.detector import MtkUsbDetector, MtkUsbEvent, build_usb_record

__all__ = [
    "CapabilityState",
    "ChipIdentity",
    "CompositeDeviceSession",
    "ConnectionReport",
    "DaGeneration",
    "FieldSource",
    "MtkBootMode",
    "MtkChipIdentifier",
    "MtkConnectionStatus",
    "MtkEngineError",
    "MtkErrorCode",
    "MtkErrorDetail",
    "MtkUsbDetector",
    "MtkUsbEvent",
    "ProvenanceField",
    "UsbInterfaceRecord",
    "VerificationOutcome",
    "build_connection_report",
    "build_usb_record",
    "classify_mtk_log_error",
    "make_error",
    "parse_chip_telemetry_log",
    "save_connection_report",
]
