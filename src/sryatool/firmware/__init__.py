"""Unified Firmware Parsing & Pre-Flight Validation Layer.

Re-exports existing platform parsers (MTK Scatter, Unisoc PAC, Qualcomm rawprogram)
without duplicating them, alongside the Samsung Odin (.tar/.tar.md5) parser and
the cross-platform FirmwareValidator.
"""

from sryatool.core.pac_extractor import PacFileEntry, PacInfo, parse_pac_entries, parse_pac_header
from sryatool.engines.qcom_backend import RawProgramItem, parse_rawprogram_xml
from sryatool.firmware.samsung_parser import (
    SamsungFirmwareEntry,
    SamsungFirmwarePackage,
    SamsungSlot,
    parse_samsung_archive,
    parse_samsung_package,
    verify_tar_md5,
)
from sryatool.firmware.validator import (
    FirmwareValidationReport,
    validate_mtk_scatter,
    validate_qcom_rawprogram,
    validate_samsung_odin,
    validate_spd_pac,
)
from sryatool.scatter.parser import parse_platform, parse_scatter

__all__ = [
    "FirmwareValidationReport",
    "PacFileEntry",
    "PacInfo",
    "RawProgramItem",
    "SamsungFirmwareEntry",
    "SamsungFirmwarePackage",
    "SamsungSlot",
    "parse_pac_entries",
    "parse_pac_header",
    "parse_platform",
    "parse_rawprogram_xml",
    "parse_samsung_archive",
    "parse_samsung_package",
    "parse_scatter",
    "validate_mtk_scatter",
    "validate_qcom_rawprogram",
    "validate_samsung_odin",
    "validate_spd_pac",
    "verify_tar_md5",
]
