"""Main window: right-to-left sidebar, stacked pages and a status strip."""

from itertools import permutations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.types import DeviceMode
from sryatool.ui.pages.adb_tasks import AdbTasksPage
from sryatool.ui.pages.backup import BackupPage
from sryatool.ui.pages.connect import ConnectPage
from sryatool.ui.pages.device_info import DeviceInfoPage
from sryatool.ui.pages.logs import LogsPage
from sryatool.ui.pages.maintenance import MaintenancePage
from sryatool.ui.pages.mtk_flash import MtkFlashPage
from sryatool.ui.pages.settings import SettingsPage
from sryatool.ui.pages.system_maintenance import SystemMaintenancePage
from sryatool.ui.strings import is_rtl, tr

_PAGES = {
    "connect": ConnectPage,
    "device_info": DeviceInfoPage,
    "adb_tasks": AdbTasksPage,
    "backup": BackupPage,
    "maintenance": MaintenancePage,
    "system_maintenance": SystemMaintenancePage,
    "mtk_flash": MtkFlashPage,
    "logs": LogsPage,
    "settings": SettingsPage,
}
# The ones that drive the phone.
_DEVICE_PAGES = ("connect", "device_info", "adb_tasks", "backup", "maintenance",
                 "system_maintenance", "mtk_flash")


class MainWindow(QMainWindow):
    """Application shell; everything it needs is passed in."""

    def __init__(self, engines, monitor, logbus, make_report=None,
                 settings=None, on_settings=None):
        super().__init__()
        self.engines = engines
        self.monitor = monitor
        self.logbus = logbus

        self.setWindowTitle("SryaTool")
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight)
        self.resize(900, 600)

        self._stack = QStackedWidget()
        self._pages: dict[str, QWidget] = {}
        self._buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)

        sidebar_frame = QFrame()
        sidebar_frame.setObjectName("Sidebar")
        sidebar = QVBoxLayout(sidebar_frame)
        sidebar.setContentsMargins(0, 8, 0, 8)
        sidebar.setSpacing(2)
        for name, page_class in _PAGES.items():
            page = page_class(engines, logbus)
            if page.layout() is not None:
                page.layout().setContentsMargins(22, 18, 22, 18)
                page.layout().setSpacing(10)
            self._pages[name] = page
            self._stack.addWidget(page)

            button = QPushButton(tr(name))
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, n=name: self.goto(n))
            group.addButton(button)
            sidebar.addWidget(button)
            self._buttons[name] = button
        sidebar.addStretch()

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(sidebar_frame)  # added first, so it sits on the right in RTL
        layout.addWidget(self._stack, 1)
        self.setCentralWidget(central)

        # The device is shared: while one page uses it, the others are locked.
        for name, other in permutations(_DEVICE_PAGES, 2):
            self.page(name).busy_changed.connect(self.page(other).set_device_busy)
        for name in ("connect", "device_info"):
            self.page(name).info_read.connect(self._on_info)
        self.page("connect").unplugged.connect(lambda: self.page("mtk_flash").set_chip(None))

        if make_report is not None:
            self.page("logs").make_report = make_report
        if settings is not None:
            self.page("settings").show_settings(settings)
            self.page("connect").auto.setChecked(settings.auto_connect)
        if on_settings is not None:
            self.page("settings").changed.connect(on_settings)
        self.page("connect").auto.toggled.connect(
            lambda on: self.page("settings").change(auto_connect=on))

        logbus.message.connect(self.statusBar().showMessage)
        self.goto("connect")

    def page(self, page_name: str) -> QWidget:
        """Return the named page; raise KeyError if there is no such page."""
        return self._pages[page_name]

    def page_names(self) -> list[str]:
        return list(self._pages)

    def _on_info(self, info) -> None:
        """Share what was read: the chip with the flash page, the model with mtk."""
        if info.mode is DeviceMode.ADB:
            set_model = getattr(self.engines.mtk, "set_model", None)
            if set_model is not None:
                set_model(info.model)
        else:
            self.page("mtk_flash").set_chip(info.extra.get("hwcode"))

    def handle_event(self, event) -> None:
        """Pass a monitor event to every page that follows the device."""
        for name in _DEVICE_PAGES:
            self.page(name).on_event(event)

    def closeEvent(self, event) -> None:
        for name in ("connect", "device_info", "backup", "maintenance",
                     "system_maintenance", "mtk_flash"):
            page = self.page(name)
            if page.waiting:  # nothing is at risk: stop waiting, then close
                page.busy_changed.connect(lambda _busy: QTimer.singleShot(0, self.close))
                page.cancel_wait()
                event.ignore()
                return
        # Quitting mid-operation would kill the thread while it drives the phone.
        if any(self.page(name).busy for name in _DEVICE_PAGES):
            self.logbus.log(tr("busy_close"))
            event.ignore()
            return
        event.accept()

    def goto(self, page_name: str) -> None:
        """Show the named page; raise KeyError if there is no such page."""
        self._stack.setCurrentWidget(self._pages[page_name])
        self._buttons[page_name].setChecked(True)

    def current_page_name(self) -> str:
        current = self._stack.currentWidget()
        return next(name for name, page in self._pages.items() if page is current)
