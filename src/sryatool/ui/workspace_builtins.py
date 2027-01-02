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

# Reboot keys that are adb/fastboot command reboots, with their command.
_ADB_REBOOT_CMD = {
    "reboot_system": ("reboot",),
    "reboot_recovery": ("reboot", "recovery"),
    "reboot_edl": ("reboot", "edl"),
    "reboot_download": ("reboot", "download"),
    "reboot_fastboot": ("reboot", "bootloader"),
}
# These commands only reach a phone that talks adb/fastboot.
_ADB_REBOOT_PLATFORMS = {cat.ADB, cat.FASTBOOT}

# Which proven page opens the flash flow for each platform.
_FLASH_PAGE = {cat.MTK: "mtk_flash", cat.SPD: "spd_hub"}


@dataclass(frozen=True)
class BuiltinAction:
    kind: str                 # reboot | adb_reboot | samsung_flash | qcom_flash | open_page | info | browser | unavailable
    engine_attr: str = ""     # for reboot: which engine on the engines namespace
    page: str = ""            # for open_page: mtk_flash | spd_hub | backup
    message: str = ""         # for unavailable/info: a technician-facing line
    reason: str = ""          # short machine reason
    args: tuple = ()          # for adb_reboot: the adb/fastboot command tuple


def resolve_builtin(key: str, platform: str | None) -> BuiltinAction:
    """Decide what a builtin button does for the connected platform."""
    if platform is None:
        return BuiltinAction("unavailable", reason="no_device",
                             message="لا يوجد جهاز متصل.")

    if key in ("read_info", "bootloader_status", "read_imei", "battery_health"):
        return BuiltinAction("info")

    if key == "partition_map":
        if platform in (cat.MTK, cat.QCOM, cat.SPD):
            return BuiltinAction("partition_map", engine_attr=platform)
        return BuiltinAction(
            "unavailable", reason="no_partition_map",
            message="قراءة خريطة الأقسام متوفرة لوضع MTK وQualcomm EDL وSPD.")

    if key == "save_report":
        return BuiltinAction("save_report")

    if key in ("open_youtube", "open_chrome"):
        return BuiltinAction("browser", reason=key)

    if key in ("samsung_enable_adb", "mtk_meta_info", "mtk_meta_adb"):
        return BuiltinAction("service_tool", reason=key)

    if key == "reboot_meta" and platform == cat.MTK:
        return BuiltinAction("service_tool", reason="mtk_meta_reboot")

    if key == "power_off" or key in _ADB_REBOOT_CMD:
        # reboot_system on a BROM/Download phone uses the engine's own reboot.
        if key == "reboot_system" and platform in _REBOOT_NORMAL:
            return BuiltinAction("reboot", engine_attr=platform)
        cmd = _ADB_REBOOT_CMD.get(key)
        if cmd and platform in _ADB_REBOOT_PLATFORMS:
            return BuiltinAction("adb_reboot", args=cmd)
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
