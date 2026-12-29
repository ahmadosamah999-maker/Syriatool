"""The technician's settings, kept in a small JSON file."""

import json
import os
from dataclasses import asdict, dataclass

LANGUAGES = ("ar", "en")


@dataclass(frozen=True)
class Settings:
    language: str = "en"
    da_file: str = ""  # the technician's own DA and preloader; none are shipped
    preloader_file: str = ""
    adb_file: str = ""  # empty: the bundled one, else the one on PATH
    fastboot_file: str = ""
    spd_dump_file: str = ""  # the technician's own, like the FDL files it sends
    fdl1_file: str = ""
    fdl1_addr: str = ""  # "0x5500"
    fdl2_file: str = ""
    fdl2_addr: str = ""
    auto_connect: bool = False  # read a phone as soon as it is plugged in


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
    return Settings(**known)


def save_settings(path: str, settings: Settings) -> None:
    """Write beside the old file, then swap, so a failure can't damage it."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(asdict(settings), handle, ensure_ascii=False, indent=2)
    os.replace(path + ".tmp", path)
