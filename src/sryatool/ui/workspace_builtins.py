"""Resolve a Workspace builtin button to one concrete, safe action.

Pure Python, no Qt. "Builtin" = any operation button that is not a maintenance
profile (reboots, flash, backup, read-info). Keeping every "what does this
button do on this phone?" rule in one tested place stops the host (app.py)
from re-deciding it inline, where a wrong branch would only surface on a
device.

The host executes the returned action:
  - reboot        -> run <engine_attr>.reboot_normal(on_line) in a worker
  - samsung_flash -> drive SamsungFlashFlow (pick files, plan, report, write)
  - open_page     -> open the proven <page> dialog (reuses tested flows)
  - info          -> read_info (wired separately)
  - unavailable   -> just show <message>; nothing is run
"""
from __future__ import annotations

from dataclasses import dataclass

from sryatool.ui import workspace_catalog as cat

# Platforms whose engine exposes a plain reboot_normal(on_line).
_REBOOT_NORMAL = {cat.MTK, cat.SAMSUNG}

# Which proven page opens the flash flow for each platform.
_FLASH_PAGE = {cat.MTK: "mtk_flash", cat.SPD: "spd_hub"}


@dataclass(frozen=True)
class BuiltinAction:
    kind: str                 # reboot | samsung_flash | open_page | info | unavailable
    engine_attr: str = ""     # for reboot: which engine on the engines namespace
    page: str = ""            # for open_page: mtk_flash | spd_hub | backup
    message: str = ""         # for unavailable/info: a technician-facing line
    reason: str = ""          # short machine reason


def resolve_builtin(key: str, platform: str | None) -> BuiltinAction:
    """Decide what a builtin button does for the connected platform."""
    if platform is None:
        return BuiltinAction("unavailable", reason="no_device",
                             message="لا يوجد جهاز متصل.")

    if key == "read_info":
        return BuiltinAction("info")

    if key == "reboot_system":
        if platform in _REBOOT_NORMAL:
            return BuiltinAction("reboot", engine_attr=platform)
        return BuiltinAction(
            "unavailable", reason="reboot_mode",
            message="إعادة التشغيل لهذا الوضع تتم من صفحة الوضع الخاصة بالجهاز.")

    # --- Flash ---
    if key in ("flash_firmware", "flash_four_files", "write_partition",
               "write_boot", "write_vbmeta", "verify_flash"):
        if platform == cat.SAMSUNG:
            return BuiltinAction("samsung_flash")
        if platform == cat.QCOM:
            return BuiltinAction("qcom_flash")
        page = _FLASH_PAGE.get(platform)
        if page:
            return BuiltinAction("open_page", page=page)
        return BuiltinAction(
            "unavailable", reason="no_flash_page",
            message="تفليش هذا المعالج غير مربوط بمساحة العمل بعد.")

    # --- Backup / restore ---
    if key in ("full_backup", "read_partition", "backup_nvram", "backup_efs",
               "restore_nvram", "restore_efs", "backup_userdata", "restore_userdata"):
        return BuiltinAction("open_page", page="backup")

    return BuiltinAction("unavailable", reason="not_wired",
                         message=f"{key}: غير مربوط بعد.")
