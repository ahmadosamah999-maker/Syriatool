"""The map of the window: brands on top, and under each the engines its phones need.

A brand is only a way in. Every branch belongs to one engine and offers nothing of
another; that is what keeps an SPD phone out of MediaTek's operations.
"""

import re

from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.detect.monitor import Connected

SECTIONS = {"samsung": "Samsung", "mediatek": "MediaTek", "spd": "SPD",
            "services": "Services", "whatsapp": "WhatsApp"}
_PHONE = ("mtk", "fastboot", "adb")
BRANCHES: dict[str, tuple[str, ...]] = {
    "samsung": _PHONE, "mediatek": _PHONE, "spd": ("spd",), "services": (), "whatsapp": ()}
BRANCH_NAMES = {"mtk": "MediaTek", "fastboot": "Fastboot", "adb": "ADB shell"}
# Branches with more than one page.
TABS = {"mtk": ("service", "backup", "mtk_flash"), "fastboot": ("service", "fastboot_flash")}
_MEDIATEK_BRANDS = {"infinix", "itel", "tecno"}

_SAMSUNG_USB = 0x04E8
_BRANCH_OF = {
    DeviceMode.ADB: "adb", DeviceMode.MTP: "adb", DeviceMode.FASTBOOT: "fastboot",
    DeviceMode.MTK_BROM: "mtk", DeviceMode.MTK_PRELOADER: "mtk"}


def place_for(event: Connected, current: str) -> tuple[str, str] | None:
    """(section, branch) to open for a phone that was plugged in; None: stay."""
    if event.mode is DeviceMode.SPD_DOWNLOAD:
        return "spd", "spd"
    branch = _BRANCH_OF.get(event.mode)
    if branch is None or (branch == "adb" and current == "whatsapp"):
        return None
    if event.vid == _SAMSUNG_USB:
        return "samsung", branch
    # In the other modes the USB ids are the chip's: they don't tell the brand.
    if branch != "adb" and branch in BRANCHES[current]:
        return current, branch
    return "mediatek", branch


def section_of(info: DeviceInfo) -> str | None:
    """The section of the brand that was read, or None for a brand without one."""
    words = set(re.findall(r"[a-z]+", f"{info.brand or ''} {info.model or ''}".lower()))
    if "samsung" in words:
        return "samsung"
    return "mediatek" if words & _MEDIATEK_BRANDS else None
