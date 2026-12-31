"""The technician's settings, kept in a small JSON file."""

import json
import os
from dataclasses import asdict, dataclass

LANGUAGES = ("ar", "en")
THEMES = ("blue", "black", "light")
MTK_TRANSPORTS = ("auto", "serial", "usb")
QCOM_MEMORIES = ("auto", "ufs", "emmc")


@dataclass(frozen=True)
class Settings:
    language: str = "ar"
    theme: str = "blue"  # UI color theme: "blue" (default), "black", or "light"
    da_file: str = ""  # the technician's own DA and preloader; none are shipped
    preloader_file: str = ""
    auto_connect: bool = False  # opt-in Chimera flow: read a phone as soon as it is plugged in
    auto_read: bool = True  # the Workspace reads a phone when it is plugged in (read-only)
    english_commands: bool = True  # operation/command buttons in English over the Arabic UI
    enable_write: bool = False  # read-only by default until explicitly enabled
    spd_fdl1_file: str = ""  # Unisoc/SPD FDL1 binary
    spd_fdl1_addr: str = "0x5000"
    spd_fdl2_file: str = ""  # Unisoc/SPD FDL2 binary
    spd_fdl2_addr: str = "0x9efffe00"
    mtk_transport: str = "auto"  # "auto" (USB + COM fallback), "serial", or "usb"
    ota_manifest_url: str = ""  # custom HTTPS OTA manifest URL (blank = default GitHub)
    qcom_firehose_file: str = ""  # manual Qualcomm Firehose .elf/.mbn override
    qcom_memory: str = "auto"  # "auto", "ufs", or "emmc"


def load_settings(path: str) -> Settings:
    """The saved settings; whatever is missing or damaged gets its default."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return Settings()
    if not isinstance(data, dict):
        return Settings()
    known = {key: data[key] for key, default in asdict(Settings()).items()
             if type(data.get(key)) is type(default)}
    if known.get("language") not in LANGUAGES:
        known.pop("language", None)
    if known.get("theme") not in THEMES:
        known.pop("theme", None)
    if known.get("mtk_transport") not in MTK_TRANSPORTS:
        known.pop("mtk_transport", None)
    if known.get("qcom_memory") not in QCOM_MEMORIES:
        known.pop("qcom_memory", None)
    return Settings(**known)


def save_settings(path: str, settings: Settings) -> None:
    """Write beside the old file, then swap, so a failure can't damage it."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(asdict(settings), handle, ensure_ascii=False, indent=2)
    os.replace(path + ".tmp", path)
