"""Live log page."""

from datetime import datetime

from PySide6.QtWidgets import (
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from sryatool.ui.save import save_text_as
from sryatool.ui.strings import tr


class LogsPage(QWidget):
    """Show every line sent through the log bus."""

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        # Text to save for support; by default just what this page shows.
        self.make_report = lambda: self.view.toPlainText()

        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(5000)  # bounds memory in long sessions

        self.save_button = QPushButton(tr("save_support"))
        self.save_button.clicked.connect(self._save)
        hint = QLabel(tr("support_hint"))
        hint.setWordWrap(True)

        layout = QVBoxLayout(self)
        title = QLabel(tr("logs"))
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        layout.addWidget(self.view)
        layout.addWidget(hint)
        layout.addWidget(self.save_button)

        # A Qt slot, so lines logged from worker threads are queued to the UI thread.
        logbus.message.connect(self.view.appendPlainText)

    def _save(self) -> None:
        name = f"Syriatool-support-{datetime.now():%Y%m%d-%H%M}.txt"
        save_text_as(self, tr("save_support"), name, self.make_report(),
                     self.logbus.log)
