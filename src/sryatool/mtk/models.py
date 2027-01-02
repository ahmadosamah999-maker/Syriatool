"""Strict provenance-tracked data models for SYRIATOOL — MTK ENGINE V1.0.

Enforces the constitutional rule (Sections 1, 3, 4, 5, 17, 23):
Every chip and storage field records its exact ``FieldSource``; inferred or
database-matched fields are NEVER mislabeled as ``Direct Chip Read``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Generic, TypeVar

T = TypeVar("T")


class FieldSource(str, Enum):
    DIRECT_CHIP_READ = "Direct Chip Read"
    DA_READ = "DA Read"
    ANDROID_READ = "Android Read"
    LOCAL_DATABASE_MATCH = "Local Database Match"
    INFERRED = "Inferred"
    UNKNOWN = "Unknown"


class MtkConnectionStatus(str, Enum):
    CONNECTED = "Connected"
    DISCONNECTED = "Disconnected"
    DRIVER_MISSING = "Driver Missing"
    DRIVER_ERROR = "Driver Error"
    INTERFACE_CHANGED = "Interface Changed"
    UNAUTHORIZED = "Unauthorized"
    UNKNOWN = "Unknown"


class MtkBootMode(str, Enum):
    BROM = "BROM"
    PRELOADER = "Preloader"
    DA_SESSION = "DA Session"
    ANDROID_ADB = "Android ADB"
    UNKNOWN = "Unknown"


class DaGeneration(str, Enum):
    LEGACY_V3 = "Legacy V3"
    XFLASH_V5 = "XFlash V5"
    XML_V6 = "XML V6"
    UNKNOWN = "Unknown"


@dataclass(frozen=True)
class ProvenanceField(Generic[T]):
    """A single hardware/identity value paired with its verified origin."""

    value: T | None
    source: FieldSource = FieldSource.UNKNOWN
    note: str = ""

    def __post_init__(self) -> None:
        if self.value is None or (isinstance(self.value, str) and not self.value.strip()):
            if self.source is not FieldSource.UNKNOWN:
                object.__setattr__(self, "source", FieldSource.UNKNOWN)

    @property
    def is_direct_read(self) -> bool:
        return self.source in (
            FieldSource.DIRECT_CHIP_READ,
            FieldSource.DA_READ,
            FieldSource.ANDROID_READ,
        )

    @property
    def is_known(self) -> bool:
        return self.value is not None and self.source is not FieldSource.UNKNOWN

    def display(self, fallback: str = "Unknown") -> str:
        return str(self.value) if self.is_known else fallback

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value if self.is_known else None,
            "source": self.source.value,
            "direct_read": self.is_direct_read,
            "note": self.note,
        }


def unknown_field(note: str = "") -> ProvenanceField[Any]:
    return ProvenanceField(None, FieldSource.UNKNOWN, note=note)


def direct_field(value: T | None, note: str = "") -> ProvenanceField[T]:
    return ProvenanceField(value, FieldSource.DIRECT_CHIP_READ, note=note)


def da_field(value: T | None, note: str = "") -> ProvenanceField[T]:
    return ProvenanceField(value, FieldSource.DA_READ, note=note)


def android_field(value: T | None, note: str = "") -> ProvenanceField[T]:
    return ProvenanceField(value, FieldSource.ANDROID_READ, note=note)


def db_field(value: T | None, note: str = "") -> ProvenanceField[T]:
    return ProvenanceField(value, FieldSource.LOCAL_DATABASE_MATCH, note=note)


def inferred_field(value: T | None, note: str = "") -> ProvenanceField[T]:
    return ProvenanceField(value, FieldSource.INFERRED, note=note)


@dataclass(frozen=True)
class UsbInterfaceRecord:
    """Complete Windows USB/PnP interface record (all 22 fields from Section 3)."""

    device_instance_id: str
    parent_device_id: str = ""
    container_id: str = ""
    vid: int = 0
    pid: int = 0
    revision: str = ""
    device_class: str = ""
    sub_class: str = ""
    protocol: str = ""
    interface_number: int | None = None
    hardware_ids: tuple[str, ...] = ()
    compatible_ids: tuple[str, ...] = ()
    friendly_name: str = ""
    manufacturer: str = ""
    driver_name: str = ""
    driver_provider: str = ""
    driver_version: str = ""
    driver_status: str = "Unknown"
    device_path: str = ""
    com_port: str = ""
    connection_status: MtkConnectionStatus = MtkConnectionStatus.UNKNOWN
    detected_mode: MtkBootMode = MtkBootMode.UNKNOWN
    driver_signed: bool | None = None
    problem_code: int = 0
    detection_source: FieldSource = FieldSource.DIRECT_CHIP_READ
    confidence: float = 0.0

    @property
    def vid_pid(self) -> str:
        return f"{self.vid:04X}:{self.pid:04X}" if self.vid else "0000:0000"

    @property
    def session_key(self) -> str:
        """Stable key linking sibling interfaces of one physical phone."""
        if self.container_id:
            return f"container:{self.container_id.lower()}"
        if self.parent_device_id:
            return f"parent:{self.parent_device_id.upper()}"
        return f"instance:{self.device_instance_id.upper()}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "DeviceInstanceID": self.device_instance_id,
            "ParentDeviceID": self.parent_device_id,
            "ContainerID": self.container_id,
            "VID": f"0x{self.vid:04X}",
            "PID": f"0x{self.pid:04X}",
            "Revision": self.revision,
            "DeviceClass": self.device_class,
            "SubClass": self.sub_class,
            "Protocol": self.protocol,
            "InterfaceNumber": self.interface_number,
            "HardwareIDs": list(self.hardware_ids),
            "CompatibleIDs": list(self.compatible_ids),
            "FriendlyName": self.friendly_name,
            "Manufacturer": self.manufacturer,
            "DriverName": self.driver_name,
            "DriverProvider": self.driver_provider,
            "DriverVersion": self.driver_version,
            "DriverStatus": self.driver_status,
            "DriverSigned": self.driver_signed,
            "DevicePath": self.device_path,
            "COMPort": self.com_port,
            "ConnectionStatus": self.connection_status.value,
            "DetectedMode": self.detected_mode.value,
            "DetectionSource": self.detection_source.value,
            "Confidence": round(self.confidence, 2),
        }


@dataclass(frozen=True)
class CompositeDeviceSession:
    """One physical phone grouped from one or more USB interfaces (Section 3)."""

    session_key: str
    container_id: str
    parent_device_id: str
    primary_interface: UsbInterfaceRecord
    interfaces: tuple[UsbInterfaceRecord, ...] = ()
    detected_mode: MtkBootMode = MtkBootMode.UNKNOWN
    connection_status: MtkConnectionStatus = MtkConnectionStatus.UNKNOWN

    @property
    def com_ports(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(i.com_port for i in self.interfaces if i.com_port))

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_key": self.session_key,
            "container_id": self.container_id,
            "parent_device_id": self.parent_device_id,
            "detected_mode": self.detected_mode.value,
            "connection_status": self.connection_status.value,
            "com_ports": list(self.com_ports),
            "primary_interface": self.primary_interface.to_dict(),
            "interface_count": len(self.interfaces),
            "interfaces": [i.to_dict() for i in self.interfaces],
        }


@dataclass(frozen=True)
class ChipIdentity:
    """All 13 chip identification fields from Section 5 with explicit provenance."""

    hardware_code: ProvenanceField[str] = field(default_factory=unknown_field)
    hardware_subcode: ProvenanceField[str] = field(default_factory=unknown_field)
    chip_id: ProvenanceField[str] = field(default_factory=unknown_field)
    hardware_version: ProvenanceField[str] = field(default_factory=unknown_field)
    software_version: ProvenanceField[str] = field(default_factory=unknown_field)
    soc_family: ProvenanceField[str] = field(default_factory=unknown_field)
    soc_model: ProvenanceField[str] = field(default_factory=unknown_field)
    cpu_architecture: ProvenanceField[str] = field(default_factory=unknown_field)
    storage_type: ProvenanceField[str] = field(default_factory=unknown_field)
    boot_mode: ProvenanceField[str] = field(default_factory=unknown_field)
    da_generation: ProvenanceField[str] = field(default_factory=unknown_field)
    security_state: ProvenanceField[str] = field(default_factory=unknown_field)
    authorization_state: ProvenanceField[str] = field(default_factory=unknown_field)
    device_model: ProvenanceField[str] = field(default_factory=unknown_field)
    model_verification_status: str = "Unknown"

    def all_fields(self) -> dict[str, ProvenanceField[Any]]:
        return {
            "HardwareCode": self.hardware_code,
            "HardwareSubcode": self.hardware_subcode,
            "ChipID": self.chip_id,
            "HardwareVersion": self.hardware_version,
            "SoftwareVersion": self.software_version,
            "SoCFamily": self.soc_family,
            "SoCModel": self.soc_model,
            "CPUArchitecture": self.cpu_architecture,
            "StorageType": self.storage_type,
            "BootMode": self.boot_mode,
            "DAGeneration": self.da_generation,
            "SecurityState": self.security_state,
            "AuthorizationState": self.authorization_state,
            "DeviceModel": self.device_model,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "fields": {k: v.to_dict() for k, v in self.all_fields().items()},
            "model_verification_status": self.model_verification_status,
        }
