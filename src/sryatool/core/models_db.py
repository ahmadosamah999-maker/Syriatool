"""Model-driven device database (config/models_db.json). Pure Python, no Qt."""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from sryatool.core.types import DeviceInfo

VALID_PLATFORMS = frozenset({"mtk", "spd", "qcom"})
VALID_OPERATIONS = frozenset({
    "read_info",
    "backup_partitions",
    "mtk_flash_scatter",
    "mtk_erase_frp",
    "mtk_clear_cache",
    "mtk_fix_logo_hang",
    "mtk_unlock_bootloader",
    "mtk_lock_bootloader",
    "spd_erase_frp",
    "spd_clear_cache",
    "spd_reset_data",
    "qcom_erase_frp",
    "qcom_clear_cache",
    "qcom_reset_data",
    "adb_frp_reset",
    "fastboot_erase_frp",
    "fastboot_erase_config",
    "fastboot_unlock_bootloader",
})
_HEX_RE = re.compile(r"^0x[0-9a-fA-F]+$")


@dataclass(frozen=True)
class ModelSecurity:
    brom_status: str  # open | bit_dependent | preloader_only | auth_v6 | signed_fdl
    auth_mode: str  # brom_exploit | preloader_emi | da_v6_auth | signed_fdl
    max_supported_bit: int | None = None
    secure_boot: bool = True
    notes_ar: str = ""
    notes_en: str = ""

    def notes(self, lang: str = "ar") -> str:
        return self.notes_ar if lang == "ar" and self.notes_ar else (self.notes_en or self.notes_ar)


@dataclass(frozen=True)
class ModelProfile:
    id: str
    brand: str
    model: str
    name: str
    aliases: tuple[str, ...]
    platform: str  # "mtk" or "spd"
    soc: str
    hw_code: str | None
    storage: str
    security: ModelSecurity
    connect_hint_ar: str
    connect_hint_en: str
    loader: dict[str, str] = field(default_factory=dict)
    operations: tuple[str, ...] = ()

    def display_title(self) -> str:
        return f"{self.name} ({self.model})"

    def connect_hint(self, lang: str = "ar") -> str:
        return self.connect_hint_ar if lang == "ar" and self.connect_hint_ar else self.connect_hint_en

    def hw_code_int(self) -> int | None:
        if not self.hw_code:
            return None
        try:
            return int(self.hw_code, 16)
        except ValueError:
            return None

    def matches_query(self, query: str) -> bool:
        tokens = [t for t in (query or "").strip().lower().split() if t]
        if not tokens:
            return True
        haystack = " ".join([
            self.brand,
            self.model,
            self.name,
            self.soc,
            self.hw_code or "",
            self.platform,
            *self.aliases,
        ]).lower()
        return all(tok in haystack for tok in tokens)


class ModelCatalog:
    """In-memory queryable catalog of supported phone models."""

    def __init__(self, models: list[ModelProfile] | tuple[ModelProfile, ...] = ()):
        self._models: tuple[ModelProfile, ...] = tuple(models)
        self._by_id: dict[str, ModelProfile] = {m.id: m for m in self._models}

    def __len__(self) -> int:
        return len(self._models)

    def all(self) -> list[ModelProfile]:
        return list(self._models)

    def get(self, model_id: str) -> ModelProfile | None:
        return self._by_id.get(model_id)

    def brands(self) -> list[str]:
        seen: list[str] = []
        for m in self._models:
            if m.brand not in seen:
                seen.append(m.brand)
        return seen

    def search(
        self,
        query: str = "",
        brand: str | None = None,
        platform: str | None = None,
    ) -> list[ModelProfile]:
        results: list[ModelProfile] = []
        wanted_brand = brand.casefold() if brand and brand.lower() != "all" else None
        wanted_plat = platform.casefold() if platform and platform.lower() != "all" else None
        for m in self._models:
            if wanted_brand and m.brand.casefold() != wanted_brand:
                continue
            if wanted_plat and m.platform.casefold() != wanted_plat:
                continue
            if m.matches_query(query):
                results.append(m)
        return results

    def match_device(self, info: DeviceInfo) -> list[ModelProfile]:
        """Auto-match a connected device's telemetry against the model catalog."""
        raw_model = (info.model or "").strip()
        raw_brand = (info.brand or "").strip().casefold()
        if raw_brand in ("redmi", "poco"):
            raw_brand = "xiaomi"
        elif raw_brand == "huawei":
            raw_brand = "honor"
        elif raw_brand in ("moto", "lenovo"):
            raw_brand = "motorola"
        elif raw_brand == "huawei":
            raw_brand = "honor"
        elif raw_brand in ("moto", "lenovo"):
            raw_brand = "motorola"

        # 1. Exact model or alias match (strongest signal: ADB/MTP)
        if raw_model:
            norm = raw_model.casefold()
            exact = [
                m for m in self._models
                if m.model.casefold() == norm
                or any(a.casefold() == norm for a in m.aliases)
            ]
            if exact:
                return exact
            partial = [
                m for m in self._models
                if (norm in m.model.casefold() or m.model.casefold() in norm
                    or any(norm in a.casefold() or a.casefold() in norm for a in m.aliases))
                and (not raw_brand or m.brand.casefold() == raw_brand)
            ]
            if partial:
                return partial

        # 2. Match by MediaTek hwcode or Qualcomm hwid
        raw_hw = info.extra.get("hwcode") or info.extra.get("hwid")
        if raw_hw:
            try:
                hw_int = int(str(raw_hw), 16)
            except ValueError:
                hw_int = None
            if hw_int is not None:
                target_plat = "qcom" if info.extra.get("hwid") else "mtk"
                by_hw = [
                    m for m in self._models
                    if m.platform == target_plat and m.hw_code_int() == hw_int
                    and (not raw_brand or m.brand.casefold() == raw_brand)
                ]
                if by_hw:
                    return by_hw

        # 3. Match by chipset / SoC name (SPD/MTK)
        raw_chip = (info.chipset or "").strip().upper()
        if raw_chip:
            by_soc = [
                m for m in self._models
                if m.soc.upper() in raw_chip
                and (not raw_brand or m.brand.casefold() == raw_brand)
            ]
            if by_soc:
                return by_soc
        return []


def default_models_db_path(bundle_dir: str | None = None) -> str:
    base = (
        bundle_dir
        or getattr(sys, "_MEIPASS", None)
        or str(Path(__file__).resolve().parents[3])
    )
    return os.path.join(base, "config", "models_db.json")


def load_models_db(path: str | None = None, bundle_dir: str | None = None) -> ModelCatalog:
    """Load and validate ``config/models_db.json``; raises ValueError on corrupt schema."""
    db_path = path or default_models_db_path(bundle_dir)
    with open(db_path, encoding="utf-8-sig") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        raise ValueError(f"{db_path}: expected object with 'models' list")

    profiles: list[ModelProfile] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(data["models"], start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"model #{idx}: must be an object")
        mid = str(entry.get("id") or "").strip()
        if not mid or mid in seen_ids:
            raise ValueError(f"model #{idx}: missing or duplicate id {mid!r}")
        seen_ids.add(mid)
        platform = str(entry.get("platform") or "").strip().lower()
        if platform not in VALID_PLATFORMS:
            raise ValueError(f"model {mid}: invalid platform {platform!r}")
        hw_code = entry.get("hw_code")
        if hw_code is not None and not _HEX_RE.fullmatch(str(hw_code)):
            raise ValueError(f"model {mid}: invalid hw_code {hw_code!r}")
        ops = tuple(str(op) for op in (entry.get("operations") or []))
        if not ops or any(op not in VALID_OPERATIONS for op in ops):
            bad = [op for op in ops if op not in VALID_OPERATIONS]
            raise ValueError(f"model {mid}: invalid operations {bad!r}")
        sec_raw = entry.get("security") or {}
        loader_raw = {
            str(k): str(v) for k, v in (entry.get("loader") or {}).items()
            if v is not None
        }
        if platform == "spd":
            for key in ("fdl1_addr", "fdl2_addr"):
                if key not in loader_raw or not _HEX_RE.fullmatch(loader_raw[key]):
                    raise ValueError(f"model {mid}: missing/invalid SPD {key}")
        sec = ModelSecurity(
            brom_status=str(sec_raw.get("brom_status") or "open"),
            auth_mode=str(sec_raw.get("auth_mode") or "brom_exploit"),
            max_supported_bit=sec_raw.get("max_supported_bit"),
            secure_boot=bool(sec_raw.get("secure_boot", True)),
            notes_ar=str(sec_raw.get("notes_ar") or ""),
            notes_en=str(sec_raw.get("notes_en") or ""),
        )
        profiles.append(
            ModelProfile(
                id=mid,
                brand=str(entry["brand"]).strip(),
                model=str(entry["model"]).strip(),
                name=str(entry["name"]).strip(),
                aliases=tuple(str(a) for a in (entry.get("aliases") or []) if a),
                platform=platform,
                soc=str(entry.get("soc") or "").strip(),
                hw_code=str(hw_code) if hw_code else None,
                storage=str(entry.get("storage") or "eMMC").strip(),
                security=sec,
                connect_hint_ar=str(entry.get("connect_hint_ar") or ""),
                connect_hint_en=str(entry.get("connect_hint_en") or ""),
                loader=loader_raw,
                operations=ops,
            )
        )
    return ModelCatalog(profiles)
