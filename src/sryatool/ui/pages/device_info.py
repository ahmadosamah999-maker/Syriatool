"""Tools tab: world-class brand-specialized, sub-tabbed servicing workspace.

Zero clutter: displays ONLY ONE focused branch card at a time inside a QStackedWidget,
driven by the selected Brand + Chip:
- Samsung: [Samsung ADB & *#0*#] | [Download Mode] | [MTK BROM] | [MTK Preloader/V6] | [Qualcomm EDL] | [SPD]
- Infinix / Tecno / Itel (Transsion): [MTK BROM] | [MTK Preloader/DA V6] | [Meta Mode] | [SPD] | [ADB (Compact)]
- Xiaomi / Honor / OPPO / Vivo / Realme / Motorola: strictly bound to their real chipsets & modes.
Each brand also shows its own dedicated Brand Loader Vault status & one-click importer.
"""

import os
from datetime import datetime

from PySide6.QtCore import QObject, QSize, Qt, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QAbstractButton,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.brand_loaders import import_brand_loaders, scan_brand_loaders
from sryatool.firmware.validator import validate_samsung_odin
from sryatool.core.types import DeviceMode
from sryatool.engines.adb_engine import (
    FRP_RESET_COMMANDS,
    READ_BATTERY,
    REBOOT_DOWNLOAD,
    REBOOT_EDL,
    REBOOT_RECOVERY,
    REBOOT_SYSTEM,
    AdbTask,
    TaskResult,
)
from sryatool.engines.service_tools import (
    CHROME_URL,
    YOUTUBE_URL,
    mtk_meta_enable_adb,
    mtk_meta_factory_reset,
    mtk_meta_read_info,
    mtk_meta_reboot_normal,
    open_youtube_or_chrome,
    samsung_testmode_enable_adb,
)
from sryatool.ui.icons import brand_badge, icon
from sryatool.ui.present import (
    DevicePresence,
    brand_profile,
    device_report,
    info_lines,
    mode_text,
    report_file_name,
    task_result_text,
)
from sryatool.ui.save import save_text_as
from sryatool.ui.strings import cmd, is_rtl, tr
from sryatool.ui.workers import InfoWorker, TaskWorker, start_in_thread


class _ServiceToolWorker(QObject):
    line = Signal(str)
    finished = Signal(object)

    def __init__(self, fn):
        super().__init__()
        self._fn = fn

    @Slot()
    def run(self) -> None:
        self.finished.emit(self._fn(self.line.emit))


class DeviceInfoPage(QWidget):
    """Brand-specialized, mode-isolated servicing workspace with clean sub-tabs."""

    busy_changed = Signal(bool)
    notice = Signal(str)
    advanced = Signal(int)
    ask = Signal(str, object)
    info_read = Signal(object)
    run_profile = Signal(str)
    open_spd_hub = Signal()
    quick_model_picked = Signal(object)
    open_page = Signal(str)
    open_backup_platform = Signal(str)
    open_qcom_xml_flash = Signal()

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self.presence = DevicePresence()
        self._worker = None
        self._thread = None
        self._device_busy = False
        self.waiting = False
        self._waiting_engine = None
        self._changes = 0
        self._changes_at_start = 0
        self._brand = "Samsung"
        self._platform = "mtk"
        self._active_branch = "samsung"
        self.loaders_dir = ""

        # --- Brand Workspace Header + Dedicated Per-Brand Loader Vault ---
        self.brand_header_card = QFrame()
        self.brand_header_card.setObjectName("BrandCard")
        hdr = QHBoxLayout(self.brand_header_card)
        hdr.setContentsMargins(8, 6, 8, 6)
        hdr.setSpacing(8)
        self.brand_badge_label = QLabel()
        self.brand_badge_label.setFixedSize(34, 34)
        self.brand_badge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hdr_text = QVBoxLayout()
        hdr_text.setContentsMargins(0, 0, 0, 0)
        hdr_text.setSpacing(2)
        self.brand_title = QLabel(tr("tools"))
        self.brand_title.setObjectName("PageTitle")
        self.brand_banner = QLabel(tr("tools_hint"))
        self.brand_banner.setObjectName("MutedHint")
        self.brand_banner.setWordWrap(True)
        self.brand_banner.hide()  # DFT Pro clean look: no unnecessary verbose subtitle
        self.brand_loader_status = QLabel()
        self.brand_loader_status.setObjectName("MutedHint")
        self.brand_loader_status.setWordWrap(True)
        hdr_text.addWidget(self.brand_title)
        hdr_text.addWidget(self.brand_banner)
        hdr_text.addWidget(self.brand_loader_status)
        self.quick_model_combo = QComboBox()
        self.quick_model_combo.setMinimumWidth(210)
        self.quick_model_combo.addItem(tr("quick_model_auto"), None)
        self.quick_model_combo.currentIndexChanged.connect(self._on_quick_model_changed)
        self.brand_loader_button = QPushButton(icon("folder", "#7dd3fc"), tr("import_brand_loaders"))
        self.brand_loader_button.setIconSize(QSize(16, 16))
        self.brand_loader_button.clicked.connect(self._import_brand_loaders)
        hdr.addWidget(self.brand_badge_label)
        hdr.addLayout(hdr_text, 1)
        hdr.addWidget(self.quick_model_combo)
        hdr.addWidget(self.brand_loader_button)

        # --- Clean Horizontal Sub-Branch Tabs ("كل عملية ملزمة بعملياتها") ---
        self.mode_buttons: dict[str, QPushButton] = {}
        mode_group = QButtonGroup(self)
        mode_group.setExclusive(True)
        self.mode_bar_frame = QFrame()
        self.mode_bar_frame.setObjectName("SubTabBar")
        mode_bar = QHBoxLayout(self.mode_bar_frame)
        mode_bar.setContentsMargins(4, 4, 4, 4)
        mode_bar.setSpacing(4)
        for key, label_key, ic_name in (
            ("samsung", "mode_pill_samsung", "phone"),
            ("samsung_dl", "mode_pill_samsung_dl", "download"),
            ("xiaomi_fb", "mode_pill_xiaomi_fb", "flash"),
            ("huawei_fb", "mode_pill_huawei_fb", "shield"),
            ("brom", "mode_pill_brom", "chip"),
            ("preloader", "mode_pill_preloader", "flash"),
            ("meta", "mode_pill_meta", "usb"),
            ("spd", "mode_pill_spd", "usb"),
            ("qcom", "mode_pill_qcom", "chip"),
            ("adb", "mode_pill_adb", "info"),
        ):
            btn = QPushButton(icon(ic_name, "#7dd3fc"), tr(label_key))
            btn.setIconSize(QSize(15, 15))
            btn.setObjectName("SubTab")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _c=False, k=key: self.select_mode(k))
            mode_group.addButton(btn)
            mode_bar.addWidget(btn)
            self.mode_buttons[key] = btn
        mode_bar.addStretch()

        # --- Exact DFT Pro Radio Operation Registry: select radio name -> click ▶ Start ---
        self._op_actions: dict[QAbstractButton, object] = {}
        self._branch_buttons: dict[str, tuple[QAbstractButton, ...]] = {}
        self._branch_groups: dict[str, QButtonGroup] = {}
        self._selected_op: QAbstractButton | None = None

        def _op(key: str, picture: str, action, danger: bool = False) -> QAbstractButton:
            btn = _tool(key, picture, lambda: None, danger=danger, selectable=True)
            self._op_actions[btn] = action
            btn.clicked.connect(lambda _c=False, b=btn: self._select_op(b))
            return btn

        # --- Branch 1: Samsung Dedicated ADB & *#0*# Test Mode ---
        self.samsung_adb_button = _op("samsung_testmode_adb", "phone", lambda: self._run_service_tool(
            tr("samsung_testmode_adb"), lambda cb: samsung_testmode_enable_adb(cb)))
        self.samsung_read_adb_button = _op("read_info", "info", self.read)
        self.samsung_frp_adb_button = _op("reset_frp_adb", "shield", self.reset_frp_adb, danger=True)
        self.open_youtube_button = _op("open_youtube", "link", lambda: self._run_service_tool(
            tr("open_youtube"), lambda cb: open_youtube_or_chrome(YOUTUBE_URL, self.engines.adb, cb)))
        self.open_chrome_button = _op("open_chrome", "link", lambda: self._run_service_tool(
            tr("open_chrome"), lambda cb: open_youtube_or_chrome(CHROME_URL, self.engines.adb, cb)))
        self.samsung_battery_button = _op("battery_info", "battery", self.read_battery)
        self.samsung_recovery_button = _op("reboot_recovery", "restart", self.reboot_recovery)
        self.samsung_reboot_button = _op("reboot_system", "power", self.reboot_system)
        self._branch_buttons["samsung"] = (
            self.samsung_adb_button, self.samsung_read_adb_button,
            self.samsung_frp_adb_button, self.open_youtube_button,
            self.open_chrome_button, self.samsung_battery_button,
            self.samsung_recovery_button, self.samsung_reboot_button,
        )
        self.samsung_box = _section_box(tr("section_samsung_mode"), self._branch_buttons["samsung"])

        # --- Branch 2: Samsung Download Mode (Real Odin LOKE Probe + Official .tar.md5 Validator) ---
        self.samsung_dl_probe_button = _op(
            "samsung_dl_probe", "usb", self._probe_samsung_download)
        self.reboot_download_button = _op(
            "reboot_download", "download", lambda: self._run(tr("reboot_download"), REBOOT_DOWNLOAD))
        self.samsung_inspect_fw_button = _op(
            "samsung_inspect_fw", "check", self._inspect_samsung_firmware)
        self.samsung_dl_exit_button = _op("samsung_dl_exit", "power", self._exit_samsung_download)
        self._branch_buttons["samsung_dl"] = (
            self.samsung_dl_probe_button, self.reboot_download_button,
            self.samsung_inspect_fw_button, self.samsung_dl_exit_button,
        )
        self.samsung_dl_box = _section_box(tr("section_samsung_dl"), self._branch_buttons["samsung_dl"])

        # --- Branch 2B: Xiaomi Fastboot (Isolated to Xiaomi / Redmi / Poco ONLY) ---
        self.xiaomi_fb_info_button = _op(
            "xiaomi_fb_info", "info", lambda: self._run_fastboot(tr("xiaomi_fb_info"), (("getvar", "all"),)))
        self.xiaomi_fb_anti_button = _op(
            "xiaomi_fb_anti", "shield", lambda: self._run_fastboot(tr("xiaomi_fb_anti"), (("getvar", "anti"),)))
        self.xiaomi_fb_frp_button = _op(
            "xiaomi_fb_frp", "shield", self._confirm_xiaomi_fb_frp, danger=True)
        self.xiaomi_fb_rec_button = _op(
            "xiaomi_fb_rec", "restart", lambda: self._run_fastboot(tr("xiaomi_fb_rec"), (("oem", "reboot-recovery"),)))
        self.xiaomi_fb_edl_button = _op(
            "reboot_edl", "usb", lambda: self._run(tr("reboot_edl"), REBOOT_EDL))
        self.xiaomi_fb_reboot_button = _op(
            "xiaomi_fb_reboot", "power", lambda: self._run_fastboot(tr("xiaomi_fb_reboot"), (("reboot",),)))
        self._branch_buttons["xiaomi_fb"] = (
            self.xiaomi_fb_info_button, self.xiaomi_fb_anti_button,
            self.xiaomi_fb_frp_button, self.xiaomi_fb_rec_button,
            self.xiaomi_fb_edl_button, self.xiaomi_fb_reboot_button,
        )
        self.xiaomi_fb_box = _section_box(tr("section_xiaomi_fb"), self._branch_buttons["xiaomi_fb"])

        # --- Branch 2C: Honor / Huawei Fastboot (Isolated to Honor / Huawei ONLY) ---
        self.huawei_fb_info_button = _op(
            "huawei_fb_info", "info", lambda: self._run_fastboot(
                tr("huawei_fb_info"),
                (("oem", "get-product-model"), ("oem", "get-build-number"),
                 ("oem", "get-bootinfo"), ("getvar", "serialno")),
            ))
        self.huawei_fb_key_button = _op(
            "huawei_fb_key", "unlock", self._run_huawei_frp_key, danger=True)
        self.huawei_fb_getvar_button = _op(
            "xiaomi_fb_info", "chip", lambda: self._run_fastboot(tr("xiaomi_fb_info"), (("getvar", "all"),)))
        self.huawei_fb_reboot_button = _op(
            "xiaomi_fb_reboot", "power", lambda: self._run_fastboot(tr("xiaomi_fb_reboot"), (("reboot",),)))
        self._branch_buttons["huawei_fb"] = (
            self.huawei_fb_info_button, self.huawei_fb_key_button,
            self.huawei_fb_getvar_button, self.huawei_fb_reboot_button,
        )
        self.huawei_fb_box = _section_box(tr("section_huawei_fb"), self._branch_buttons["huawei_fb"])

        # --- Branch 3: MediaTek — BROM Mode ---
        self.wait_button = _op("wait_mtk", "chip", self._toggle_wait)
        self.mtk_frp_button = _op(
            "reset_frp_mtk", "shield", lambda: self._run_mtk_profile("usb", "mtk_erase_frp"), danger=True)
        self.mtk_format_button = _op(
            "format_data_mtk", "trash", lambda: self._run_mtk_profile("usb", "mtk_fix_logo_hang"), danger=True)
        self.mtk_brom_cache_button = _op(
            "mtk_brom_cache", "trash", lambda: self._run_mtk_profile("usb", "mtk_clear_cache"))
        self.mtk_brom_unlock_button = _op(
            "mtk_brom_unlock", "unlock", lambda: self._run_mtk_profile("usb", "mtk_unlock_bootloader"), danger=True)
        self.mtk_brom_lock_button = _op(
            "mtk_brom_lock", "shield", lambda: self._run_mtk_profile("usb", "mtk_lock_bootloader"), danger=True)
        self.mtk_brom_backup_button = _op(
            "op_backup_nv_mtk", "backup", lambda: self.open_backup_platform.emit("mtk"))
        self.mtk_brom_flash_button = _op(
            "op_flash_scatter_mtk", "flash", lambda: self.open_page.emit("mtk_flash"), danger=True)
        self._branch_buttons["brom"] = (
            self.wait_button, self.mtk_frp_button, self.mtk_format_button,
            self.mtk_brom_cache_button, self.mtk_brom_unlock_button, self.mtk_brom_lock_button,
            self.mtk_brom_backup_button, self.mtk_brom_flash_button,
        )
        self.mtk_brom_box = _section_box(tr("section_mtk_brom"), self._branch_buttons["brom"])

        # --- Branch 4: MediaTek — Preloader / DA V6 ---
        self.mtk_pl_info_button = _op("mtk_pl_info", "flash", self._toggle_wait_preloader)
        self.mtk_pl_frp_button = _op(
            "mtk_pl_frp", "shield", lambda: self._run_mtk_profile("serial", "mtk_erase_frp"), danger=True)
        self.mtk_pl_format_button = _op(
            "mtk_pl_format", "trash", lambda: self._run_mtk_profile("serial", "mtk_fix_logo_hang"), danger=True)
        self.mtk_pl_unlock_button = _op(
            "mtk_pl_unlock", "unlock", lambda: self._run_mtk_profile("serial", "mtk_unlock_bootloader"), danger=True)
        self.mtk_pl_reboot_button = _op("mtk_pl_reboot", "restart", self._mtk_reboot_normal)
        self.mtk_pl_cache_button = _op(
            "mtk_brom_cache", "trash", lambda: self._run_mtk_profile("serial", "mtk_clear_cache"))
        self.mtk_pl_lock_button = _op(
            "mtk_brom_lock", "shield", lambda: self._run_mtk_profile("serial", "mtk_lock_bootloader"), danger=True)
        self.mtk_pl_backup_button = _op(
            "op_backup_nv_mtk", "backup", lambda: self.open_backup_platform.emit("mtk"))
        self._branch_buttons["preloader"] = (
            self.mtk_pl_info_button, self.mtk_pl_frp_button,
            self.mtk_pl_format_button, self.mtk_pl_cache_button,
            self.mtk_pl_unlock_button, self.mtk_pl_lock_button,
            self.mtk_pl_reboot_button, self.mtk_pl_backup_button,
        )
        self.mtk_preloader_box = _section_box(tr("section_mtk_preloader"), self._branch_buttons["preloader"])

        # --- Branch 5: MediaTek — Meta Mode ---
        self.mtk_meta_info_button = _op("mtk_meta_info", "info", lambda: self._run_service_tool(
            tr("mtk_meta_info"), lambda cb: mtk_meta_read_info(cb)))
        self.mtk_meta_adb_button = _op("mtk_meta_adb", "chip", lambda: self._run_service_tool(
            tr("mtk_meta_adb"), lambda cb: mtk_meta_enable_adb(cb)))
        self.mtk_meta_reset_button = _op(
            "mtk_meta_reset", "trash", self._confirm_meta_factory_reset, danger=True)
        self.mtk_meta_reboot_button = _op("mtk_meta_reboot", "power", lambda: self._run_service_tool(
            tr("mtk_meta_reboot"), lambda cb: mtk_meta_reboot_normal(cb)))
        self._branch_buttons["meta"] = (
            self.mtk_meta_info_button, self.mtk_meta_adb_button,
            self.mtk_meta_reset_button, self.mtk_meta_reboot_button,
        )
        self.mtk_meta_box = _section_box(tr("section_mtk_meta"), self._branch_buttons["meta"])

        # --- Branch 6: SPD / Unisoc ---
        self.spd_info_button = _op("wait_spd", "chip", self._toggle_wait_spd)
        self.spd_frp_button = _op(
            "reset_frp_spd", "shield", lambda: self.run_profile.emit("spd_erase_frp"), danger=True)
        self.spd_format_button = _op(
            "format_data_spd", "trash", lambda: self.run_profile.emit("spd_reset_data"), danger=True)
        self.open_spd_hub_button = _op("open_spd_hub", "usb", self.open_spd_hub.emit)
        self.spd_cache_button = _op(
            "spd_hub_wipe_cache", "trash", lambda: self.run_profile.emit("spd_clear_cache"))
        self.spd_backup_button = _op(
            "op_backup_nv_spd", "backup", lambda: self.open_backup_platform.emit("spd"))
        self._branch_buttons["spd"] = (
            self.spd_info_button, self.spd_frp_button, self.spd_format_button,
            self.spd_cache_button, self.spd_backup_button, self.open_spd_hub_button,
        )
        self.spd_box = _section_box(tr("platform_spd"), self._branch_buttons["spd"])

        # --- Branch 7: Qualcomm EDL 9008 ---
        self.qcom_info_button = _op("wait_qcom", "chip", self._toggle_wait_qcom)
        self.qcom_frp_button = _op(
            "reset_frp_qcom", "shield", lambda: self.run_profile.emit("qcom_erase_frp"), danger=True)
        self.qcom_format_button = _op(
            "format_data_qcom", "trash", lambda: self.run_profile.emit("qcom_reset_data"), danger=True)
        self.reboot_edl_button = _op(
            "reboot_edl", "usb", lambda: self._run(tr("reboot_edl"), REBOOT_EDL))
        self.qcom_cache_button = _op(
            "op_wipe_cache_qcom", "trash", lambda: self.run_profile.emit("qcom_clear_cache"))
        self.qcom_backup_button = _op(
            "op_backup_efs_qcom", "backup", lambda: self.open_backup_platform.emit("qcom"))
        self.qcom_flash_button = _op(
            "qcom_xml_flash_title", "flash", self.open_qcom_xml_flash.emit, danger=True)
        self._branch_buttons["qcom"] = (
            self.qcom_info_button, self.qcom_frp_button, self.qcom_format_button,
            self.qcom_cache_button, self.reboot_edl_button, self.qcom_backup_button,
            self.qcom_flash_button,
        )
        self.qcom_box = _section_box(tr("platform_qcom"), self._branch_buttons["qcom"])

        # --- Branch 8: Compact ADB / MTP ---
        self.read_button = _op("read_info", "info", self.read)
        self.mtp_button = _op("read_mtp", "phone", self.read_mtp)
        self.adb_frp_button = _op("reset_frp_adb", "shield", self.reset_frp_adb, danger=True)
        self.battery_button = _op("battery_info", "battery", self.read_battery)
        self.reboot_button = _op("reboot_system", "power", self.reboot_system)
        self.recovery_button = _op("reboot_recovery", "restart", self.reboot_recovery)
        self.adb_fb_info_button = _op(
            "xiaomi_fb_info", "info", lambda: self._run_fastboot(tr("xiaomi_fb_info"), (("getvar", "all"),)))
        self.adb_fb_frp_button = _op(
            "op_fb_frp", "shield", self._confirm_xiaomi_fb_frp, danger=True)
        self._branch_buttons["adb"] = (
            self.read_button, self.mtp_button, self.adb_frp_button,
            self.battery_button, self.reboot_button, self.recovery_button,
            self.adb_fb_info_button, self.adb_fb_frp_button,
        )
        self.common_box = _section_box(tr("section_adb_general"), self._branch_buttons["adb"])

        for br_key, br_btns in self._branch_buttons.items():
            grp = QButtonGroup(self)
            grp.setExclusive(True)
            for b in br_btns:
                grp.addButton(b)
            self._branch_groups[br_key] = grp

        self._branch_widgets: dict[str, QGroupBox] = {
            "samsung": self.samsung_box,
            "samsung_dl": self.samsung_dl_box,
            "xiaomi_fb": self.xiaomi_fb_box,
            "huawei_fb": self.huawei_fb_box,
            "brom": self.mtk_brom_box,
            "preloader": self.mtk_preloader_box,
            "meta": self.mtk_meta_box,
            "spd": self.spd_box,
            "qcom": self.qcom_box,
            "adb": self.common_box,
        }

        # Single-Card Stack: shows ONLY the active branch on screen (zero visual clutter!)
        self.branch_stack = QStackedWidget()
        for box in self._branch_widgets.values():
            self.branch_stack.addWidget(box)

        self.details = QLabel(tr("device_info_hint"))
        self.details.setWordWrap(True)
        self.details.hide()

        # --- DFT Pro Action Bar: Selected Operation Indicator + Green ▶ Start Button ---
        self.start_bar = QFrame()
        self.start_bar.setObjectName("StartBar")
        sbar = QHBoxLayout(self.start_bar)
        sbar.setContentsMargins(8, 6, 8, 6)
        sbar.setSpacing(6)
        self.selected_op_label = QLabel(tr("selected_op_none"))
        self.selected_op_label.setObjectName("SelectedOpBadge")
        self.copy_button = QPushButton(tr("copy_report"))
        self.copy_button.clicked.connect(self._copy)
        self.save_button = QPushButton(tr("save_report"))
        self.save_button.clicked.connect(self._save)
        self.start_button = QPushButton(f"▶  {tr('start_operation')}")
        self.start_button.setObjectName("StartBtn")
        self.start_button.setMinimumHeight(36)
        self.start_button.clicked.connect(self.start_selected)
        self._set_report(None)
        sbar.addWidget(self.selected_op_label, 1)
        sbar.addWidget(self.copy_button)
        sbar.addWidget(self.save_button)
        sbar.addWidget(self.start_button)

        layout = QVBoxLayout(self)
        layout.setSpacing(5)
        layout.addWidget(self.brand_header_card)
        layout.addWidget(self.mode_bar_frame)
        layout.addWidget(self.branch_stack, 1)
        layout.addWidget(self.start_bar)
        layout.addWidget(self.details)

        self._apply_visibility()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def active_branch(self) -> str:
        return self._active_branch

    def selected_operation(self) -> QAbstractButton | None:
        return self._selected_op

    def _select_op(self, btn: QAbstractButton) -> None:
        if btn not in self._op_actions:
            return
        btn.setChecked(True)
        self._selected_op = btn
        self._sync_start_bar()

    def _ensure_branch_selection(self) -> None:
        btns = self._branch_buttons.get(self._active_branch, ())
        if self._selected_op in btns and self._selected_op.isEnabled():
            self._selected_op.setChecked(True)
        else:
            pick = next((b for b in btns if b.isEnabled()), btns[0] if btns else None)
            self._selected_op = pick
            if pick is not None:
                pick.setChecked(True)
        self._sync_start_bar()

    def _sync_start_bar(self) -> None:
        if self.waiting:
            self.start_button.setEnabled(True)
            self.start_button.setText(f"✖  {tr('cancel')}")
            return
        op = self._selected_op
        if op is None:
            self.selected_op_label.setText(tr("selected_op_none"))
            self.start_button.setEnabled(False)
            self.start_button.setText(f"▶  {tr('start_operation')}")
            return
        self.selected_op_label.setText(f"◉  {op.text()}")
        self.start_button.setEnabled(op.isEnabled())
        self.start_button.setText(f"▶  {tr('start_operation')}")

    def start_selected(self) -> None:
        """Execute the currently selected isolated operation (DFT Pro ▶ Start button)."""
        if self.waiting:
            self.cancel_wait()
            return
        op = self._selected_op
        if op is None or not op.isEnabled():
            return
        action = self._op_actions.get(op)
        if callable(action):
            action()

    def set_loaders_dir(self, loaders_dir: str) -> None:
        self.loaders_dir = loaders_dir
        self._refresh_brand_loaders()

    def _refresh_brand_loaders(self) -> None:
        prof = brand_profile(self._brand)
        lang = "ar" if is_rtl() else "en"
        inv = scan_brand_loaders(self.loaders_dir, self._brand)
        self.brand_loader_status.setText(inv.summary(lang, prof.chips))
        self.brand_loader_button.setText(
            f"{tr('import_brand_loaders')} ({self._brand})"
        )

    def _inspect_samsung_firmware(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("samsung_inspect_fw"), "", "Samsung Odin Firmware (*.tar *.tar.md5);;All Files (*)"
        )
        if not paths:
            return
        info = self._report[0] if self._report else None
        rep = validate_samsung_odin(paths, device_info=info)
        lines = [f"━━━ {tr('samsung_inspect_fw')} ━━━", rep.summary]
        if rep.excluded_protected:
            lines.append(f"أقسام محمية مستبعدة: {', '.join(rep.excluded_protected)}")
        for err in rep.errors:
            lines.append(f"✖ {err}")
        for warn in rep.warnings:
            lines.append(f"⚠ {warn}")
        for line in lines:
            self.logbus.log(line)
        self.notice.emit("\n".join(lines))

    def _import_brand_loaders(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, f"{tr('import_brand_loaders')} — {self._brand}"
        )
        if not folder:
            return
        base = self.loaders_dir or os.path.join(os.path.expanduser("~"), "Syriatool", "loaders")
        res = import_brand_loaders(folder, base, self._brand)
        msg = res.summary("ar" if is_rtl() else "en")
        self._refresh_brand_loaders()
        self.logbus.log(msg)
        self.notice.emit(msg)

    def set_brand_models(self, models: list) -> None:
        """Populate the inline DFT Pro Quick Model Selector strictly for the active brand."""
        self.quick_model_combo.blockSignals(True)
        self.quick_model_combo.clear()
        self.quick_model_combo.addItem(tr("quick_model_auto"), None)
        for m in models:
            # Show the friendly name (e.g. "Itel A70 (Unisoc T603)") and the model
            # code, so a technician recognises the device and search matches both.
            self.quick_model_combo.addItem(f"{m.name}  ·  {m.model}  [{m.soc}]", m)
        self.quick_model_combo.blockSignals(False)

    def _on_quick_model_changed(self, _idx: int) -> None:
        model = self.quick_model_combo.currentData()
        if model is not None:
            self.quick_model_picked.emit(model)

    def set_brand(self, brand: str) -> None:
        """Transform the entire Tools workspace to ``brand``'s dedicated branches & loaders."""
        self._brand = brand
        prof = brand_profile(brand)
        self._active_branch = prof.default_branch
        self._apply_visibility()

    def show_platform(self, platform: str) -> None:
        self._platform = platform
        self._active_branch = self._preferred_branch_for_state()
        self._apply_visibility()

    def show_mediatek(self, shown: bool) -> None:
        self.show_platform("mtk" if shown else "spd")

    def select_mode(self, mode_key: str) -> None:
        """Switch the stacked workspace strictly to ``mode_key``."""
        if mode_key in self._branch_widgets:
            self._active_branch = mode_key
            self._apply_visibility()

    def _available_branches(self) -> dict[str, bool]:
        prof = brand_profile(self._brand)
        is_mtk = self._platform == "mtk"
        is_spd = self._platform == "spd"
        is_qcom = self._platform == "qcom"
        return {
            "samsung": prof.samsung_mode,
            "samsung_dl": prof.samsung_mode,
            "xiaomi_fb": prof.xiaomi_fastboot,
            "huawei_fb": prof.huawei_fastboot,
            "brom": is_mtk,
            "preloader": is_mtk,
            "meta": is_mtk and prof.meta_mode,
            "spd": is_spd,
            "qcom": is_qcom,
            # On Samsung, ADB is inside Samsung's dedicated ADB & *#0*# branch!
            "adb": not prof.samsung_mode,
        }

    def _preferred_branch_for_state(self) -> str:
        avail = self._available_branches()
        prof = brand_profile(self._brand)
        if self._platform == "spd" and avail["spd"]:
            return "spd"
        if self._platform == "qcom" and avail["qcom"]:
            return "qcom"
        if avail.get(prof.default_branch):
            return prof.default_branch
        return next((k for k, ok in avail.items() if ok), "adb")

    def _apply_visibility(self) -> None:
        prof = brand_profile(self._brand)
        avail = self._available_branches()

        for key, btn in self.mode_buttons.items():
            btn.setVisible(avail.get(key, False))

        if not avail.get(self._active_branch, False):
            self._active_branch = self._preferred_branch_for_state()

        if self._active_branch in self.mode_buttons:
            self.mode_buttons[self._active_branch].setChecked(True)

        # Explicit visibility tracks availability per (Brand, Chip); QStackedWidget shows ONLY 1 card!
        for key, box in self._branch_widgets.items():
            box.setVisible(avail[key])

        for br_key, br_btns in self._branch_buttons.items():
            shown = avail.get(br_key, False)
            for btn in br_btns:
                btn.setVisible(shown)

        self.branch_stack.setCurrentWidget(self._branch_widgets[self._active_branch])

        chip_label = tr(f"platform_{self._platform}") if self._platform in ("mtk", "spd", "qcom") else self._platform
        self.brand_badge_label.setPixmap(brand_badge(self._brand, 32))
        edge = "border-right" if is_rtl() else "border-left"
        self.brand_header_card.setStyleSheet(f"#BrandCard {{ {edge}: 5px solid {prof.accent}; }}")
        self.brand_title.setText(f"{self._brand}  —  {chip_label}")
        self.brand_banner.setText(prof.summary())
        self._refresh_brand_loaders()
        self._update_buttons()

    def on_event(self, event) -> None:
        if not self.presence.update(event):
            return
        self._changes += 1
        if self.waiting:
            return
        if self.presence.mode is None and self._report is not None:
            return
        self._set_report(None)
        self.details.setText(tr("device_info_hint"))

    def set_device_busy(self, busy: bool) -> None:
        self._device_busy = busy
        self._update_buttons()

    def read(self) -> None:
        if self.busy or self._device_busy:
            return
        self._start(self.engines.adb, DeviceMode.ADB, tr("scanning_adb"))

    def read_mtp(self) -> None:
        engine = getattr(self.engines, "mtp", None)
        if engine is not None and not self.busy and not self._device_busy:
            self._start(engine, DeviceMode.MTP, tr("reading"))

    def read_battery(self) -> None:
        self._run(tr("battery_info"), READ_BATTERY)

    def reboot_system(self) -> None:
        self.ask.emit(tr("ask_reboot"), lambda: self._run(tr("reboot_system"), REBOOT_SYSTEM))

    def reboot_recovery(self) -> None:
        self.ask.emit(tr("ask_recovery"),
                      lambda: self._run(tr("reboot_recovery"), REBOOT_RECOVERY))

    def reset_frp_adb(self) -> None:
        self.ask.emit(tr("ask_frp_adb"),
                      lambda: self._run_commands(tr("reset_frp_adb"), FRP_RESET_COMMANDS))

    def _confirm_meta_factory_reset(self) -> None:
        self.ask.emit(
            tr("ask_meta_reset"),
            lambda: self._run_service_tool(
                tr("mtk_meta_reset"), lambda cb: mtk_meta_factory_reset(cb)),
        )

    def _set_mtk_transport(self, transport: str) -> None:
        setter = getattr(self.engines.mtk, "set_transport", None)
        if setter is not None:
            setter(transport)

    def _run_mtk_profile(self, transport: str, profile_id: str) -> None:
        self._set_mtk_transport(transport)
        self.run_profile.emit(profile_id)

    def _mtk_reboot_normal(self) -> None:
        mtk = self.engines.mtk
        if mtk is None or self.busy or self._device_busy:
            return
        reboot_fn = getattr(mtk, "reboot_normal", None)
        if reboot_fn is None:
            return
        self._run_service_tool(tr("mtk_pl_reboot"), lambda cb: reboot_fn(cb))

    def _probe_samsung_download(self) -> None:
        eng = getattr(self.engines, "samsung", None)
        if eng is None or self.busy or self._device_busy:
            return
        self._start(eng, DeviceMode.SAMSUNG_DOWNLOAD, tr("scanning_samsung_dl"))

    def _exit_samsung_download(self) -> None:
        eng = getattr(self.engines, "samsung", None)
        if eng is None or self.busy or self._device_busy:
            return
        self._run_service_tool(tr("samsung_dl_exit"), lambda cb: eng.reboot_normal(cb))

    def _run_fastboot(self, name: str, commands: tuple[tuple[str, ...], ...], value: str = "") -> None:
        fastboot = getattr(self.engines, "fastboot", None)
        if fastboot is None or self.busy or self._device_busy:
            return
        self._worker = TaskWorker(fastboot, AdbTask(name, "", commands, timeout=30), value=value)
        self._worker.line.connect(self._on_line)
        self._worker.progress.connect(self.advanced)
        self._worker.finished.connect(self._on_task)
        self._thread = start_in_thread(self._worker, self, self._done)
        self._update_buttons()
        self.busy_changed.emit(True)
        self._on_line(f"━━━ {name} ━━━")

    def _confirm_xiaomi_fb_frp(self) -> None:
        self.ask.emit(
            tr("ask_fb_frp"),
            lambda: self._run_fastboot(tr("xiaomi_fb_frp"), (("erase", "frp"), ("reboot",))),
        )

    def _run_huawei_frp_key(self) -> None:
        if self.busy or self._device_busy:
            return
        key, accepted = QInputDialog.getText(
            self, tr("huawei_fb_key"), tr("task_input"), QLineEdit.EchoMode.Password
        )
        key = key.strip()
        if not accepted or not key:
            return
        self._run_fastboot(tr("huawei_fb_key"), (("oem", "frp-unlock", "{input}"), ("reboot",)), value=key)

    def _run(self, name: str, command: tuple[str, ...]) -> None:
        self._run_commands(name, (command,))

    def _run_commands(self, name: str, commands: tuple[tuple[str, ...], ...]) -> None:
        if self.busy or self._device_busy:
            return
        engine = self.engines.adb
        fastboot = getattr(self.engines, "fastboot", None)
        if (self.presence.mode is DeviceMode.FASTBOOT and len(commands) == 1
                and commands[0] != READ_BATTERY and fastboot):
            engine = fastboot
        self._worker = TaskWorker(engine, AdbTask(name, "", commands, timeout=30))
        self._worker.line.connect(self._on_line)
        self._worker.progress.connect(self.advanced)
        self._worker.finished.connect(self._on_task)
        self._thread = start_in_thread(self._worker, self, self._done)
        self._update_buttons()
        self.busy_changed.emit(True)
        self._on_line(f"━━━ {name} ━━━")

    @Slot(str)
    def _on_line(self, line: str) -> None:
        self.logbus.log(line)

    def _run_service_tool(self, title: str, fn) -> None:
        if self.busy or self._device_busy:
            return
        self._worker = _ServiceToolWorker(fn)
        self._worker.line.connect(self._on_line)
        self._worker.finished.connect(self._on_service_tool)
        self._thread = start_in_thread(self._worker, self, self._done)
        self._update_buttons()
        self.busy_changed.emit(True)
        self._on_line(f"━━━ {title} ━━━")

    @Slot(object)
    def _on_service_tool(self, result) -> None:
        if getattr(result, "ok", False):
            self.advanced.emit(100)
        if not getattr(result, "lines", None):
            summary = getattr(result, "summary", None) or task_result_text(result)
            self.logbus.log(summary)

    @Slot(object)
    def _on_task(self, result: TaskResult) -> None:
        if result.ok:
            self.advanced.emit(100)
        self.logbus.log(task_result_text(result))

    def _toggle_wait(self) -> None:
        if self.waiting:
            self.cancel_wait()
        elif not self.busy and not self._device_busy:
            self._set_mtk_transport("auto")
            self.waiting = True
            self._waiting_engine = self.engines.mtk
            self._start(self.engines.mtk, DeviceMode.MTK_BROM, tr("wait_hint"))

    def _toggle_wait_preloader(self) -> None:
        if self.waiting:
            self.cancel_wait()
        elif self.engines.mtk is not None and not self.busy and not self._device_busy:
            self._set_mtk_transport("serial")
            self.waiting = True
            self._waiting_engine = self.engines.mtk
            self._start(self.engines.mtk, DeviceMode.MTK_PRELOADER, tr("wait_hint"))

    def _toggle_wait_spd(self) -> None:
        spd = getattr(self.engines, "spd", None)
        if self.waiting:
            self.cancel_wait()
        elif spd is not None and not self.busy and not self._device_busy:
            self.waiting = True
            self._waiting_engine = spd
            self._start(spd, DeviceMode.SPD_DOWNLOAD, tr("wait_hint"))

    def _toggle_wait_qcom(self) -> None:
        qcom = getattr(self.engines, "qcom", None)
        if self.waiting:
            self.cancel_wait()
        elif qcom is not None and not self.busy and not self._device_busy:
            self.waiting = True
            self._waiting_engine = qcom
            self._start(qcom, DeviceMode.QUALCOMM_EDL, tr("wait_hint"))

    def cancel_wait(self) -> None:
        self.wait_button.setEnabled(False)
        self.mtk_pl_info_button.setEnabled(False)
        self.spd_info_button.setEnabled(False)
        self.qcom_info_button.setEnabled(False)
        engine = self._waiting_engine or self.engines.mtk
        if engine is not None:
            engine.cancel_read()

    def _update_buttons(self) -> None:
        idle = not self.busy and not self._device_busy
        for button in (
            self.read_button, self.battery_button, self.reboot_button,
            self.recovery_button, self.reboot_edl_button,
            self.reboot_download_button, self.adb_frp_button,
            self.open_youtube_button, self.open_chrome_button,
            self.samsung_adb_button, self.samsung_read_adb_button,
            self.samsung_frp_adb_button, self.samsung_battery_button,
            self.samsung_recovery_button, self.samsung_reboot_button,
            self.open_spd_hub_button,
            self.mtk_meta_info_button, self.mtk_meta_adb_button,
            self.mtk_meta_reset_button, self.mtk_meta_reboot_button,
            self.brand_loader_button,
            self.samsung_inspect_fw_button,
            self.xiaomi_fb_edl_button,
        ):
            button.setEnabled(idle)
        self.quick_model_combo.setEnabled(idle)
        sam_ok = idle and getattr(self.engines, "samsung", None) is not None
        self.samsung_dl_probe_button.setEnabled(sam_ok)
        self.samsung_dl_exit_button.setEnabled(sam_ok)
        fb_ok = idle and getattr(self.engines, "fastboot", None) is not None
        for btn in (
            self.xiaomi_fb_info_button, self.xiaomi_fb_anti_button,
            self.xiaomi_fb_frp_button, self.xiaomi_fb_rec_button, self.xiaomi_fb_reboot_button,
            self.huawei_fb_info_button, self.huawei_fb_key_button,
            self.huawei_fb_getvar_button, self.huawei_fb_reboot_button,
            self.adb_fb_info_button, self.adb_fb_frp_button,
        ):
            btn.setEnabled(fb_ok)
        self.mtp_button.setEnabled(idle and getattr(self.engines, "mtp", None) is not None)

        mtk = self.engines.mtk
        mtk_ok = idle and mtk is not None
        mtk_write = mtk_ok and getattr(mtk, "writing_enabled", False)
        mtk_waiting = self.waiting and self._waiting_engine is mtk
        self.wait_button.setEnabled(mtk_waiting or mtk_ok)
        self.wait_button.setText(tr("cancel" if mtk_waiting else "wait_mtk"))
        self.mtk_pl_info_button.setEnabled(mtk_waiting or mtk_ok)
        self.mtk_pl_info_button.setText(tr("cancel" if mtk_waiting else "mtk_pl_info"))
        self.mtk_pl_reboot_button.setEnabled(mtk_ok)
        self.mtk_brom_backup_button.setEnabled(mtk_ok)
        self.mtk_pl_backup_button.setEnabled(mtk_ok)
        for btn in (
            self.mtk_frp_button, self.mtk_format_button, self.mtk_brom_cache_button,
            self.mtk_brom_unlock_button, self.mtk_brom_lock_button, self.mtk_brom_flash_button,
            self.mtk_pl_frp_button, self.mtk_pl_format_button, self.mtk_pl_cache_button,
            self.mtk_pl_unlock_button, self.mtk_pl_lock_button,
        ):
            btn.setEnabled(mtk_write)

        spd = getattr(self.engines, "spd", None)
        spd_ok = idle and spd is not None
        spd_write = spd_ok and getattr(spd, "writing_enabled", False)
        self.spd_info_button.setEnabled((self.waiting and self._waiting_engine is spd) or spd_ok)
        self.spd_info_button.setText(
            tr("cancel" if (self.waiting and self._waiting_engine is spd) else "wait_spd"))
        self.spd_backup_button.setEnabled(spd_ok)
        for btn in (self.spd_frp_button, self.spd_format_button, self.spd_cache_button):
            btn.setEnabled(spd_write)

        qcom = getattr(self.engines, "qcom", None)
        qcom_ok = idle and qcom is not None
        qcom_write = qcom_ok and getattr(qcom, "writing_enabled", False)
        self.qcom_info_button.setEnabled((self.waiting and self._waiting_engine is qcom) or qcom_ok)
        self.qcom_info_button.setText(
            tr("cancel" if (self.waiting and self._waiting_engine is qcom) else "wait_qcom"))
        self.qcom_backup_button.setEnabled(qcom_ok)
        for btn in (self.qcom_frp_button, self.qcom_format_button, self.qcom_cache_button, self.qcom_flash_button):
            btn.setEnabled(qcom_write)
        self._ensure_branch_selection()

    def _start(self, engine, mode: DeviceMode, message: str) -> None:
        self._changes_at_start = self._changes
        self._set_report(None)
        self.details.setText(message)
        self._worker = InfoWorker(engine, mode)
        self._worker.finished.connect(self._show)
        self._thread = start_in_thread(self._worker, self, self._done)
        self._update_buttons()
        self.busy_changed.emit(True)
        self.notice.emit(message)

    @Slot(object)
    def _show(self, info) -> None:
        if self._changes != self._changes_at_start and not self.waiting:
            return
        lines = info_lines(info)
        mode = self.presence.mode
        if info.extra.get("status") == "none" and mode is DeviceMode.UNKNOWN:
            lines = [mode_text(mode)] + lines
        elif not info.extra.get("status"):
            known = mode not in (None, DeviceMode.UNKNOWN) and info.mode is not DeviceMode.MTP
            shown = mode if known else info.mode
            lines = [f"{tr('detected_mode')}: {mode_text(shown)}"] + lines
        text = "\n".join(lines)
        self.details.setText(text)
        if not info.extra.get("status"):
            self._set_report((info, lines))
            self.advanced.emit(100)
        self.logbus.log(" | ".join(lines))
        if not info.extra.get("status"):
            self.logbus.log(tr("read_done"))
            self.info_read.emit(info)

    def _set_report(self, report) -> None:
        self._report = report
        for button in (self.copy_button, self.save_button):
            button.setEnabled(report is not None)

    def _copy(self) -> None:
        if self._report is None:
            return
        _info, lines = self._report
        QGuiApplication.clipboard().setText(device_report(lines, datetime.now()))
        self.logbus.log(tr("copied"))

    def _save(self) -> None:
        if self._report is None:
            return
        info, lines = self._report
        now = datetime.now()
        save_text_as(self, tr("save_report"), report_file_name(info, now),
                     device_report(lines, now), self.logbus.log)

    @Slot()
    def _done(self) -> None:
        self._worker = self._thread = None
        self.waiting = False
        self._waiting_engine = None
        self._update_buttons()
        self.busy_changed.emit(False)


def _tool(
    key: str, picture: str, action, danger: bool = False, selectable: bool = False,
) -> QAbstractButton:
    if selectable:
        radio = QRadioButton(cmd(key))
        radio.setProperty("cmdKey", key)  # lets the theme/commands switch relabel live
        radio.setMinimumHeight(32)
        radio.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        radio.setObjectName("Danger" if danger else "Primary")
        radio.setProperty("opTile", "true")
        if danger:
            radio.setProperty("opDanger", "true")
        return radio
    button = QPushButton(icon(picture), cmd(key))
    button.setProperty("cmdKey", key)  # lets the commands switch relabel live
    button.setIconSize(QSize(16, 16))
    button.setMinimumHeight(34)
    button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    button.setObjectName("Danger" if danger else "Primary")
    button.clicked.connect(lambda _checked=False: action())
    return button


def _section_box(title: str, buttons: tuple[QAbstractButton, ...], hint_text: str = "") -> QGroupBox:
    box = QGroupBox(title)
    outer = QVBoxLayout(box)
    outer.setContentsMargins(10, 12, 10, 8)
    outer.setSpacing(6)
    if hint_text:
        lbl = QLabel(hint_text)
        lbl.setObjectName("MutedHint")
        lbl.setWordWrap(True)
        outer.addWidget(lbl)
    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(14)
    grid.setVerticalSpacing(6)
    grid.setColumnStretch(0, 1)
    grid.setColumnStretch(1, 1)
    rows = (len(buttons) + 1) // 2 if len(buttons) > 3 else len(buttons)
    for idx, btn in enumerate(buttons):
        grid.addWidget(btn, idx % rows, idx // rows)
    outer.addLayout(grid)
    outer.addStretch()
    return box
