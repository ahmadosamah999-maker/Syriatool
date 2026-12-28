"""Device information page."""

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from sryatool.ui.strings import tr


class DeviceInfoPage(QWidget):
    """Placeholder; engine calls are added when the engines are wired in."""

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus

        title = QLabel(tr("device_info"))
        hint = QLabel(tr("device_info_hint"))
        hint.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(hint)
        layout.addStretch()
