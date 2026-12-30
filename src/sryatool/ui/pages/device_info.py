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

from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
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
from sryatool.ui.icons import icon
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
from sryatool.ui.strings import is_rtl, tr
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
        hdr.setContentsMargins(10, 8, 10, 8)
        hdr.setSpacing(8)
        hdr_text = QVBoxLayout()
        hdr_text.setSpacing(2)
        self.brand_title = QLabel(tr("tools"))
        self.brand_title.setObjectName("PageTitle")
        self.brand_banner = QLabel(tr("tools_hint"))
        self.brand_banner.setWordWrap(True)
        self.brand_loader_status = QLabel()
        self.brand_loader_status.setWordWrap(True)
        hdr_text.addWidget(self.brand_title)
        hdr_text.addWidget(self.brand_banner)
        hdr_text.addWidget(self.brand_loader_status)
        self.brand_loader_button = QPushButton(icon("gear"), tr("import_brand_loaders"))
        self.brand_loader_button.clicked.connect(self._import_brand_loaders)
        hdr.addLayout(hdr_text, 1)
        hdr.addWidget(self.brand_loader_button)

        # --- Clean Horizontal Sub-Branch Tabs ("كل عملية ملزمة بعملياتها") ---
        self.mode_buttons: dict[str, QPushButton] = {}
        mode_group = QButtonGroup(self)
        mode_group.setExclusive(True)
        mode_bar = QHBoxLayout()
        mode_bar.setSpacing(4)
        for key, label_key in (
            ("samsung", "mode_pill_samsung"),
            ("samsung_dl", "mode_pill_samsung_dl"),
            ("brom", "mode_pill_brom"),
            ("preloader", "mode_pill_preloader"),
            ("meta", "mode_pill_meta"),
            ("spd", "mode_pill_spd"),
            ("qcom", "mode_pill_qcom"),
            ("adb", "mode_pill_adb"),
        ):
            btn = QPushButton(tr(label_key))
            btn.setObjectName("SubTab")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _c=False, k=key: self.select_mode(k))
            mode_group.addButton(btn)
            mode_bar.addWidget(btn)
            self.mode_buttons[key] = btn
        mode_bar.addStretch()

        # --- Branch 1: Samsung Dedicated ADB & *#0*# Test Mode ---
        self.samsung_adb_button = _tool("samsung_testmode_adb", "phone", lambda: self._run_service_tool(
            tr("samsung_testmode_adb"), lambda cb: samsung_testmode_enable_adb(cb)))
        self.samsung_read_adb_button = _tool("read_info", "info", self.read)
        self.samsung_frp_adb_button = _tool("reset_frp_adb", "link", self.reset_frp_adb, danger=True)
        self.open_youtube_button = _tool("open_youtube", "link", lambda: self._run_service_tool(
            tr("open_youtube"), lambda cb: open_youtube_or_chrome(YOUTUBE_URL, self.engines.adb, cb)))
        self.open_chrome_button = _tool("open_chrome", "link", lambda: self._run_service_tool(
            tr("open_chrome"), lambda cb: open_youtube_or_chrome(CHROME_URL, self.engines.adb, cb)))
        self.samsung_box = _section_box(
            tr("section_samsung_mode"),
            (
                self.samsung_adb_button, self.samsung_read_adb_button,
                self.samsung_frp_adb_button, self.open_youtube_button,
                self.open_chrome_button,
            ),
            hint_text=tr("section_samsung_mode_hint"),
        )

        # --- Branch 2: Samsung Download Mode ---
        self.reboot_download_button = _tool(
            "reboot_download", "usb", lambda: self._run(tr("reboot_download"), REBOOT_DOWNLOAD))
        self.samsung_inspect_fw_button = _tool(
            "samsung_inspect_fw", "info", self._inspect_samsung_firmware)
        self.samsung_dl_box = _section_box(
            tr("section_samsung_dl"),
            (self.reboot_download_button, self.samsung_inspect_fw_button),
            hint_text=tr("section_samsung_dl_hint"),
        )

        # --- Branch 3: MediaTek — BROM Mode ---
        self.wait_button = _tool("wait_mtk", "chip", self._toggle_wait)
        self.mtk_frp_button = _tool(
            "reset_frp_mtk", "link", lambda: self._run_mtk_profile("usb", "mtk_erase_frp"), danger=True)
        self.mtk_format_button = _tool(
            "format_data_mtk", "trash", lambda: self._run_mtk_profile("usb", "mtk_fix_logo_hang"),
            danger=True)
        self.mtk_brom_cache_button = _tool(
            "mtk_brom_cache", "trash", lambda: self._run_mtk_profile("usb", "mtk_clear_cache"))
        self.mtk_brom_unlock_button = _tool(
            "mtk_brom_unlock", "power", lambda: self._run_mtk_profile("usb", "mtk_unlock_bootloader"),
            danger=True)
        self.mtk_brom_lock_button = _tool(
            "mtk_brom_lock", "power", lambda: self._run_mtk_profile("usb", "mtk_lock_bootloader"),
            danger=True)
        self.mtk_brom_box = _section_box(
            tr("section_mtk_brom"),
            (
                self.wait_button, self.mtk_frp_button,
                self.mtk_format_button, self.mtk_brom_cache_button,
                self.mtk_brom_unlock_button, self.mtk_brom_lock_button,
            ),
            hint_text=tr("section_mtk_brom_hint"),
        )

        # --- Branch 4: MediaTek — Preloader / DA V6 (Infinix / Tecno / Itel / Modern MTK) ---
        self.mtk_pl_info_button = _tool("mtk_pl_info", "chip", self._toggle_wait_preloader)
        self.mtk_pl_frp_button = _tool(
            "mtk_pl_frp", "link", lambda: self._run_mtk_profile("serial", "mtk_erase_frp"), danger=True)
        self.mtk_pl_format_button = _tool(
            "mtk_pl_format", "trash", lambda: self._run_mtk_profile("serial", "mtk_fix_logo_hang"),
            danger=True)
        self.mtk_pl_unlock_button = _tool(
            "mtk_pl_unlock", "power", lambda: self._run_mtk_profile("serial", "mtk_unlock_bootloader"),
            danger=True)
        self.mtk_pl_reboot_button = _tool("mtk_pl_reboot", "restart", self._mtk_reboot_normal)
        self.mtk_preloader_box = _section_box(
            tr("section_mtk_preloader"),
            (
                self.mtk_pl_info_button, self.mtk_pl_frp_button,
                self.mtk_pl_format_button, self.mtk_pl_unlock_button,
                self.mtk_pl_reboot_button,
            ),
            hint_text=tr("section_mtk_preloader_hint"),
        )

        # --- Branch 5: MediaTek — Meta Mode (Transsion: Infinix / Tecno / Itel) ---
        self.mtk_meta_info_button = _tool("mtk_meta_info", "info", lambda: self._run_service_tool(
            tr("mtk_meta_info"), lambda cb: mtk_meta_read_info(cb)))
        self.mtk_meta_adb_button = _tool("mtk_meta_adb", "chip", lambda: self._run_service_tool(
            tr("mtk_meta_adb"), lambda cb: mtk_meta_enable_adb(cb)))
        self.mtk_meta_reset_button = _tool(
            "mtk_meta_reset", "trash", self._confirm_meta_factory_reset, danger=True)
        self.mtk_meta_reboot_button = _tool("mtk_meta_reboot", "power", lambda: self._run_service_tool(
            tr("mtk_meta_reboot"), lambda cb: mtk_meta_reboot_normal(cb)))
        self.mtk_meta_box = _section_box(
            tr("section_mtk_meta"),
            (
                self.mtk_meta_info_button, self.mtk_meta_adb_button,
                self.mtk_meta_reset_button, self.mtk_meta_reboot_button,
            ),
            hint_text=tr("section_mtk_meta_hint"),
        )

        # --- Branch 6: SPD / Unisoc (Quick Controls + Direct Link to Universal SPD Hub) ---
        self.spd_info_button = _tool("wait_spd", "chip", self._toggle_wait_spd)
        self.spd_frp_button = _tool(
            "reset_frp_spd", "link", lambda: self.run_profile.emit("spd_erase_frp"), danger=True)
        self.spd_format_button = _tool(
            "format_data_spd", "trash", lambda: self.run_profile.emit("spd_reset_data"),
            danger=True)
        self.open_spd_hub_button = _tool("open_spd_hub", "usb", self.open_spd_hub.emit)
        self.spd_box = _section_box(
            tr("platform_spd"),
            (
                self.spd_info_button, self.spd_frp_button,
                self.spd_format_button, self.open_spd_hub_button,
            ),
            hint_text=tr("section_spd_hint"),
        )

        # --- Branch 7: Qualcomm EDL 9008 ---
        self.qcom_info_button = _tool("wait_qcom", "chip", self._toggle_wait_qcom)
        self.qcom_frp_button = _tool(
            "reset_frp_qcom", "link", lambda: self.run_profile.emit("qcom_erase_frp"), danger=True)
        self.qcom_format_button = _tool(
            "format_data_qcom", "trash", lambda: self.run_profile.emit("qcom_reset_data"),
            danger=True)
        self.reboot_edl_button = _tool(
            "reboot_edl", "usb", lambda: self._run(tr("reboot_edl"), REBOOT_EDL))
        self.qcom_box = _section_box(
            tr("platform_qcom"),
            (
                self.qcom_info_button, self.qcom_frp_button,
                self.qcom_format_button, self.reboot_edl_button,
            ),
            hint_text=tr("section_qcom_hint"),
        )

        # --- Branch 8: Compact ADB / MTP (Strictly Trimmed Essentials) ---
        self.read_button = _tool("read_info", "info", self.read)
        self.mtp_button = _tool("read_mtp", "phone", self.read_mtp)
        self.adb_frp_button = _tool("reset_frp_adb", "link", self.reset_frp_adb, danger=True)
        self.battery_button = _tool("battery_info", "battery", self.read_battery)
        self.reboot_button = _tool("reboot_system", "power", self.reboot_system)
        self.recovery_button = _tool("reboot_recovery", "restart", self.reboot_recovery)
        self.common_box = _section_box(
            tr("section_adb_general"),
            (
                self.read_button, self.mtp_button,
                self.adb_frp_button, self.battery_button,
                self.reboot_button, self.recovery_button,
            ),
            hint_text=tr("section_adb_general_hint"),
        )

        self._branch_widgets: dict[str, QGroupBox] = {
            "samsung": self.samsung_box,
            "samsung_dl": self.samsung_dl_box,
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

        self.copy_button = QPushButton(tr("copy_report"))
        self.copy_button.clicked.connect(self._copy)
        self.save_button = QPushButton(tr("save_report"))
        self.save_button.clicked.connect(self._save)
        self._set_report(None)
        report_buttons = QHBoxLayout()
        report_buttons.addWidget(self.copy_button)
        report_buttons.addWidget(self.save_button)
        report_buttons.addStretch()

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.addWidget(self.brand_header_card)
        layout.addLayout(mode_bar)
        layout.addWidget(self.branch_stack, 1)
        layout.addLayout(report_buttons)
        layout.addWidget(self.details)

        self._apply_visibility()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def active_branch(self) -> str:
        return self._active_branch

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
        base = self.loaders_dir or os.path.join(os.path.expanduser("~"), "SryaTool", "loaders")
        res = import_brand_loaders(folder, base, self._brand)
        msg = res.summary("ar" if is_rtl() else "en")
        self._refresh_brand_loaders()
        self.logbus.log(msg)
        self.notice.emit(msg)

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

        for btn in (
            self.wait_button, self.mtk_frp_button, self.mtk_format_button,
            self.mtk_brom_cache_button, self.mtk_brom_unlock_button, self.mtk_brom_lock_button,
        ):
            btn.setVisible(avail["brom"])
        for btn in (
            self.mtk_pl_info_button, self.mtk_pl_frp_button, self.mtk_pl_format_button,
            self.mtk_pl_unlock_button, self.mtk_pl_reboot_button,
        ):
            btn.setVisible(avail["preloader"])
        for btn in (
            self.mtk_meta_info_button, self.mtk_meta_adb_button,
            self.mtk_meta_reset_button, self.mtk_meta_reboot_button,
        ):
            btn.setVisible(avail["meta"])
        for btn in (
            self.spd_info_button, self.spd_frp_button,
            self.spd_format_button, self.open_spd_hub_button,
        ):
            btn.setVisible(avail["spd"])
        for btn in (
            self.qcom_info_button, self.qcom_frp_button,
            self.qcom_format_button, self.reboot_edl_button,
        ):
            btn.setVisible(avail["qcom"])
        for btn in (
            self.samsung_adb_button, self.samsung_read_adb_button,
            self.samsung_frp_adb_button, self.open_youtube_button, self.open_chrome_button,
        ):
            btn.setVisible(avail["samsung"])
        self.reboot_download_button.setVisible(avail["samsung_dl"])
        self.samsung_inspect_fw_button.setVisible(avail["samsung_dl"])
        for btn in (
            self.read_button, self.mtp_button, self.adb_frp_button,
            self.battery_button, self.reboot_button, self.recovery_button,
        ):
            btn.setVisible(avail["adb"])

        self.branch_stack.setCurrentWidget(self._branch_widgets[self._active_branch])

        chip_label = tr(f"platform_{self._platform}") if self._platform in ("mtk", "spd", "qcom") else self._platform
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
            self.samsung_frp_adb_button, self.open_spd_hub_button,
            self.mtk_meta_info_button, self.mtk_meta_adb_button,
            self.mtk_meta_reset_button, self.mtk_meta_reboot_button,
            self.brand_loader_button,
            self.samsung_inspect_fw_button,
        ):
            button.setEnabled(idle)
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
        for btn in (
            self.mtk_frp_button, self.mtk_format_button, self.mtk_brom_cache_button,
            self.mtk_brom_unlock_button, self.mtk_brom_lock_button,
            self.mtk_pl_frp_button, self.mtk_pl_format_button, self.mtk_pl_unlock_button,
        ):
            btn.setEnabled(mtk_write)

        spd = getattr(self.engines, "spd", None)
        spd_ok = idle and spd is not None
        spd_write = spd_ok and getattr(spd, "writing_enabled", False)
        self.spd_info_button.setEnabled((self.waiting and self._waiting_engine is spd) or spd_ok)
        self.spd_info_button.setText(
            tr("cancel" if (self.waiting and self._waiting_engine is spd) else "wait_spd"))
        self.spd_frp_button.setEnabled(spd_write)
        self.spd_format_button.setEnabled(spd_write)

        qcom = getattr(self.engines, "qcom", None)
        qcom_ok = idle and qcom is not None
        qcom_write = qcom_ok and getattr(qcom, "writing_enabled", False)
        self.qcom_info_button.setEnabled((self.waiting and self._waiting_engine is qcom) or qcom_ok)
        self.qcom_info_button.setText(
            tr("cancel" if (self.waiting and self._waiting_engine is qcom) else "wait_qcom"))
        self.qcom_frp_button.setEnabled(qcom_write)
        self.qcom_format_button.setEnabled(qcom_write)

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


def _tool(key: str, picture: str, action, danger: bool = False) -> QPushButton:
    button = QPushButton(icon(picture), tr(key))
    button.setObjectName("Danger" if danger else "Primary")
    button.clicked.connect(lambda _checked=False: action())
    return button


def _section_box(title: str, buttons: tuple[QPushButton, ...], hint_text: str = "") -> QGroupBox:
    box = QGroupBox(title)
    outer = QVBoxLayout(box)
    outer.setSpacing(8)
    if hint_text:
        lbl = QLabel(hint_text)
        lbl.setWordWrap(True)
        outer.addWidget(lbl)
    grid = QGridLayout()
    grid.setSpacing(8)
    for idx, btn in enumerate(buttons):
        grid.addWidget(btn, idx // 2, idx % 2)
    outer.addLayout(grid)
    outer.addStretch()
    return box
