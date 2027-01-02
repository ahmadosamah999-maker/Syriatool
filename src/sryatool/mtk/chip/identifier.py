"""MTK_CHIP_IDENTIFICATION_ENGINE: strict provenance-tagged chip identification.

Implements Section 5 of SYRIATOOL — MTK ENGINE V1.0.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sryatool.mtk.models import (
    ChipIdentity,
    DaGeneration,
    MtkBootMode,
    ProvenanceField,
    android_field,
    da_field,
    db_field,
    direct_field,
    inferred_field,
    unknown_field,
)


@dataclass(frozen=True)
class MtkChipSpec:
    hw_code: int
    soc_model: str
    soc_family: str
    cpu_architecture: str
    storage_support: tuple[str, ...]
    da_generation: DaGeneration
    security_note: str = ""


MTK_CHIP_TABLE: dict[int, MtkChipSpec] = {
    0x6580: MtkChipSpec(0x6580, "MT6580", "MT65xx", "ARMv7-A (32-bit)", ("eMMC",), DaGeneration.LEGACY_V3),
    0x0321: MtkChipSpec(0x0321, "MT6735", "MT67xx", "ARMv8-A (64-bit)", ("eMMC",), DaGeneration.XFLASH_V5),
    0x0335: MtkChipSpec(0x0335, "MT6737M", "MT67xx", "ARMv8-A (64-bit)", ("eMMC",), DaGeneration.XFLASH_V5),
    0x0699: MtkChipSpec(0x0699, "MT6739", "MT67xx", "ARMv8-A (64-bit)", ("eMMC",), DaGeneration.XFLASH_V5),
    0x0326: MtkChipSpec(0x0326, "MT6750 / MT6755", "Helio P10", "ARMv8-A (64-bit)", ("eMMC",), DaGeneration.XFLASH_V5),
    0x0717: MtkChipSpec(0x0717, "MT6761 (Helio A22)", "Helio A", "ARMv8-A (64-bit)", ("eMMC",), DaGeneration.XFLASH_V5),
    0x0766: MtkChipSpec(0x0766, "MT6765 (Helio P35/G35)", "Helio P/G", "ARMv8-A (64-bit)", ("eMMC",), DaGeneration.XFLASH_V5),
    0x0707: MtkChipSpec(0x0707, "MT6768 (Helio G80/G85)", "Helio G", "ARMv8-A (64-bit)", ("eMMC",), DaGeneration.XFLASH_V5),
    0x0788: MtkChipSpec(0x0788, "MT6771 (Helio P60/P70)", "Helio P", "ARMv8-A (64-bit)", ("eMMC", "UFS"), DaGeneration.XFLASH_V5),
    0x1209: MtkChipSpec(0x1209, "MT6781 (Helio G96)", "Helio G", "ARMv8-A (64-bit)", ("UFS", "eMMC"), DaGeneration.XML_V6),
    0x0813: MtkChipSpec(0x0813, "MT6785 (Helio G90T/G95)", "Helio G", "ARMv8-A (64-bit)", ("UFS", "eMMC"), DaGeneration.XFLASH_V5),
    0x1208: MtkChipSpec(0x1208, "MT6789 (Helio G99)", "Helio G", "ARMv8-A (64-bit)", ("UFS",), DaGeneration.XML_V6),
    0x0989: MtkChipSpec(0x0989, "MT6833 (Dimensity 700/6020)", "Dimensity", "ARMv8.2-A (64-bit)", ("UFS",), DaGeneration.XML_V6),
    0x0959: MtkChipSpec(0x0959, "MT6853 (Dimensity 720)", "Dimensity", "ARMv8.2-A (64-bit)", ("UFS",), DaGeneration.XML_V6),
    0x0886: MtkChipSpec(0x0886, "MT6873 (Dimensity 800)", "Dimensity", "ARMv8.2-A (64-bit)", ("UFS",), DaGeneration.XML_V6),
    0x0996: MtkChipSpec(0x0996, "MT6877 (Dimensity 900/1080)", "Dimensity", "ARMv8.2-A (64-bit)", ("UFS",), DaGeneration.XML_V6),
    0x0816: MtkChipSpec(0x0816, "MT6885 (Dimensity 1000)", "Dimensity", "ARMv8.2-A (64-bit)", ("UFS",), DaGeneration.XML_V6),
    0x0950: MtkChipSpec(0x0950, "MT6893 (Dimensity 1200)", "Dimensity", "ARMv8.2-A (64-bit)", ("UFS",), DaGeneration.XML_V6),
    0x1129: MtkChipSpec(0x1129, "MT6895 (Dimensity 8100)", "Dimensity", "ARMv8.2-A (64-bit)", ("UFS",), DaGeneration.XML_V6),
    0x1296: MtkChipSpec(0x1296, "MT6983 (Dimensity 9000)", "Dimensity", "ARMv9-A (64-bit)", ("UFS",), DaGeneration.XML_V6),
}

_HWCODE_RE = re.compile(r"HW\s*code\s*[:=]\s*(0x[0-9a-fA-F]+)", re.IGNORECASE)
_HWSUB_RE = re.compile(r"HW\s*subcode\s*[:=]\s*(0x[0-9a-fA-F]+)", re.IGNORECASE)
_HWVER_RE = re.compile(r"HW\s*ver(?:sion)?\s*[:=]\s*(0x[0-9a-fA-F]+)", re.IGNORECASE)
_SWVER_RE = re.compile(r"SW\s*ver(?:sion)?\s*[:=]\s*(0x[0-9a-fA-F]+)", re.IGNORECASE)
_CHIPID_RE = re.compile(r"(?:Chip\s*ID|MEID|SOCID)\s*[:=]\s*([0-9a-fA-Fx]+)", re.IGNORECASE)
_FLAG_RE = re.compile(r"\b(SBC|SLA|DAA|SWJTAG)\s*[:=]\s*(True|False|1|0)\b", re.IGNORECASE)


def parse_hw_code(raw: int | str | None) -> int | None:
    if isinstance(raw, int):
        return raw if raw > 0 else None
    if isinstance(raw, str) and raw.strip():
        try:
            val = int(raw.strip(), 16 if raw.strip().lower().startswith("0x") else 0)
            return val if val > 0 else None
        except ValueError:
            return None
    return None


def parse_chip_telemetry_log(log_text: str | None) -> dict[str, object]:
    """Extract direct chip register fields from BROM/Preloader/DA log text."""
    text = log_text or ""
    out: dict[str, object] = {}
    for key, pat in (
        ("hw_code", _HWCODE_RE),
        ("hw_subcode", _HWSUB_RE),
        ("hw_ver", _HWVER_RE),
        ("sw_ver", _SWVER_RE),
        ("chip_id", _CHIPID_RE),
    ):
        m = pat.search(text)
        if m:
            out[key] = m.group(1)

    flags: dict[str, bool] = {}
    for flag_name, flag_val in _FLAG_RE.findall(text):
        flags[flag_name.upper()] = flag_val.lower() in ("true", "1")
    if flags:
        out["security_flags"] = flags

    low = text.lower()
    if "ufs" in low and ("lu0" in low or "ufs:" in low or "memory: ufs" in low):
        out["storage_type"] = "UFS"
    elif "emmc" in low and ("boot1" in low or "emmc:" in low or "memory: emmc" in low):
        out["storage_type"] = "eMMC"

    if "xml" in low and ("da v6" in low or "damode=6" in low or "v6" in low):
        out["da_generation"] = DaGeneration.XML_V6.value
    elif "xflash" in low or "da v5" in low:
        out["da_generation"] = DaGeneration.XFLASH_V5.value

    return out


class MtkChipIdentifier:
    """Builds a provenance-strict ``ChipIdentity`` from direct reads and local DB lookup."""

    def __init__(self, chip_table: dict[int, MtkChipSpec] | None = None):
        self._table = MTK_CHIP_TABLE if chip_table is None else chip_table

    def lookup(self, hw_code: int | None) -> MtkChipSpec | None:
        return self._table.get(hw_code) if hw_code is not None else None

    def identify(
        self,
        *,
        boot_mode: MtkBootMode = MtkBootMode.UNKNOWN,
        hw_code: int | str | None = None,
        hw_subcode: str | None = None,
        chip_id: str | None = None,
        hw_version: str | None = None,
        sw_version: str | None = None,
        storage_type_direct: str | None = None,
        da_generation_direct: str | None = None,
        security_flags: dict[str, bool] | None = None,
        android_model: str | None = None,
        android_soc: str | None = None,
        log_text: str | None = None,
    ) -> ChipIdentity:
        parsed = parse_chip_telemetry_log(log_text) if log_text else {}

        code_int = parse_hw_code(hw_code if hw_code is not None else parsed.get("hw_code"))  # type: ignore[arg-type]
        code_hex = f"0x{code_int:04X}" if code_int is not None else None
        sub_val = hw_subcode or (str(parsed["hw_subcode"]) if "hw_subcode" in parsed else None)
        cid_val = chip_id or (str(parsed["chip_id"]) if "chip_id" in parsed else None)
        hver_val = hw_version or (str(parsed["hw_ver"]) if "hw_ver" in parsed else None)
        sver_val = sw_version or (str(parsed["sw_ver"]) if "sw_ver" in parsed else None)
        flags = dict(parsed.get("security_flags") or {})  # type: ignore[arg-type]
        if security_flags:
            flags.update(security_flags)

        spec = self.lookup(code_int)

        f_hw_code = direct_field(code_hex) if code_hex else unknown_field()
        f_hw_sub = direct_field(sub_val) if sub_val else unknown_field()
        f_chip_id = direct_field(cid_val) if cid_val else unknown_field()
        f_hw_ver = direct_field(hver_val) if hver_val else unknown_field()
        f_sw_ver = direct_field(sver_val) if sver_val else unknown_field()

        if spec is not None:
            f_family = db_field(spec.soc_family, note=f"Matched from HW Code {code_hex}")
            f_soc = db_field(spec.soc_model, note=f"Matched from HW Code {code_hex}")
            f_arch = db_field(spec.cpu_architecture, note=f"Matched from HW Code {code_hex}")
        elif android_soc:
            f_family = unknown_field()
            f_soc = android_field(android_soc)
            f_arch = unknown_field()
        else:
            f_family = unknown_field()
            f_soc = unknown_field()
            f_arch = unknown_field()

        direct_stor = storage_type_direct or (
            str(parsed["storage_type"]) if "storage_type" in parsed else None
        )
        if direct_stor:
            f_storage = da_field(direct_stor)
        elif spec is not None and len(spec.storage_support) == 1:
            f_storage = inferred_field(
                spec.storage_support[0],
                note="Chipset supports one storage family; verify via DA read",
            )
        else:
            f_storage = unknown_field()

        f_boot = (
            direct_field(boot_mode.value)
            if boot_mode is not MtkBootMode.UNKNOWN
            else unknown_field()
        )

        direct_da = da_generation_direct or (
            str(parsed["da_generation"]) if "da_generation" in parsed else None
        )
        if direct_da:
            f_da_gen = da_field(direct_da)
        elif spec is not None:
            f_da_gen = db_field(spec.da_generation.value, note="Default protocol for chip family")
        else:
            f_da_gen = unknown_field()

        if flags:
            sec_parts = [f"{k}={'ON' if v else 'OFF'}" for k, v in sorted(flags.items())]
            f_sec = direct_field(", ".join(sec_parts))
            if flags.get("SLA") or flags.get("DAA"):
                f_auth: ProvenanceField[str] = direct_field("Authorization Required (SLA/DAA)")
            elif flags.get("SBC"):
                f_auth = direct_field("Secure Boot Enabled (Signed DA Required)")
            else:
                f_auth = direct_field("Open / No SLA Challenge Reported")
        else:
            f_sec = unknown_field()
            f_auth = unknown_field()

        if android_model and android_model.strip():
            f_model = android_field(android_model.strip())
            model_status = "Verified"
        elif code_int is not None:
            f_model = unknown_field(note="BROM/Preloader exposes chipset only, not phone model")
            model_status = "Pending Verification"
        else:
            f_model = unknown_field()
            model_status = "Unknown"

        return ChipIdentity(
            hardware_code=f_hw_code,
            hardware_subcode=f_hw_sub,
            chip_id=f_chip_id,
            hardware_version=f_hw_ver,
            software_version=f_sw_ver,
            soc_family=f_family,
            soc_model=f_soc,
            cpu_architecture=f_arch,
            storage_type=f_storage,
            boot_mode=f_boot,
            da_generation=f_da_gen,
            security_state=f_sec,
            authorization_state=f_auth,
            device_model=f_model,
            model_verification_status=model_status,
        )
