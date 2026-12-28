"""Main window: right-to-left sidebar, stacked pages and a status strip."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from sryatool.ui.pages.connect import ConnectPage
from sryatool.ui.pages.device_info import DeviceInfoPage
from sryatool.ui.pages.logs import LogsPage
from sryatool.ui.pages.mtk_flash import MtkFlashPage
from sryatool.ui.strings import tr

_PAGES = {
    "connect": ConnectPage,
    "device_info": DeviceInfoPage,
    "mtk_flash": MtkFlashPage,
    "logs": LogsPage,
}


class MainWindow(QMainWindow):
    """Application shell; everything it needs is passed in."""

    def __init__(self, engines, monitor, logbus):
        super().__init__()
        self.engines = engines
        self.monitor = monitor
        self.logbus = logbus

        self.setWindowTitle("SryaTool")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.resize(900, 600)

        self._stack = QStackedWidget()
        self._pages: dict[str, QWidget] = {}
        self._buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)

        sidebar = QVBoxLayout()
        for name, page_class in _PAGES.items():
            page = page_class(engines, logbus)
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
        layout.addLayout(sidebar)  # added first, so it sits on the right in RTL
        layout.addWidget(self._stack, 1)
        self.setCentralWidget(central)

        logbus.message.connect(self.statusBar().showMessage)
        self.goto("connect")

    def goto(self, page_name: str) -> None:
        """Show the named page; raise KeyError if there is no such page."""
        self._stack.setCurrentWidget(self._pages[page_name])
        self._buttons[page_name].setChecked(True)

    def current_page_name(self) -> str:
        current = self._stack.currentWidget()
        return next(name for name, page in self._pages.items() if page is current)
