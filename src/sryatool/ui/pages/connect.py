"""Connection status page."""

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from sryatool.ui.present import DevicePresence, mode_text
from sryatool.ui.strings import tr


class ConnectPage(QWidget):
    """Show the mode of the connected phone."""

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self.presence = DevicePresence()

        title = QLabel(tr("connect"))
        title.setObjectName("PageTitle")
        self.status = QLabel()
        self.status.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.status)
        layout.addStretch()
        self._render()

    def on_event(self, event) -> None:
        if self.presence.update(event):
            self._render()

    def _render(self) -> None:
        mode = self.presence.mode
        self.status.setText(tr("connect_hint") if mode is None else mode_text(mode))
