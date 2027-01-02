"""Operation catalogue for the Workspace UI.

Pure data + helpers, no Qt, so it is unit-testable on its own and shared by the
Workspace window. It encodes the approved design: operations grouped by category,
each a single button, filtered by the connected platform, with a confirmation
level and whether it needs the exact model confirmed first.

Safety (see CLAUDE.md): this catalogue lists only operations inside the approved
scope. It never exposes writing/erasing protected boot/identity/NV partitions,
and never IMEI/NVRAM-identity rewriting. FRP reset is an authorized maintenance
operation and is always marked CONFIRM (technician must confirm ownership).
"""

from __future__ import annotations

from dataclasses import dataclass, field

# --- Platforms -------------------------------------------------------------
MTK = "mtk"
SPD = "spd"
QCOM = "qcom"
ADB = "adb"
FASTBOOT = "fastboot"
SAMSUNG = "samsung"
MTP = "mtp"  # a running phone, USB debugging off (Windows WPD / PTP)

PLATFORMS = (MTK, SPD, QCOM, ADB, FASTBOOT, SAMSUNG)
# MTP is a running phone with no debugging: it reads and opens a browser, but it
# cannot reboot or flash, so it stays out of PLATFORMS (the full-control set).
ALL_PLATFORMS = (*PLATFORMS, MTP)

# --- Categories (tab order) ------------------------------------------------
INFO = "info"
FLASH = "flash"
BACKUP = "backup"
REBOOT = "reboot"
SECURITY = "security"

CATEGORIES = (INFO, FLASH, BACKUP, REBOOT, SECURITY)
CATEGORY_LABELS = {
    INFO: "Info",
    FLASH: "Flash",
    BACKUP: "Backup",
    REBOOT: "Reboot",
    SECURITY: "Security",
}

# --- Confirmation levels ---------------------------------------------------
SAFE = 0      # read-only, keeps data, runs on one click + Start
CAUTION = 1   # a write that may change data; no ownership gate, but is a write
CONFIRM = 2   # destructive or security-sensitive; needs ownership confirmation

LEVEL_TAGS = {
    SAFE: "Keeps data",
    CAUTION: "May change data",
    CONFIRM: "Needs confirmation",
}


@dataclass(frozen=True)
class Operation:
    """One button in the Workspace."""

    key: str                      # stable id, used to dispatch to an engine action
    label: str                    # English button text
    category: str
    platforms: frozenset[str]
    level: int = SAFE
    needs_model: bool = False     # locked until the exact model is confirmed
    note: str = ""                # one line shown in the action panel

    def tag(self) -> str:
        return LEVEL_TAGS[self.level]


def _op(key, label, category, platforms, level=SAFE, needs_model=False, note=""):
    return Operation(key, label, category, frozenset(platforms), level, needs_model, note)


# --- The catalogue ---------------------------------------------------------
# Platforms are the modes a phone can be read in. An operation appears only for
# the platforms that support it, so the technician never sees a button that does
# not apply to the connected phone.
_ALL_FLASHABLE = (MTK, QCOM, SPD, FASTBOOT)

OPERATIONS: tuple[Operation, ...] = (
    # Info ------------------------------------------------------------------
    _op("read_info", "Read Info", INFO, (*PLATFORMS, MTP), SAFE),
    _op("partition_map", "Partition Map", INFO, _ALL_FLASHABLE, SAFE),
    _op("memory_test", "Memory Test", INFO, (MTK, QCOM, SPD), SAFE),
    _op("bootloader_status", "Bootloader Status", INFO, (MTK, QCOM, FASTBOOT, ADB), SAFE),
    _op("read_imei", "Read IMEI", INFO, (MTK, QCOM, SPD, ADB), SAFE,
        note="Reads the IMEI. Read-only; Syriatool never modifies it."),
    _op("battery_health", "Battery Health", INFO, (ADB,), SAFE),
    _op("save_report", "Save Report", INFO, (*PLATFORMS, MTP), SAFE),
    _op("open_youtube", "Open YouTube", INFO, (MTP, ADB), SAFE,
        note="Opens YouTube on the phone (for a locked phone, to reach settings for FRP)."),
    _op("open_chrome", "Open Chrome", INFO, (MTP, ADB), SAFE,
        note="Opens Chrome on the phone (for a locked phone, to reach settings for FRP)."),
    _op("samsung_enable_adb", "Samsung Enable ADB (*#0*#)", INFO, (MTP, ADB, SAMSUNG), SAFE,
        note="Sends *#0*# Test Mode AT sequence over Samsung Modem to trigger USB Debugging (RSA)."),
    _op("mtk_meta_info", "MTK Meta Read Info", INFO, (MTK,), SAFE,
        note="Reads MediaTek/Infinix/Tecno device identity over Meta Mode AT port."),
    _op("mtk_meta_adb", "MTK Meta Enable ADB", INFO, (MTK,), SAFE,
        note="Enables USB Debugging (ADB) on MediaTek/Infinix/Tecno devices in Meta Mode."),

    # Flash -----------------------------------------------------------------
    _op("flash_firmware", "Flash Firmware", FLASH, (MTK, QCOM, SPD), CAUTION, needs_model=True,
        note="Writes a full ROM. Pick the firmware that matches the confirmed model."),
    _op("flash_four_files", "Flash 4 Files", FLASH, (SAMSUNG,), CAUTION, needs_model=True,
        note="Writes BL, AP, CP and CSC. Pick the firmware for the confirmed model."),
    _op("write_partition", "Write Partition", FLASH, _ALL_FLASHABLE, CAUTION,
        note="Writes one allowed partition. Protected boot/identity partitions are blocked."),
    _op("write_boot", "Write Boot", FLASH, (MTK, QCOM, FASTBOOT), SAFE),
    _op("write_vbmeta", "Write Vbmeta", FLASH, (MTK, QCOM, FASTBOOT), SAFE),
    _op("verify_flash", "Verify Flash", FLASH, (MTK, QCOM, SPD, SAMSUNG), SAFE),

    # Backup ----------------------------------------------------------------
    _op("full_backup", "Full Backup", BACKUP, _ALL_FLASHABLE, SAFE),
    _op("read_partition", "Read Partition", BACKUP, _ALL_FLASHABLE, SAFE),
    _op("backup_nvram", "Backup NVRAM", BACKUP, (MTK, SPD), SAFE,
        note="Read-only identity backup for this phone."),
    _op("backup_efs", "Backup EFS", BACKUP, (QCOM,), SAFE,
        note="Read-only EFS/NV backup for this phone."),
    _op("restore_nvram", "Restore NVRAM", BACKUP, (MTK, SPD), CAUTION,
        note="Restores a backup taken from this same phone."),
    _op("restore_efs", "Restore EFS", BACKUP, (QCOM,), CAUTION,
        note="Restores a backup taken from this same phone."),
    _op("backup_userdata", "Backup User Data", BACKUP, (SAMSUNG, ADB), SAFE),
    _op("restore_userdata", "Restore User Data", BACKUP, (SAMSUNG, ADB), CAUTION),

    # Reboot ----------------------------------------------------------------
    _op("reboot_system", "Reboot System", REBOOT, PLATFORMS, SAFE),
    _op("reboot_fastboot", "Fastboot", REBOOT, (MTK, QCOM, ADB, SAMSUNG, FASTBOOT), SAFE),
    _op("reboot_recovery", "Recovery", REBOOT, PLATFORMS, SAFE),
    _op("reboot_download", "Download Mode", REBOOT, (SAMSUNG, ADB), SAFE),
    _op("reboot_edl", "EDL 9008", REBOOT, (QCOM, ADB, FASTBOOT), SAFE),
    _op("reboot_meta", "Meta Mode", REBOOT, (MTK,), SAFE),
    _op("power_off", "Power Off", REBOOT, (MTK, QCOM, SPD, FASTBOOT), SAFE),

    # Security (every item CONFIRM: ownership confirmation required) ---------
    _op("remove_screen_lock", "Remove Screen Lock", SECURITY, (MTK, QCOM, SPD, SAMSUNG, ADB), CONFIRM,
        note="Removes the screen lock. Confirm the customer owns this phone."),
    _op("remove_frp", "Remove FRP", SECURITY, (MTK, QCOM, SPD, SAMSUNG, ADB), CONFIRM,
        note="Removes the Google account lock (FRP). Only for a phone the customer owns."),
    _op("factory_reset", "Factory Reset", SECURITY, PLATFORMS, CONFIRM,
        note="Deletes all customer data. This cannot be undone."),
    _op("format_userdata", "Format Userdata", SECURITY, (MTK, QCOM, SPD), CONFIRM,
        note="Deletes all customer data. This cannot be undone."),
    _op("erase_partition", "Erase Partition", SECURITY, _ALL_FLASHABLE, CONFIRM,
        note="Erases one allowed partition. Protected partitions are blocked."),
    _op("unlock_bootloader", "Unlock Bootloader", SECURITY, (MTK, QCOM, FASTBOOT), CONFIRM, needs_model=True,
        note="Opens the bootloader and wipes the phone."),
    _op("relock_bootloader", "Relock Bootloader", SECURITY, (MTK, QCOM, FASTBOOT), CONFIRM,
        note="Re-locks the bootloader."),
)

BY_KEY: dict[str, Operation] = {o.key: o for o in OPERATIONS}


# --- Helpers ---------------------------------------------------------------
def operations_for(platform: str) -> tuple[Operation, ...]:
    """All operations supported on this platform, in catalogue order."""
    return tuple(o for o in OPERATIONS if platform in o.platforms)


def categories_for(platform: str) -> tuple[str, ...]:
    """Categories that have at least one operation on this platform, tab order kept."""
    present = {o.category for o in operations_for(platform)}
    return tuple(cat for cat in CATEGORIES if cat in present)


def by_category(platform: str, category: str) -> tuple[Operation, ...]:
    """Operations of one category on one platform, in catalogue order."""
    return tuple(o for o in operations_for(platform) if o.category == category)


def requires_confirmation(op: Operation) -> bool:
    """True when the technician must confirm customer ownership before running."""
    return op.level == CONFIRM


def is_locked(op: Operation, model_known: bool) -> bool:
    """True when the button is disabled until the exact model is confirmed."""
    return op.needs_model and not model_known
