"""Per-brand loader vault (loaders/brands/<Brand>/). Pure Python, no Qt.

Organizes technician-supplied loaders cleanly per manufacturer:
  loaders/brands/<Brand>/mtk_da/         (MediaTek DA V5/V6 binaries)
  loaders/brands/<Brand>/preloader/      (MediaTek Preloader/EMI binaries)
  loaders/brands/<Brand>/spd_fdl/        (Unisoc/SPD raw FDL1/FDL2 binaries)
  loaders/brands/<Brand>/qcom_firehose/  (Qualcomm Firehose .elf/.mbn binaries)

Enforces binary magic validation on every file and rejects encrypted Pandora
PND_SPRD/ustar archives before copying or indexing.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field

from sryatool.core.loaders import import_da_folder, is_da_file
from sryatool.core.pac_extractor import chip_folder_slug, find_local_spd_fdls
from sryatool.core.qcom_loaders import import_firehose_folder, is_firehose_binary
from sryatool.engines.spd_backend import is_encrypted_fdl

BRAND_VAULT_SUBDIRS = ("mtk_da", "preloader", "spd_fdl", "qcom_firehose")
_PRELOADER_MAGIC = b"MTK_BLOADER_INFO_v"
_SUPPORTED_BRANDS = (
    "Samsung", "Xiaomi", "OPPO", "Vivo", "Honor",
    "Tecno", "Infinix", "Itel", "Realme", "Motorola",
)


@dataclass
class BrandLoaderInventory:
    brand: str
    mtk_da: list[str] = field(default_factory=list)
    preloader: list[str] = field(default_factory=list)
    spd_fdl: list[str] = field(default_factory=list)
    qcom_firehose: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.mtk_da) + len(self.preloader) + len(self.spd_fdl) + len(self.qcom_firehose)

    def summary(self, lang: str = "ar", chips: tuple[str, ...] = ("mtk", "spd", "qcom")) -> str:
        parts: list[str] = []
        if "mtk" in chips:
            parts.append(f"DA: {len(self.mtk_da)}")
            parts.append(f"Preloader: {len(self.preloader)}")
        if "spd" in chips:
            parts.append(f"SPD FDL: {len(self.spd_fdl)}")
        if "qcom" in chips:
            parts.append(f"Firehose: {len(self.qcom_firehose)}")
        joined = "  |  ".join(parts) if parts else "—"
        if lang == "ar":
            return f"لودرات {self.brand}: {joined}"
        return f"{self.brand} Loaders: {joined}"


@dataclass
class BrandLoaderImportResult:
    brand: str
    da_added: list[str] = field(default_factory=list)
    preloader_added: list[str] = field(default_factory=list)
    spd_fdl_added: list[str] = field(default_factory=list)
    firehose_added: list[str] = field(default_factory=list)
    rejected_encrypted: list[str] = field(default_factory=list)
    ignored: int = 0

    @property
    def total_added(self) -> int:
        return (
            len(self.da_added)
            + len(self.preloader_added)
            + len(self.spd_fdl_added)
            + len(self.firehose_added)
        )

    def summary(self, lang: str = "ar") -> str:
        if self.total_added == 0:
            if self.rejected_encrypted:
                return (
                    f"✖ تم رفض {len(self.rejected_encrypted)} ملفات Pandora مشفّرة (PND_SPRD)."
                    if lang == "ar"
                    else f"✖ Rejected {len(self.rejected_encrypted)} encrypted Pandora files."
                )
            return (
                f"لم يُعثر على ملفات لودر صالحة جديدة لشركة {self.brand}."
                if lang == "ar"
                else f"No new valid loader files found for {self.brand}."
            )
        items = []
        if self.da_added:
            items.append(f"DA ({len(self.da_added)})")
        if self.preloader_added:
            items.append(f"Preloader ({len(self.preloader_added)})")
        if self.spd_fdl_added:
            items.append(f"SPD FDL ({len(self.spd_fdl_added)})")
        if self.firehose_added:
            items.append(f"Firehose ({len(self.firehose_added)})")
        joined = "، ".join(items) if lang == "ar" else ", ".join(items)
        if lang == "ar":
            return f"✔ تم استيراد لودرات {self.brand}: {joined}"
        return f"✔ Imported {self.brand} loaders: {joined}"


def brand_loader_dir(loaders_dir: str, brand: str) -> str:
    safe = chip_folder_slug(brand)
    return os.path.join(loaders_dir, "brands", safe)


def ensure_brand_loader_dirs(loaders_dir: str, brands: tuple[str, ...] = _SUPPORTED_BRANDS) -> dict[str, str]:
    """Create organized per-brand loader directories under ``loaders_dir/brands/<Brand>/``."""
    created: dict[str, str] = {}
    if not loaders_dir:
        return created
    for brand in brands:
        base = brand_loader_dir(loaders_dir, brand)
        for sub in BRAND_VAULT_SUBDIRS:
            os.makedirs(os.path.join(base, sub), exist_ok=True)
        created[brand] = base
    return created


def _is_preloader_file(path: str) -> bool:
    try:
        with open(path, "rb") as handle:
            head = handle.read(65536)
        return _PRELOADER_MAGIC in head
    except OSError:
        return False


def _is_raw_spd_fdl_file(path: str) -> bool:
    name = os.path.basename(path).lower()
    if not name.endswith(".bin"):
        return False
    if "fdl1" not in name and "fdl2" not in name:
        return False
    try:
        size = os.path.getsize(path)
        if size < 512:
            return False
    except OSError:
        return False
    return not is_encrypted_fdl(path)


def scan_brand_loaders(loaders_dir: str, brand: str) -> BrandLoaderInventory:
    """Scan a brand's dedicated loader folder and return verified inventory."""
    inv = BrandLoaderInventory(brand=brand)
    if not loaders_dir:
        return inv
    base = brand_loader_dir(loaders_dir, brand)
    if not os.path.isdir(base):
        return inv

    def _list(sub: str, pred) -> list[str]:
        folder = os.path.join(base, sub)
        if not os.path.isdir(folder):
            return []
        found = []
        for root, _dirs, files in os.walk(folder):
            for name in sorted(files):
                full = os.path.join(root, name)
                if pred(full):
                    found.append(full)
        return found

    inv.mtk_da = _list("mtk_da", is_da_file)
    inv.preloader = _list("preloader", _is_preloader_file)
    inv.spd_fdl = _list("spd_fdl", _is_raw_spd_fdl_file)
    inv.qcom_firehose = _list("qcom_firehose", is_firehose_binary)
    return inv


def find_brand_spd_fdls(loaders_dir: str, brand: str = "", chip: str = "") -> tuple[str, str]:
    """Find (fdl1, fdl2) in brand vault first, then chip-specific ``loaders/spd/<chip>/``."""
    if not loaders_dir:
        return "", ""
    if brand:
        folder = os.path.join(brand_loader_dir(loaders_dir, brand), "spd_fdl")
        if os.path.isdir(folder):
            f1 = f2 = ""
            for root, _dirs, files in os.walk(folder):
                for name in sorted(files):
                    low = name.lower()
                    full = os.path.join(root, name)
                    if not low.endswith(".bin") or is_encrypted_fdl(full):
                        continue
                    if "fdl1" in low and not f1:
                        f1 = os.path.abspath(full)
                    elif "fdl2" in low and not f2:
                        f2 = os.path.abspath(full)
            if f1 and f2:
                return f1, f2
    if chip:
        return find_local_spd_fdls(loaders_dir, chip)
    return "", ""


def import_brand_loaders(source_dir: str, loaders_dir: str, brand: str) -> BrandLoaderImportResult:
    """Import DA, Preloader, SPD FDL and Firehose files into ``loaders/brands/<Brand>/``.

    Also registers imported DA binaries in ``compatibility.json`` and Firehose binaries
    in ``loaders/qualcomm/index.json`` so automatic chip matching picks them up immediately.
    """
    ensure_brand_loader_dirs(loaders_dir, (brand,))
    base = brand_loader_dir(loaders_dir, brand)
    result = BrandLoaderImportResult(brand=brand)

    for root, _dirs, files in os.walk(source_dir):
        for name in sorted(files):
            full = os.path.join(root, name)
            low = name.lower()
            if is_da_file(full):
                dest = os.path.join(base, "mtk_da", name)
                if not os.path.exists(dest):
                    shutil.copyfile(full, dest)
                    result.da_added.append(name)
            elif _is_preloader_file(full):
                dest = os.path.join(base, "preloader", name)
                if not os.path.exists(dest):
                    shutil.copyfile(full, dest)
                    result.preloader_added.append(name)
            elif low.endswith(".bin") and ("fdl1" in low or "fdl2" in low):
                if is_encrypted_fdl(full):
                    result.rejected_encrypted.append(name)
                else:
                    dest = os.path.join(base, "spd_fdl", name)
                    if not os.path.exists(dest):
                        shutil.copyfile(full, dest)
                        result.spd_fdl_added.append(name)
            elif low.endswith((".elf", ".mbn", ".bin")) and is_firehose_binary(full):
                dest = os.path.join(base, "qcom_firehose", name)
                if not os.path.exists(dest):
                    shutil.copyfile(full, dest)
                    result.firehose_added.append(name)
            else:
                result.ignored += 1

    # Sync imported DA & Firehose into the global chip indexes for zero-config auto-match
    if result.da_added:
        import_da_folder(os.path.join(base, "mtk_da"), loaders_dir)
    if result.firehose_added:
        import_firehose_folder(os.path.join(base, "qcom_firehose"), loaders_dir)
    return result
