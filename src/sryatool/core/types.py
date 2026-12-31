"""Core data types shared across Syriatool."""

from dataclasses import dataclass, field
from enum import Enum, auto


class DeviceMode(Enum):
    """Mode a connected phone is currently in."""

    ADB = auto()
    FASTBOOT = auto()
    MTK_BROM = auto()
    MTK_PRELOADER = auto()
    SPD_DOWNLOAD = auto()
    QUALCOMM_EDL = auto()
    SAMSUNG_DOWNLOAD = auto()
    MTP = auto()  # a running phone without USB debugging; see mtp_engine
    UNKNOWN = auto()


@dataclass
class DeviceInfo:
    """Information read from a device; fields a mode cannot expose stay None."""

    mode: DeviceMode
    brand: str | None = None
    model: str | None = None
    chipset: str | None = None
    android_version: str | None = None
    build: str | None = None
    storage: str | None = None
    battery: int | None = None
    security_patch: str | None = None
    imei: str | None = None  # display only, never written
    extra: dict = field(default_factory=dict)


@dataclass
class Partition:
    """One partition entry of a device or firmware layout."""

    name: str
    start: int
    size: int
    index: int
    region: str
    is_download: bool
    file_name: str | None
