"""Main window: brands on top, the Connection box, the tools beside it, the console below."""

from datetime import datetime
import os
import threading
from itertools import permutations

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import sryatool
from sryatool.core.ota_updater import ota_summary_text, resolve_models_db_path
from sryatool.core.types import DeviceMode
from sryatool.detect.monitor import Connected
from sryatool.ui.console import Console
from sryatool.ui.icons import app_icon, brand_icon, icon, logo
from sryatool.ui.pages.backup import BackupPage
from sryatool.ui.pages.connect import ConnectPage
from sryatool.ui.pages.device_info import DeviceInfoPage
from sryatool.ui.pages.logs import LogsPage
from sryatool.ui.pages.models import ModelsPage
from sryatool.ui.pages.mtk_flash import MtkFlashPage
from sryatool.ui.pages.readiness_center import ReadinessCenterPage
from sryatool.ui.pages.settings import SettingsPage
from sryatool.ui.pages.spd_hub import SpdHubPage
from sryatool.ui.pages.system_maintenance import SystemMaintenancePage
from sryatool.ui.present import (
    BRANDS,
    MTK_MODES,
    SERIAL_MODES,
    brand_of,
    brand_profile,
    format_work_line,
    platform_from_adb_info,
    describe_event,
    driver_lines,
    port_lines,
    why_locked,
)
from sryatool.ui.strings import is_rtl, tr

_TABS = {
    "device_info": DeviceInfoPage,
    "readiness": ReadinessCenterPage,
    "spd_hub": SpdHubPage,
    "models": ModelsPage,
    "backup": BackupPage,
    "mtk_flash": MtkFlashPage,
    "system_maintenance": SystemMaintenancePage,
    "logs": LogsPage,
    "settings": SettingsPage,
}
# The ones that drive the phone.
_DEVICE_PAGES = ("connect", "device_info", "spd_hub", "backup", "system_maintenance", "mtk_flash")
_MEDIATEK_TABS = ("backup", "mtk_flash")
_CHIPS = {"mtk": "MediaTek", "spd": "SPD / Unisoc", "qcom": "Qualcomm EDL"}
_TAB_ICONS = {
    "device_info": "chip",
    "readiness": "check",
    "spd_hub": "usb",
    "models": "models",
    "backup": "backup",
    "mtk_flash": "flash",
    "system_maintenance": "shield",
    "logs": "logs",
    "settings": "gear",
}
_CHIP_ICONS = {"mtk": "chip", "spd": "usb", "qcom": "flash"}


class _WindowsScan(QObject):
    """Asks Windows about drivers and COM ports without holding up the window."""

    found = Signal(object)  # list of (working, text)

    def __init__(self, devices, parent=None):
        super().__init__(parent)
        self._devices = devices

    def drivers(self, vid: int, pid: int) -> None:
        self._start(lambda: driver_lines(self._devices.drivers(vid, pid)))

    def ports(self) -> None:
        self._start(lambda: port_lines(self._devices.ports()))

    def _start(self, work) -> None:
        # A daemon thread: closing the program must not wait for PowerShell.
        threading.Thread(target=self._run, args=(work,), daemon=True).start()

    def _run(self, work) -> None:
        try:
            lines = work()
        except Exception as exc:
            lines = [(False, f"{tr('driver_error')}: {str(exc) or type(exc).__name__}")]
        try:
            self.found.emit(lines)
        except RuntimeError:
            pass  # the window is gone


class _PipelineBar(QFrame):
    """Graphical 5-stage live servicing pipeline: Detect -> Identify -> Validate -> Execute -> Verify."""

    _STAGES = (
        ("detect", "stage_detect"),
        ("identify", "stage_identify"),
        ("validate", "stage_validate"),
        ("execute", "stage_execute"),
        ("verify", "stage_verify"),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PipelineBar")
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 3, 4, 3)
        row.setSpacing(4)
        self.steps: dict[str, QLabel] = {}
        for idx, (key, tr_key) in enumerate(self._STAGES, start=1):
            lbl = QLabel(f"{idx}. {tr(tr_key)}")
            lbl.setObjectName("StagePill")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setProperty("stage", "idle")
            row.addWidget(lbl, 1)
            self.steps[key] = lbl

    def set_stage(self, key: str, state: str) -> None:
        lbl = self.steps.get(key)
        if lbl is None:
            return
        lbl.setProperty("stage", state)
        lbl.style().unpolish(lbl)
        lbl.style().polish(lbl)

    def reset(self) -> None:
        for key in self.steps:
            self.set_stage(key, "idle")


class MainWindow(QMainWindow):
    """Application shell; everything it needs is passed in."""

    def __init__(self, engines, monitor, logbus, make_report=None,
                 settings=None, on_settings=None, devices=None):
        super().__init__()
        self.engines = engines
        self.monitor = monitor
        self.logbus = logbus
        self._usb: dict[tuple[int, int], Connected] = {}  # connected phones, by ids
        self._scan = None if devices is None else _WindowsScan(devices, self)

        direction = (Qt.LayoutDirection.RightToLeft if is_rtl()
                     else Qt.LayoutDirection.LeftToRight)
        self.setWindowTitle("Syriatool")
        self.setWindowIcon(app_icon())
        self.setLayoutDirection(direction)
        self.resize(1240, 740)
        self.setMinimumSize(960, 620)

        self.connection = ConnectPage(engines, logbus)
        self._pages: dict[str, QWidget] = {"connect": self.connection}
        self._stack = QStackedWidget()
        self._tabs: dict[str, QPushButton] = {}
        self.brands: dict[str, QPushButton] = {}
        self.chips: dict[str, QPushButton] = {}
        self.console = Console()

        tab_row = self._row("OperationTab", self._tabs, {name: tr(name) for name in _TABS},
                            self.goto)
        self._tabs["device_info"].setText(tr("tools"))
        for tab_name, tab_btn in self._tabs.items():
            tab_btn.setIcon(icon(_TAB_ICONS.get(tab_name, "info")))
            tab_btn.setIconSize(QSize(15, 15))
        # Settings already has a dedicated top-header button; hiding it here eliminates tab crowding!
        self._tabs["settings"].hide()
        for name, page_class in _TABS.items():
            page = page_class(engines, logbus)
            page.layout().setContentsMargins(8, 6, 8, 6)
            page.layout().setSpacing(6)
            for repeated in ("progress", "log_view"):  # the Connection box shows both
                if hasattr(page, repeated):
                    getattr(page, repeated).hide()
            self._pages[name] = page
            self._stack.addWidget(page)

        right = QWidget()
        column = QVBoxLayout(right)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        chip_row = self._row("ChipTab", self.chips, _CHIPS, self.choose_chip)
        for ck, cb in self.chips.items():
            cb.setIcon(icon(_CHIP_ICONS.get(ck, "chip")))
            cb.setIconSize(QSize(15, 15))
        column.addLayout(chip_row)
        column.addSpacing(3)
        column.addLayout(tab_row)
        self._stack.setObjectName("Panel")
        column.addWidget(self._stack, 1)
        column.addSpacing(4)
        self.pipeline = _PipelineBar()
        column.addWidget(self.pipeline)

        # True DFT Pro 2-Column Layout: Side Dock (Connection + Full Console/DIAG) | Main Workspace
        body = QWidget()
        body.setObjectName("Body")
        body.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.connection.setObjectName("Connection")
        self.connection.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.connection.setLayoutDirection(direction)
        self.console.setLayoutDirection(direction)
        self.dock_splitter = QSplitter(Qt.Orientation.Vertical)
        self.dock_splitter.setHandleWidth(2)
        self.dock_splitter.addWidget(self.connection)
        self.dock_splitter.addWidget(self.console)
        self.dock_splitter.setStretchFactor(0, 5)
        self.dock_splitter.setStretchFactor(1, 5)
        self.dock_splitter.setSizes([310, 320])
        right.setLayoutDirection(direction)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(2)
        splitter.addWidget(self.dock_splitter)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 38)
        splitter.setStretchFactor(1, 62)
        splitter.setSizes([450, 770])
        halves = QHBoxLayout(body)
        halves.setContentsMargins(4, 4, 4, 4)
        halves.setSpacing(0)
        halves.addWidget(splitter, 1)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._header())
        brands = QFrame()
        brands.setObjectName("Brands")
        brand_row = self._row("BrandTab", self.brands, {b: b for b in BRANDS}, self.choose_brand)
        for b_name, b_btn in self.brands.items():
            b_btn.setIcon(brand_icon(b_name, 16))
            b_btn.setIconSize(QSize(16, 16))
        brand_row.setContentsMargins(6, 5, 6, 5)
        brand_row.setSpacing(4)
        brands.setLayout(brand_row)
        layout.addWidget(brands)
        layout.addWidget(body, 1)
        self.setCentralWidget(central)
        self.statusBar().addPermanentWidget(
            QLabel(f"{tr('version')}: {sryatool.__version__}"))

        self._wire(make_report, settings, on_settings)
        self.choose_brand(BRANDS[0])
        self.choose_chip("mtk")
        self.goto("device_info")
        self.console.say(f"Syriatool {sryatool.__version__} — {tr('ready')}")

    def _header(self) -> QFrame:
        header = QFrame()
        header.setObjectName("Header")
        header.setFixedHeight(44)
        picture = QLabel()
        picture.setPixmap(logo())
        name = QLabel("Syriatool")
        name.setObjectName("AppName")
        ver = QLabel(f"v{sryatool.__version__}")
        ver.setObjectName("VersionPill")
        self.screenshot_button = QPushButton(icon("phone"), tr("take_screenshot"))
        self.screenshot_button.setIconSize(QSize(14, 14))
        self.screenshot_button.setObjectName("Quiet")
        self.screenshot_button.clicked.connect(self._take_screenshot)
        self._ready = QLabel()
        self._ready.setObjectName("Ready")
        settings = QPushButton(icon("gear"), tr("settings"))
        settings.setIconSize(QSize(14, 14))
        settings.setObjectName("Quiet")
        settings.clicked.connect(lambda: self.goto("settings"))
        row = QHBoxLayout(header)
        row.setContentsMargins(10, 0, 10, 0)
        row.setSpacing(8)
        row.addWidget(picture)
        row.addWidget(name)
        row.addWidget(ver)
        row.addSpacing(8)
        row.addWidget(self.screenshot_button)
        row.addStretch()
        row.addWidget(self._ready)
        row.addWidget(settings)
        return header

    def _take_screenshot(self) -> None:
        out_dir = os.path.join(os.path.expanduser("~"), "Syriatool", "screenshots")
        os.makedirs(out_dir, exist_ok=True)
        out_file = os.path.join(out_dir, f"sryatool_{datetime.now():%Y%m%d_%H%M%S}.png")
        self.grab().save(out_file)
        self.console.say(f"{tr('screenshot_saved')}: {out_file}", "OK")

    def _row(self, style: str, buttons: dict, labels: dict[str, str], action) -> QHBoxLayout:
        """Tab buttons of which one is always chosen."""
        group = QButtonGroup(self)
        group.setExclusive(True)
        row = QHBoxLayout()
        row.setSpacing(3)
        for name, label in labels.items():
            button = QPushButton(label.replace("&", "&&"))  # a single & marks a shortcut
            button.setObjectName(style)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, n=name: action(n))
            group.addButton(button)
            row.addWidget(button, 1)
            buttons[name] = button
        return row

    def _wire(self, make_report, settings, on_settings) -> None:
        # The device is shared: while one page uses it, the others are locked.
        for name, other in permutations(_DEVICE_PAGES, 2):
            self.page(name).busy_changed.connect(self.page(other).set_device_busy)
        for name in _DEVICE_PAGES:
            self.page(name).busy_changed.connect(self._on_busy)
        tools = self.page("device_info")
        for page in (self.connection, tools):
            page.info_read.connect(self._on_info)
            page.notice.connect(self.connection.work.append)
        self.connection.unplugged.connect(lambda: self.page("mtk_flash").set_chip(None))
        self.connection.adb_button.clicked.connect(tools.read)
        self.connection.port_button.clicked.connect(self.scan_ports)
        self.connection.cancel_button.clicked.connect(self.stop)
        tools.ask.connect(self.console.ask)
        tools.advanced.connect(self.connection.progress.setValue)
        tools.run_profile.connect(self._run_quick_profile)
        tools.open_spd_hub.connect(lambda: self.goto("spd_hub"))
        tools.quick_model_picked.connect(self._apply_model_profile)
        tools.open_page.connect(self.goto)
        tools.open_backup_platform.connect(self._open_platform_backup)
        tools.open_qcom_xml_flash.connect(lambda: self.page("readiness").open_qcom_xml_flash())
        readiness = self.page("readiness")
        readiness.open_page.connect(self.goto)
        readiness.download_mtk_requested.connect(self.page("settings")._download_loaders)
        readiness.ota_requested.connect(self.page("settings").trigger_ota_update)
        readiness.loaders_changed.connect(tools._refresh_brand_loaders)
        spd_hub = self.page("spd_hub")
        spd_hub.info_read.connect(self._on_info)
        spd_hub.notice.connect(self.connection.work.append)
        spd_hub.run_profile.connect(self._run_quick_profile)
        spd_hub.open_backup_spd.connect(self._open_spd_backup)
        spd_hub.open_settings.connect(lambda: self.goto("settings"))
        spd_hub.fdl_configured.connect(self._apply_spd_hub_fdl)
        models_page = self.page("models")
        models_page.model_selected.connect(self._apply_model_profile)
        models_page.run_profile.connect(self._run_quick_profile)
        models_page.open_page.connect(self.goto)
        models_page.read_device.connect(self._read_device_for_platform)
        models_page.ota_requested.connect(self.page("settings").trigger_ota_update)
        self.page("settings").ota_completed.connect(self._on_ota_completed)
        for name in ("backup", "system_maintenance", "mtk_flash"):
            self.page(name).progress.valueChanged.connect(self.connection.progress.setValue)
        self.console.clear_button.clicked.connect(self._clear)
        if self._scan is not None:
            self._scan.found.connect(self._show_lines)

        if make_report is not None:
            self.page("logs").make_report = make_report
        if settings is not None:
            self.page("settings").show_settings(settings)
            self.connection.auto.setChecked(settings.auto_connect)
        if on_settings is not None:
            self.page("settings").changed.connect(on_settings)
        self.connection.auto.toggled.connect(
            lambda on: self.page("settings").change(auto_connect=on))
        self.logbus.message.connect(self.statusBar().showMessage)
        self.logbus.message.connect(self._on_message)
        self._show_ready()

    def page(self, page_name: str) -> QWidget:
        """Return the named page; raise KeyError if there is no such page."""
        return self._pages[page_name]

    def page_names(self) -> list[str]:
        """The pages that ``goto`` can show."""
        return list(self._tabs)

    def _busy(self) -> bool:
        return any(self.page(name).busy for name in _DEVICE_PAGES)

    @Slot(bool)
    def _on_busy(self, busy: bool) -> None:
        if busy:
            self.console.withdraw()
            self.connection.work.begin()
            self.connection.progress.setValue(0)
        self.connection.cancel_button.setEnabled(busy)
        self.connection.adb_button.setEnabled(not busy)
        self.page("models").set_device_busy(busy)
        if busy:
            self.pipeline.set_stage("execute", "active")
        else:
            self.pipeline.set_stage("execute", "done")
            self.pipeline.set_stage("verify", "done")
            self.page("logs").refresh_audit_reports()
            self.page("readiness").refresh_summary()
        self._show_ready()

    def _show_ready(self) -> None:
        busy = self._busy()
        self._ready.setText(f"● {tr('working' if busy else 'ready')}")
        self._ready.setProperty("busy", "true" if busy else "false")
        self._ready.style().unpolish(self._ready)
        self._ready.style().polish(self._ready)

    @Slot(str)
    def _on_message(self, message: str) -> None:
        """A job's lines go to the Connection box, and its outcome to the console too."""
        if message.startswith(("✔", "✖")):
            self.console.say(message, "OK" if message.startswith("✔") else "WARN")
        # The Connection box sends its own reads there itself.
        if self._busy() and not self.connection.busy:
            clean = format_work_line(message)
            if clean:
                self.connection.work.append(clean)

    def _on_info(self, info) -> None:
        """Share what was read: the chip with the flash page, the model with mtk."""
        brand = brand_of(info)
        if brand is not None:
            self.choose_brand(brand)
        if info.mode is DeviceMode.ADB:
            set_model = getattr(self.engines.mtk, "set_model", None)
            if set_model is not None:
                set_model(info.model)
            inferred = platform_from_adb_info(info)
            if inferred in self.chips:
                self.choose_chip(inferred)
        elif info.mode in MTK_MODES:
            self.page("mtk_flash").set_chip(info.extra.get("hwcode"))
        report = self.page("models").update_live_security(info)
        lang = "ar" if is_rtl() else "en"
        kind = "OK" if report.level == "safe" else "WARN"
        self.console.say(report.summary(lang), kind)
        self.pipeline.set_stage("detect", "done")
        self.pipeline.set_stage("identify", "done")
        self.pipeline.set_stage("validate", "done" if report.level == "safe" else "active")
        # Feed the live-read chip to readiness so it checks the loader for THIS chip.
        self.page("readiness").set_device_chip(info)
        # Chimera flow: after an automatic read, surface the operations for the
        # common ADB/MTK cases so the command tiles appear without a manual tab
        # switch. SPD/Qualcomm keep their own hub pages, so they are not moved.
        if self.connection.auto.isChecked() and (
            info.mode is DeviceMode.ADB or info.mode in MTK_MODES
        ):
            self.goto("device_info")

    def handle_event(self, event) -> None:
        """Pass a monitor event to every page that follows the device."""
        key = (event.vid, event.pid)
        text = describe_event(event)
        if isinstance(event, Connected):
            self._usb[key] = event
            self.pipeline.set_stage("detect", "done")
            self.console.say(text, "OK")
            if self._scan is not None:
                self._scan.drivers(*key)
            if event.mode in MTK_MODES:  # may be the same phone, under the DA's ids
                self.choose_chip("mtk")
            elif event.mode is not DeviceMode.UNKNOWN and not self._busy():
                self.connection.work.reset()  # what it shows was another phone's
            if event.mode is DeviceMode.SPD_DOWNLOAD:
                self.choose_chip("spd")
            elif event.mode is DeviceMode.QUALCOMM_EDL:
                self.choose_chip("qcom")
        else:
            self._usb.pop(key, None)
            self.console.say(text)
        self.console.withdraw()
        for name in _DEVICE_PAGES:
            self.page(name).on_event(event)

    @Slot(object)
    def _show_lines(self, lines) -> None:
        for working, text in lines:
            self.console.say(text, "OK" if working else "WARN")
            self.logbus.log(text)

    def scan_ports(self) -> None:
        """Scan COM: find MediaTek/SPD serial ports and report their driver."""
        if self._scan is not None:
            self.console.say(tr("scanning_ports"))
            self._scan.ports()
            return
        serial = [event for event in self._usb.values() if event.mode in SERIAL_MODES]
        for event in serial:
            self.console.say(describe_event(event), "OK")
        if not serial:
            self.console.say(tr("no_port"), "WARN")

    def stop(self) -> None:
        """Only waiting can be stopped; cutting a job that drives the phone could harm it."""
        waiting = [self.page(name) for name in _DEVICE_PAGES if self.page(name).waiting]
        for page in waiting:
            page.cancel_wait()
        if not waiting:
            self.console.say(tr("cannot_stop"), "WARN")

    def _clear(self) -> None:
        if not self._busy():
            self.connection.work.reset()
            self.connection.progress.setValue(0)

    @Slot(object)
    def _on_ota_completed(self, result) -> None:
        """Live-reload ModelsPage & SPD presets after a verified cloud OTA update."""
        lang = "ar" if is_rtl() else "en"
        self.console.say(ota_summary_text(result, lang), "OK" if result.ok else "WARN")
        if not result.ok:
            return
        settings_page = self.page("settings")
        if result.models_updated:
            db_path = resolve_models_db_path(
                settings_page.user_config_dir or None,
                settings_page.bundle_dir or None,
            )
            self.page("models").load(db_path, settings_page.bundle_dir or None)
        if result.spd_profiles_updated:
            settings_page.load_spd_presets(
                settings_page.loaders_dir, settings_page.bundle_dir
            )

    def _open_platform_backup(self, platform: str) -> None:
        if platform in self.chips:
            self.choose_chip(platform)
        if not self._tabs["backup"].isHidden():
            self.goto("backup")

    def _open_spd_backup(self) -> None:
        self._open_platform_backup("spd")

    def _apply_spd_hub_fdl(self, fdl1: str, addr1: str, fdl2: str, addr2: str) -> None:
        settings_page = self.page("settings")
        updates = {"spd_fdl1_addr": addr1, "spd_fdl2_addr": addr2}
        if fdl1:
            updates["spd_fdl1_file"] = fdl1
        if fdl2:
            updates["spd_fdl2_file"] = fdl2
        settings_page.change(**updates)

    def _run_quick_profile(self, profile_id: str) -> None:
        self.goto("system_maintenance")
        self.page("system_maintenance").start_by_id(profile_id)

    def _apply_model_profile(self, model) -> None:
        """Configure platform tab, MTK model hint and SPD FDL addresses for ``model``."""
        if model.brand in self.brands:
            self.choose_brand(model.brand)
        self.choose_chip(model.platform)
        if model.platform == "mtk":
            set_model = getattr(self.engines.mtk, "set_model", None)
            if set_model is not None:
                set_model(model.model)
        elif model.platform == "spd":
            a1 = model.loader.get("fdl1_addr", "0x5000")
            a2 = model.loader.get("fdl2_addr", "0x9efffe00")
            self.page("settings").apply_spd_model_config(model.soc, a1, a2)
        elif model.platform == "qcom":
            self.page("settings").apply_qcom_model_config(model.loader.get("memory", model.storage))

    def _read_device_for_platform(self, platform: str) -> None:
        tools = self.page("device_info")
        if platform == "mtk":
            tools._toggle_wait()
        elif platform == "spd":
            tools._toggle_wait_spd()
        elif platform == "qcom":
            tools._toggle_wait_qcom()
        else:
            tools.read()

    def refresh_write_state(self) -> None:
        """Update tabs and controls after enabling or locking write operations."""
        chip = next((k for k, b in self.chips.items() if b.isChecked()), "mtk")
        self.choose_chip(chip)
        self.page("device_info")._update_buttons()
        self.page("spd_hub")._update_buttons()
        self.page("models")._update_op_states()
        self.page("mtk_flash")._reset_banner()
        self.page("mtk_flash")._update_controls()
        self.page("system_maintenance").refresh_locks()
        self.page("readiness").refresh_summary()

    def choose_brand(self, brand: str) -> None:
        if brand in self.brands:
            self.brands[brand].setChecked(True)
        prof = brand_profile(brand)
        for chip_key, btn in self.chips.items():
            btn.setVisible(chip_key in prof.chips)
        has_spd = "spd" in prof.chips
        self._tabs["spd_hub"].setVisible(has_spd)
        if not has_spd and self.current_page_name() == "spd_hub" and not self._busy():
            self.goto("device_info")
        set_brand = getattr(self.engines.mtk, "set_brand", None)
        if set_brand is not None:
            set_brand(brand)
        self.page("device_info").set_brand(brand)
        self.page("device_info").set_brand_models(
            self.page("models").catalog.search(brand=brand)
        )
        self.page("spd_hub").set_brand(brand)
        self.page("models").filter_brand(brand)
        current_chip = next((k for k, b in self.chips.items() if b.isChecked()), "mtk")
        self.page("readiness").set_context(brand, current_chip)
        if current_chip not in prof.chips or prof.default_chip == "spd":
            self.choose_chip(prof.default_chip)

    def choose_chip(self, chip: str) -> None:
        """Offer only what works for this chip and in this build."""
        self.chips[chip].setChecked(True)
        mediatek = chip == "mtk"
        has_engine = getattr(self.engines, chip, None) is not None
        self._tabs["backup"].setVisible(mediatek or has_engine)
        self._tabs["mtk_flash"].setVisible(mediatek and not why_locked(self.engines.mtk))
        self.page("backup").set_platform(chip)
        self.page("device_info").show_platform(chip)
        active_brand = next((b for b, btn in self.brands.items() if btn.isChecked()), BRANDS[0])
        self.page("readiness").set_context(active_brand, chip)
        if not mediatek:
            if not has_engine:
                self.console.say(tr("qcom_selected" if chip == "qcom" else "spd_selected"))
            hidden_now = ("mtk_flash",) if has_engine else _MEDIATEK_TABS
            if self.current_page_name() in hidden_now and not self._busy():
                self.goto("device_info")

    def closeEvent(self, event) -> None:
        for name in _DEVICE_PAGES:
            page = self.page(name)
            if page.waiting:  # nothing is at risk: stop waiting, then close
                page.busy_changed.connect(lambda _busy: QTimer.singleShot(0, self.close))
                page.cancel_wait()
                event.ignore()
                return
        # Quitting mid-operation would kill the thread while it drives the phone.
        if self._busy():
            self.logbus.log(tr("busy_close"))
            event.ignore()
            return
        event.accept()

    def follow_workspace(self, workspace) -> None:
        """Share the phone with the Workspace: one job at a time across both windows."""
        self.connection.set_passive()
        for name in _DEVICE_PAGES:
            workspace.share_with(self.page(name))
        if self._scan is not None:
            self._scan.found.connect(workspace.show_driver_lines)

    def goto(self, page_name: str) -> None:
        """Show the named page; raise KeyError if there is no such page."""
        self._tabs[page_name].setChecked(True)
        self._stack.setCurrentWidget(self._pages[page_name])

    def current_page_name(self) -> str:
        current = self._stack.currentWidget()
        return next(name for name, page in self._pages.items() if page is current)
