"""Tools tab: brand-specialized, mode-isolated service workspace.

Each brand exposes ONLY its real hardware modes and operations:
- Samsung: Samsung Mode (*#0*# ADB, MTP/ADB YouTube & Chrome, Download Mode),
  MTK (BROM + Preloader/V6), Qualcomm EDL 9008, SPD/Unisoc, ADB/MTP.
- Infinix / Tecno / Itel (Transsion): 3 Isolated MTK sections (BROM / Preloader-V6 /
  Meta Mode), SPD/Unisoc, ADB/MTP (no Samsung *#0*# or Download Mode).
- Xiaomi / Honor / OPPO / Vivo / Realme / Motorola: strictly bound to their real
  chipsets and modes with an interactive mode-filter strip.
"""

from datetime import datetime

from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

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
from sryatool.ui.strings import tr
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
    """Read details and execute brand-specialized, mode-isolated service tools."""

    busy_changed = Signal(bool)
    notice = Signal(str)  # what is going on, for the Connection box
    advanced = Signal(int)  # percent of the running command
    ask = Signal(str, object)  # question, and what to call on a yes
    info_read = Signal(object)  # DeviceInfo of a successful read
    run_profile = Signal(str)  # maintenance profile id triggered from quick tools

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self.presence = DevicePresence()
        self._worker = None
        self._thread = None
        self._device_busy = False
        self.waiting = False  # for a powered-off MTK, SPD or QCOM phone
        self._waiting_engine = None
        self._changes = 0  # target changes; a read they overlap is stale
        self._changes_at_start = 0
        self._brand = "Samsung"
        self._platform = "mtk"
        self._active_mode = "all"

        title = QLabel(tr("tools"))
        title.setObjectName("PageTitle")
        self.brand_banner = QLabel(tr("tools_hint"))
        self.brand_banner.setWordWrap(True)

        # --- Interactive Mode Selector Strip ("كل عملية ملزمة بعملياتها") ---
        self.mode_buttons: dict[str, QPushButton] = {}
        mode_group = QButtonGroup(self)
        mode_group.setExclusive(True)
        mode_bar = QHBoxLayout()
        mode_bar.setSpacing(4)
        for key, label_key in (
            ("all", "mode_filter_all"),
            ("brom", "mode_pill_brom"),
            ("preloader", "mode_pill_preloader"),
            ("meta", "mode_pill_meta"),
            ("spd", "mode_pill_spd"),
            ("qcom", "mode_pill_qcom"),
            ("samsung", "mode_pill_samsung"),
            ("adb", "mode_pill_adb"),
        ):
            btn = QPushButton(tr(label_key))
            btn.setObjectName("Filter")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _c=False, k=key: self.select_mode(k))
            mode_group.addButton(btn)
            mode_bar.addWidget(btn)
            self.mode_buttons[key] = btn
        mode_bar.addStretch()
        self.mode_buttons["all"].setChecked(True)

        # --- Samsung Exclusive Section (*#0*# Test Mode / Download Mode) ---
        self.samsung_adb_button = _tool("samsung_testmode_adb", "phone", lambda: self._run_service_tool(
            tr("samsung_testmode_adb"), lambda cb: samsung_testmode_enable_adb(cb)))
        self.reboot_download_button = _tool(
            "reboot_download", "usb", lambda: self._run(tr("reboot_download"), REBOOT_DOWNLOAD))
        self.samsung_box = _section_box(
            tr("section_samsung_mode"),
            (self.samsung_adb_button, self.reboot_download_button),
            hint_text=tr("section_samsung_mode_hint"),
        )

        # --- General ADB & MTP Section (Mode-Bound Operations) ---
        self.read_button = _tool("read_info", "info", self.read)
        self.mtp_button = _tool("read_mtp", "phone", self.read_mtp)
        self.battery_button = _tool("battery_info", "battery", self.read_battery)
        self.adb_frp_button = _tool("reset_frp_adb", "link", self.reset_frp_adb, danger=True)
        self.open_youtube_button = _tool("open_youtube", "link", lambda: self._run_service_tool(
            tr("open_youtube"), lambda cb: open_youtube_or_chrome(YOUTUBE_URL, self.engines.adb, cb)))
        self.open_chrome_button = _tool("open_chrome", "link", lambda: self._run_service_tool(
            tr("open_chrome"), lambda cb: open_youtube_or_chrome(CHROME_URL, self.engines.adb, cb)))
        self.reboot_button = _tool("reboot_system", "power", self.reboot_system)
        self.recovery_button = _tool("reboot_recovery", "restart", self.reboot_recovery)
        self.common_box = _section_box(
            tr("section_adb_general"),
            (
                self.read_button, self.mtp_button,
                self.adb_frp_button, self.battery_button,
                self.open_youtube_button, self.open_chrome_button,
                self.reboot_button, self.recovery_button,
            ),
            hint_text=tr("section_adb_general_hint"),
        )

        # --- MediaTek Section 1: BROM Mode (BootROM / SLA-DAA Bypass) ---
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

        # --- MediaTek Section 2: Preloader / DA V6 (Infinix / Tecno / Itel / Modern MTK) ---
        self.mtk_pl_info_button = _tool("mtk_pl_info", "chip", self._toggle_wait_preloader)
        self.mtk_pl_frp_button = _tool(
            "mtk_pl_frp", "link", lambda: self._run_mtk_profile("serial", "mtk_erase_frp"), danger=True)
        self.mtk_pl_format_button = _tool(
            "mtk_pl_format", "trash", lambda: self._run_mtk_profile("serial", "mtk_fix_logo_hang"),
            danger=True)
        self.mtk_pl_unlock_button = _tool(
            "mtk_pl_unlock", "power", lambda: self._run_mtk_profile("serial", "mtk_unlock_bootloader"),
            danger=True)
        self.mtk_pl_reboot_button = _tool(
            "mtk_pl_reboot", "restart", self._mtk_reboot_normal)
        self.mtk_preloader_box = _section_box(
            tr("section_mtk_preloader"),
            (
                self.mtk_pl_info_button, self.mtk_pl_frp_button,
                self.mtk_pl_format_button, self.mtk_pl_unlock_button,
                self.mtk_pl_reboot_button,
            ),
            hint_text=tr("section_mtk_preloader_hint"),
        )

        # --- MediaTek Section 3: Meta Mode (Transsion: Infinix / Tecno / Itel) ---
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

        # --- SPD / Unisoc Section ---
        self.spd_info_button = _tool("wait_spd", "chip", self._toggle_wait_spd)
        self.spd_frp_button = _tool(
            "reset_frp_spd", "link", lambda: self.run_profile.emit("spd_erase_frp"), danger=True)
        self.spd_format_button = _tool(
            "format_data_spd", "trash", lambda: self.run_profile.emit("spd_reset_data"),
            danger=True)
        self.spd_box = _section_box(
            tr("platform_spd"),
            (self.spd_info_button, self.spd_frp_button, self.spd_format_button),
            hint_text=tr("section_spd_hint"),
        )

        # --- Qualcomm EDL 9008 Section (including Reboot EDL 9008) ---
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

        self.details = QLabel(tr("device_info_hint"))
        self.details.setWordWrap(True)
        self.details.hide()  # shown in the Connection box; kept for the report

        self.copy_button = QPushButton(tr("copy_report"))
        self.copy_button.clicked.connect(self._copy)
        self.save_button = QPushButton(tr("save_report"))
        self.save_button.clicked.connect(self._save)
        self._set_report(None)
        report_buttons = QHBoxLayout()
        report_buttons.addWidget(self.copy_button)
        report_buttons.addWidget(self.save_button)
        report_buttons.addStretch()

        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)
        for section in (
            self.samsung_box,
            self.mtk_brom_box,
            self.mtk_preloader_box,
            self.mtk_meta_box,
            self.spd_box,
            self.qcom_box,
            self.common_box,
        ):
            body.addWidget(section)
        body.addLayout(report_buttons)
        body.addWidget(self.details)
        body.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.brand_banner)
        layout.addLayout(mode_bar)
        layout.addWidget(scroll, 1)

        self._apply_visibility()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def set_brand(self, brand: str) -> None:
        """Specialize visible modes and tools for ``brand``."""
        self._brand = brand
        self._active_mode = "all"
        self.mode_buttons["all"].setChecked(True)
        self._apply_visibility()

    def show_platform(self, platform: str) -> None:
        self._platform = platform
        self._active_mode = "all"
        self.mode_buttons["all"].setChecked(True)
        self._apply_visibility()

    def show_mediatek(self, shown: bool) -> None:
        self.show_platform("mtk" if shown else "spd")

    def select_mode(self, mode_key: str) -> None:
        """Isolate the workspace to a single mode (or 'all' valid modes for this brand/chip)."""
        if mode_key in self.mode_buttons:
            self._active_mode = mode_key
            self.mode_buttons[mode_key].setChecked(True)
            self._apply_visibility()

    def _apply_visibility(self) -> None:
        prof = brand_profile(self._brand)
        is_mtk = self._platform == "mtk"
        is_spd = self._platform == "spd"
        is_qcom = self._platform == "qcom"

        avail = {
            "brom": is_mtk,
            "preloader": is_mtk,
            "meta": is_mtk and prof.meta_mode,
            "spd": is_spd,
            "qcom": is_qcom,
            "samsung": prof.samsung_mode,
            "adb": True,
        }

        # Update mode pills: show only modes valid for this Brand + Chip
        for key, btn in self.mode_buttons.items():
            btn.setVisible(key == "all" or avail.get(key, False))

        if self._active_mode != "all" and not avail.get(self._active_mode, False):
            self._active_mode = "all"
            self.mode_buttons["all"].setChecked(True)

        def show_sec(key: str) -> bool:
            return avail[key] and self._active_mode in ("all", key)

        vis_brom = show_sec("brom")
        vis_pl = show_sec("preloader")
        vis_meta = show_sec("meta")
        vis_spd = show_sec("spd")
        vis_qcom = show_sec("qcom")
        vis_sam = show_sec("samsung")
        vis_adb = show_sec("adb")

        self.mtk_brom_box.setVisible(vis_brom)
        for btn in (
            self.wait_button, self.mtk_frp_button, self.mtk_format_button,
            self.mtk_brom_cache_button, self.mtk_brom_unlock_button, self.mtk_brom_lock_button,
        ):
            btn.setVisible(vis_brom)

        self.mtk_preloader_box.setVisible(vis_pl)
        for btn in (
            self.mtk_pl_info_button, self.mtk_pl_frp_button, self.mtk_pl_format_button,
            self.mtk_pl_unlock_button, self.mtk_pl_reboot_button,
        ):
            btn.setVisible(vis_pl)

        self.mtk_meta_box.setVisible(vis_meta)
        for btn in (
            self.mtk_meta_info_button, self.mtk_meta_adb_button,
            self.mtk_meta_reset_button, self.mtk_meta_reboot_button,
        ):
            btn.setVisible(vis_meta)

        self.spd_box.setVisible(vis_spd)
        for btn in (self.spd_info_button, self.spd_frp_button, self.spd_format_button):
            btn.setVisible(vis_spd)

        self.qcom_box.setVisible(vis_qcom)
        for btn in (
            self.qcom_info_button, self.qcom_frp_button,
            self.qcom_format_button, self.reboot_edl_button,
        ):
            btn.setVisible(vis_qcom)

        self.samsung_box.setVisible(vis_sam)
        for btn in (self.samsung_adb_button, self.reboot_download_button):
            btn.setVisible(vis_sam)

        self.common_box.setVisible(vis_adb)
        for btn in (
            self.read_button, self.mtp_button, self.adb_frp_button, self.battery_button,
            self.open_youtube_button, self.open_chrome_button,
            self.reboot_button, self.recovery_button,
        ):
            btn.setVisible(vis_adb)

        chip_label = tr(f"platform_{self._platform}") if self._platform in ("mtk", "spd", "qcom") else self._platform
        self.brand_banner.setText(f"{self._brand}  —  {chip_label}  |  {prof.summary()}")
        self._update_buttons()

    def on_event(self, event) -> None:
        if not self.presence.update(event):
            return  # some other device: keep the details and any read
        self._changes += 1
        if self.waiting:
            return  # the phone it waits for, which may also reconnect in BROM
        if self.presence.mode is None and self._report is not None:
            return  # unplugged after a good read: keep it to copy or save
        self._set_report(None)
        self.details.setText(tr("device_info_hint"))

    def set_device_busy(self, busy: bool) -> None:
        """Another page owns the device, so nothing here may talk to it."""
        self._device_busy = busy
        self._update_buttons()

    def read(self) -> None:
        """Scan ADB: always the adb engine, so the phone shows its USB-debug prompt."""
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
        self._run_service_tool(
            tr("mtk_pl_reboot"),
            lambda cb: reboot_fn(cb),
        )

    def _run(self, name: str, command: tuple[str, ...]) -> None:
        self._run_commands(name, (command,))

    def _run_commands(self, name: str, commands: tuple[tuple[str, ...], ...]) -> None:
        # The question stays open while the technician works, so check again here.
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
        self._on_line(f"{tr('task_started')}: {name}")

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
        self._on_line(f"{tr('task_started')}: {title}")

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
            self.samsung_adb_button,
            self.mtk_meta_info_button, self.mtk_meta_adb_button,
            self.mtk_meta_reset_button, self.mtk_meta_reboot_button,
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
            # The detected mode: the MTK engine always reports BROM.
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
    outer.setSpacing(6)
    if hint_text:
        lbl = QLabel(hint_text)
        lbl.setWordWrap(True)
        outer.addWidget(lbl)
    grid = QGridLayout()
    grid.setSpacing(8)
    for idx, btn in enumerate(buttons):
        grid.addWidget(btn, idx // 2, idx % 2)
    outer.addLayout(grid)
    return box
