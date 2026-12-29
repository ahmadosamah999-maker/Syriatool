"""Main window: sections on top, the Connection box, the branch beside it, the console."""

import threading
import time
from itertools import permutations

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import sryatool
from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.detect.monitor import Connected
from sryatool.ui.console import Console
from sryatool.ui.countdown import Countdown
from sryatool.ui.icons import icon, logo
from sryatool.ui.pages.backup import BackupPage
from sryatool.ui.pages.connect import ConnectPage
from sryatool.ui.pages.device_info import DeviceInfoPage
from sryatool.ui.pages.fastboot_flash import FastbootFlashPage
from sryatool.ui.pages.logs import LogsPage
from sryatool.ui.pages.mtk_flash import MtkFlashPage
from sryatool.ui.pages.quick_service import QuickServicePage
from sryatool.ui.pages.services import ServicesPage
from sryatool.ui.pages.settings import SettingsPage
from sryatool.ui.pages.whatsapp import WhatsAppPage
from sryatool.ui.present import (
    MTK_MODES,
    SERIAL_MODES,
    PortWatch,
    com_port,
    describe_event,
    driver_lines,
    info_lines,
    key_lines,
    lock_mark,
    port_lines,
    why_locked,
)
from sryatool.ui.problems import has_code, note
from sryatool.ui.sections import (
    BRANCH_NAMES,
    BRANCHES,
    SECTIONS,
    TABS,
    place_for,
    section_of,
)
from sryatool.ui.strings import is_rtl, tr

_LIST_AGAIN_MS, _LIST_TRIES = 3000, 20
_PAGES = {"backup": BackupPage, "mtk_flash": MtkFlashPage,
          "fastboot_flash": FastbootFlashPage, "services": ServicesPage}
_TAB_NAMES = ("service", "backup", "mtk_flash", "fastboot_flash")
_HEADER = {"logs": LogsPage, "settings": SettingsPage}  # opened from the header
# The ones that drive the phone.
_DEVICE_PAGES = ("connect", "device_info", "quick_service", "backup", "mtk_flash",
                 "fastboot_flash", "whatsapp")


class _WindowsScan(QObject):
    """Asks Windows about drivers and COM ports without holding up the window."""

    found = Signal(object)  # list of (working, text)
    ports_found = Signal(object)  # list of UsbDevice

    def __init__(self, devices, parent=None):
        super().__init__(parent)
        self._devices = devices
        self._port_busy = False  # one port poll at a time, however often asked

    def poll_ports(self) -> None:
        """A quick, silent COM-port read for the live auto-detect; skips if busy."""
        if self._port_busy:
            return
        self._port_busy = True
        threading.Thread(target=self._poll_ports, daemon=True).start()

    def _poll_ports(self) -> None:
        try:
            ports = self._devices.ports()
        except Exception as exc:
            note(str(exc) or type(exc).__name__)
            ports = []
        finally:
            self._port_busy = False
        try:
            self.ports_found.emit(ports)
        except RuntimeError:
            pass  # the window is gone

    def drivers(self, vid: int, pid: int) -> None:
        self._start(lambda: driver_lines(self._settled(vid, pid)))

    def _settled(self, vid: int, pid: int) -> list:
        """Windows needs a moment to start the drivers of a phone that just appeared."""
        for _attempt in range(12):
            found = self._devices.drivers(vid, pid)
            if found and all(device.working for device in found):
                break
            time.sleep(0.5)
        return found

    def ports(self) -> None:
        self._start(lambda: port_lines(self._devices.ports()))

    def refresh_ports(self) -> None:
        """Only for the port box: says nothing."""
        self._start(list)

    def _start(self, work) -> None:
        # A daemon thread: closing the program must not wait for Windows.
        threading.Thread(target=self._run, args=(work,), daemon=True).start()

    def _run(self, work) -> None:
        try:
            lines = work()
        except Exception as exc:
            note(str(exc) or type(exc).__name__)
            lines = [(False, tr("driver_error"))]
        try:
            ports = self._devices.ports()  # after the drivers had time to start
        except Exception as exc:
            note(str(exc) or type(exc).__name__)
            ports = []
        try:
            self.found.emit(lines)
            self.ports_found.emit(ports)
        except RuntimeError:
            pass  # the window is gone


class _PhoneScan(QObject):
    """Lists the phones of adb, whose first answer can take many seconds."""

    found = Signal(object, bool)  # list of AdbDevice or the error's text; was asked for

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self._engine = engine
        self._running = False
        self._again: bool | None = None
        self._ended.connect(self._finish)

    _ended = Signal(object, bool)

    def start(self, asked: bool) -> None:
        if self._running:  # what it finds may be from before this phone
            self._again = asked or bool(self._again)
            return
        self._running = True
        threading.Thread(target=self._run, args=(asked,), daemon=True).start()

    def _run(self, asked: bool) -> None:
        try:
            result = self._engine.devices()
        except Exception as exc:
            result = str(exc) or type(exc).__name__
        try:
            self._ended.emit(result, asked)
        except RuntimeError:
            pass  # the window is gone

    @Slot(object, bool)
    def _finish(self, result, asked: bool) -> None:
        self._running = False
        if self._again is not None:
            asked, self._again = asked or self._again, None
            self.start(asked)
            return
        self.found.emit(result, asked)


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
        self._ports = PortWatch()  # announces each MediaTek/SPD COM port as it appears
        self._phones = (_PhoneScan(engines.adb, self)
                        if hasattr(engines.adb, "devices") else None)
        self._retries = 0  # of the list, while the phone shows "Allow USB debugging?"
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.setInterval(_LIST_AGAIN_MS)
        self._retry.timeout.connect(lambda: self._phones.start(False))

        direction = (Qt.LayoutDirection.RightToLeft if is_rtl()
                     else Qt.LayoutDirection.LeftToRight)
        self.setWindowTitle("Syriatool")
        self.setLayoutDirection(direction)
        self.resize(1180, 780)

        self.connection = ConnectPage(engines, logbus)
        self._pages: dict[str, QWidget] = {"connect": self.connection}
        self._stack = QStackedWidget()
        self._tabs: dict[str, QPushButton] = {}
        self.sections: dict[str, QPushButton] = {}
        self.branches: dict[str, QPushButton] = {}
        self._section = "samsung"
        self._phone_section = "samsung"  # the last one that has branches
        self._phone_branch = "adb"  # the last one chosen of those
        self.console = Console()
        self._countdown = Countdown(parent=self)  # fills the bar while an op runs

        self._pages["device_info"] = tools = DeviceInfoPage(engines, logbus)
        self._pages["quick_service"] = quick = QuickServicePage(engines, logbus)
        self._pages["whatsapp"] = whatsapp = WhatsAppPage(engines, logbus)
        pages = {"service": self._service_page(tools, quick), "whatsapp": whatsapp}
        for name, page_class in {**_PAGES, **_HEADER}.items():
            self._pages[name] = pages[name] = page_class(engines, logbus)
        for name, page in pages.items():
            page.layout().setContentsMargins(14, 10, 14, 10)
            page.layout().setSpacing(8)
            self._stack.addWidget(page)
        self._stacked = pages
        for page in (quick, *pages.values()):
            for repeated in ("progress", "log_view"):  # the Connection box shows both
                if hasattr(page, repeated):
                    getattr(page, repeated).hide()

        self._tab_group = QButtonGroup(self)  # one page at a time, also from the header
        self._tab_group.setExclusive(True)
        tab_row = self._row("OperationTab", self._tabs,
                            {name: tr(name) for name in _TAB_NAMES},
                            self.goto, self._tab_group)

        right = QWidget()
        column = QVBoxLayout(right)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.branch_row = QWidget()
        branch_row = self._row("ChipTab", self.branches, BRANCH_NAMES,
                               lambda branch: self.open_section(self._section, branch))
        branch_row.setContentsMargins(0, 0, 0, 6)
        self.branch_row.setLayout(branch_row)
        column.addWidget(self.branch_row)
        column.addLayout(tab_row)
        self._stack.setObjectName("Panel")
        column.addWidget(self._stack, 1)
        column.addSpacing(8)
        self.console.setFixedHeight(190)  # a question must not resize the window
        column.addWidget(self.console)

        # The Connection box is on the left in both languages.
        body = QWidget()
        body.setObjectName("Body")
        body.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.connection.setObjectName("Connection")
        self.connection.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        halves = QHBoxLayout(body)
        halves.setContentsMargins(9, 9, 9, 9)
        halves.setSpacing(9)
        for half, stretch in ((self.connection, 9), (right, 11)):
            half.setLayoutDirection(direction)
            halves.addWidget(half, stretch)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._header())
        brands = QFrame()
        brands.setObjectName("Brands")
        brand_row = self._row("BrandTab", self.sections, SECTIONS, self.open_section)
        brand_row.setContentsMargins(9, 7, 9, 7)
        brand_row.setSpacing(7)
        brands.setLayout(brand_row)
        self.sections["mediatek"].setToolTip(tr("sections_mediatek_tip"))
        layout.addWidget(brands)
        layout.addWidget(body, 1)
        self.setCentralWidget(central)
        self.statusBar().addPermanentWidget(
            QLabel(f"{tr('version')}: {sryatool.__version__}"))

        self._wire(make_report, settings, on_settings)
        self.open_section("samsung", "adb")
        self.console.say(f"Syriatool {sryatool.__version__} — {tr('ready')}")

    def _header(self) -> QFrame:
        header = QFrame()
        header.setObjectName("Header")
        picture = QLabel()
        picture.setPixmap(logo())
        name = QLabel("Syriatool")
        name.setObjectName("AppName")
        self._ready = QLabel()
        self._ready.setObjectName("Ready")
        row = QHBoxLayout(header)
        row.setContentsMargins(14, 6, 14, 6)
        row.setSpacing(12)
        row.addWidget(picture)
        row.addWidget(name)
        row.addWidget(QLabel(f"–  {tr('app_subtitle')}"))
        row.addStretch()
        row.addWidget(self._ready)
        for page, picture in (("logs", "info"), ("settings", "gear")):
            button = QPushButton(icon(picture), tr(page))
            button.setObjectName("Quiet")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, n=page: self.goto(n))
            self._tab_group.addButton(button)
            self._tabs[page] = button
            row.addWidget(button)
        return header

    def _service_page(self, tools: QWidget, quick: QWidget) -> QWidget:
        """The chosen branch: how to connect the phone, then everything it offers."""
        page = QWidget()
        self._section_hint = QLabel()
        self._section_hint.setWordWrap(True)
        layout = QVBoxLayout(page)
        layout.addWidget(self._section_hint)
        # Hidden rows of buttons must not leave a gap.
        tools.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        for part, stretch in ((tools, 0), (quick, 1)):
            part.layout().setContentsMargins(0, 0, 0, 0)
            part.layout().setSpacing(8)
            layout.addWidget(part, stretch)
        return page

    def _row(self, style: str, buttons: dict, labels: dict[str, str], action,
             group: QButtonGroup | None = None) -> QHBoxLayout:
        """Tab buttons of which one is always chosen."""
        if group is None:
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
        if self._phones is None:
            self.connection.adb_button.clicked.connect(tools.read)
        else:
            self.connection.adb_button.clicked.connect(self.scan_adb)
            self.connection.phone_chosen.connect(
                lambda serial: self.engines.adb.select(serial or None))
            self._phones.found.connect(self._show_phones)
        self.connection.port_button.clicked.connect(self.scan_ports)
        self.connection.cancel_button.clicked.connect(self.stop)
        self._countdown.tick.connect(self.connection.progress.setValue)
        tools.ask.connect(self.console.ask)
        tools.advanced.connect(self.connection.progress.setValue)
        self.page("whatsapp").advanced.connect(self.connection.progress.setValue)
        for name in ("quick_service", "backup", "mtk_flash"):
            self.page(name).progress.valueChanged.connect(self.connection.progress.setValue)
        self.console.clear_button.clicked.connect(self._clear)
        if self._scan is not None:
            self._scan.found.connect(self._show_lines)
            self._scan.ports_found.connect(self._on_ports)
            self._scan.refresh_ports()

        if make_report is not None:
            self.page("logs").make_report = make_report
        if settings is not None:
            self.page("settings").show_settings(settings)
            self.connection.auto.setChecked(settings.auto_connect)
        if on_settings is not None:
            self.page("settings").changed.connect(on_settings)
        quick = self.page("quick_service")
        quick.files_wanted.connect(lambda: self.goto("settings"))
        self.page("settings").changed.connect(lambda _settings: quick.refresh())
        self.page("settings").changed.connect(
            lambda _settings: self.page("services").refresh())
        self.page("settings").changed.connect(lambda _settings: tools.refresh())
        self.connection.auto.toggled.connect(
            lambda on: self.page("settings").change(auto_connect=on))
        self.logbus.message.connect(
            lambda text: self.statusBar().showMessage(text.partition("\n")[0]))
        self.logbus.message.connect(self._on_message)
        self._show_ready()

    def page(self, page_name: str) -> QWidget:
        """Return the named page; raise KeyError if there is no such page."""
        return self._pages[page_name]

    def page_names(self) -> list[str]:
        """The pages that ``goto`` can show."""
        return list(self._stacked)

    def _busy(self) -> bool:
        return any(self.page(name).busy for name in _DEVICE_PAGES)

    @Slot(bool)
    def _on_busy(self, busy: bool) -> None:
        if busy:
            self.console.withdraw()
            self.connection.work.begin()
            self.connection.progress.setValue(0)
            self._countdown.start()
        else:
            self._countdown.stop()
        self.connection.cancel_button.setEnabled(busy)
        self.connection.adb_button.setEnabled(not busy)
        self.connection.phone_box.setEnabled(
            not busy and self.connection.phone_box.count() > 0)
        self.page("settings").set_device_busy(self._busy())
        self._show_ready()

    def _show_ready(self) -> None:
        self._ready.setText(f"● {tr('working' if self._busy() else 'ready')}")

    @Slot(str)
    def _on_message(self, message: str) -> None:
        """A job's lines go to the Connection box, and its outcome to the console too."""
        if message.startswith("✔"):
            self.console.say(message, "OK")
        elif message.startswith("✖") or has_code(message):
            self.console.say(message.replace(" | ", "\n"), "ERROR")
        # The Connection box sends its own reads there itself.
        if self._busy() and not self.connection.busy:
            self.connection.work.append(message)

    def _on_info(self, info) -> None:
        """Share what was read: the chip with the flash page, the model with mtk."""
        head = f"{tr('read_done')}: {info.model or info.chipset or '—'}"
        self.console.say("\n".join([head, *key_lines(info)]), "OK")
        section = section_of(info)
        if section is not None and self._branch() in BRANCHES[section]:
            self.choose(section, self._branch())
        if info.mode is DeviceMode.ADB:
            set_model = getattr(self.engines.mtk, "set_model", None)
            if set_model is not None:
                set_model(info.model)
        elif info.mode in MTK_MODES:
            self.page("mtk_flash").set_chip(info.extra.get("hwcode"))

    def handle_event(self, event) -> None:
        """Pass a monitor event to every page that follows the device."""
        key = (event.vid, event.pid)
        text = describe_event(event)
        if isinstance(event, Connected):
            self._usb[key] = event
            self.console.say(text, "OK")
            if self._scan is not None:
                self._scan.drivers(*key)
            place = place_for(event, self._section)
            if place is not None:
                self.choose(*place)
            # A MediaTek phone may be the same one, under the DA's ids.
            other = event.mode not in (*MTK_MODES, DeviceMode.UNKNOWN)
            if other and not self._busy():
                self.connection.work.reset()  # what it shows was another phone's
            follow = event.mode is DeviceMode.ADB
        else:
            before = self._usb.pop(key, None)
            self.console.say(text)
            follow = before is not None and before.mode is DeviceMode.ADB
            if self._scan is not None:
                self._scan.refresh_ports()
        if follow and self._phones is not None:
            self._retries = 0
            self.connection.show_phones([])  # until adb says which ones are here
            self._phones.start(False)
        self.console.withdraw()
        for name in _DEVICE_PAGES:
            self.page(name).on_event(event)

    @Slot(object)
    def _show_lines(self, lines) -> None:
        for working, text in lines:
            if not has_code(text):  # those reach the console through the log
                self.console.say(text, "OK" if working else "WARN")
            self.logbus.log(text)

    @Slot(object)
    def _on_ports(self, devices) -> None:
        """Fill the COM box and announce each MediaTek/SPD port the moment it shows."""
        self.connection.show_ports(devices)
        for device in self._ports.new_flash_ports(devices):
            where = com_port(device.name)
            name = f"{device.name} [{where}]" if where and where not in device.name else device.name
            text = f"{tr('port_detected')}: {name}"
            self.console.say(text, "OK")
            self.logbus.log(text)

    def watch_com_ports(self) -> None:
        """Poll Windows for COM ports often, so a brief preloader port is caught."""
        if self._scan is not None:
            self._scan.poll_ports()

    def scan_adb(self) -> None:
        """Scan ADB: list the phones in the box beside the button."""
        self.console.say(tr("scanning_adb"))
        self._retries = 0
        self._phones.start(True)

    @Slot(object, bool)
    def _show_phones(self, result, asked: bool) -> None:
        phones = [] if isinstance(result, str) else result
        self.connection.show_phones(phones)
        self.connection.phone_box.setEnabled(bool(phones) and not self._busy())
        ready = [phone for phone in phones if phone.ready]
        if asked:
            self._report_phones(result, phones, ready)
        here = any(event.mode is DeviceMode.ADB for event in self._usb.values())
        self._retry.stop()
        if len(ready) < max(1, len(phones)) and (phones or here) and self._retries < _LIST_TRIES:
            self._retries += 1
            self._retry.start()

    def _report_phones(self, result, phones, ready) -> None:
        # The serial numbers stay in the box: the log goes to the support report.
        if ready:
            names = ", ".join(phone.model or "?" for phone in ready)
            self.console.say(f"{tr('phones_found')} ({len(ready)}): {names}", "OK")
            return
        extra = {"status": "none"}
        if isinstance(result, str):
            extra = {"status": "error", "error": result}
        elif phones:
            state = phones[0].state
            extra = {"status": state if state == "unauthorized" else "offline"}
        for line in info_lines(DeviceInfo(DeviceMode.ADB, extra=extra),
                               self.connection.presence.mode):
            self.logbus.log(line)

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
            self.console.say(tr("no_port"), "ERROR")

    def stop(self) -> None:
        """Stop what is only waiting or reading; cutting a write or an erase could harm."""
        waiting = [self.page(name) for name in _DEVICE_PAGES if self.page(name).waiting]
        for page in waiting:
            page.cancel_wait()
        if not waiting:
            self.console.say(tr("cannot_stop"), "WARN")

    def _clear(self) -> None:
        if not self._busy():
            self.connection.work.reset()
            self.connection.progress.setValue(0)

    def places(self) -> list[tuple[str, str | None]]:
        """Every (section, branch) that ``open_section`` can show."""
        return [(section, branch) for section in SECTIONS
                for branch in BRANCHES[section] or (None,)]

    def _branch(self) -> str | None:
        """The open branch, or None in a section without phone operations."""
        branches = BRANCHES[self._section]
        if self._phone_branch in branches:
            return self._phone_branch
        return branches[0] if branches else None

    def _home(self) -> str:
        """The first page of the open section."""
        return "service" if BRANCHES[self._section] else self._section

    def open_section(self, section: str, branch: str | None = None) -> None:
        """The technician's own choice: go there, whatever page is open."""
        self.choose(section, branch)
        self.goto(self._home())

    def choose(self, section: str, branch: str | None = None) -> None:
        """Make this the place to work in; leave the settings, logs or a job on screen."""
        self._section = section
        if branch in BRANCH_NAMES:
            self._phone_branch = branch
        branch = self._branch()
        if branch in BRANCH_NAMES:
            self._phone_section = section
            self.branches[branch].setChecked(True)
        self.sections[section].setChecked(True)
        self.branch_row.setVisible(len(BRANCHES[section]) > 1)
        if branch is not None:
            self._section_hint.setText(tr(f"section_{branch}_hint"))
            self.page("device_info").show_section(branch)
            self.page("quick_service").choose(branch)
        tabs = TABS.get(branch, ())
        for name in _TAB_NAMES:
            self._tabs[name].setVisible(name in tabs)
        for name, engine in (("mtk_flash", self.engines.mtk),
                             ("fastboot_flash", getattr(self.engines, "fastboot", None))):
            self._tabs[name].setText(lock_mark(tr(name), bool(why_locked(engine))))
        fits = self.current_page_name() in (self._home(), *tabs, *_HEADER)
        if not fits and not self._busy():
            self.goto(self._home())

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
        if self.page("settings").importing:
            self.logbus.log(tr("importing"))
            event.ignore()
            return
        event.accept()

    def goto(self, page_name: str) -> None:
        """Show the named page; raise KeyError if there is no such page."""
        self._stack.setCurrentWidget(self._stacked[page_name])
        owner = next((branch for branch, tabs in TABS.items()
                      if page_name in tabs[1:]), None)
        if owner is not None and self._branch() != owner:
            self.choose(self._phone_section, owner)
        elif page_name in SECTIONS and self._section != page_name:
            self.choose(page_name)
        elif page_name == "service" and self._branch() is None:
            self.choose(self._phone_section)
        self._tab_group.setExclusive(False)  # a section's own page has no tab at all
        for name, button in self._tabs.items():
            button.setChecked(name == page_name)
        self._tab_group.setExclusive(True)

    def current_page_name(self) -> str:
        current = self._stack.currentWidget()
        return next(name for name, page in self._stacked.items() if page is current)
