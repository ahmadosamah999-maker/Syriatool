"""Live log page."""

from PySide6.QtWidgets import QLabel, QPlainTextEdit, QVBoxLayout, QWidget

from sryatool.ui.strings import tr


class LogsPage(QWidget):
    """Show every line sent through the log bus."""

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus

        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(5000)  # bounds memory in long sessions

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("logs")))
        layout.addWidget(self.view)

        # A Qt slot, so lines logged from worker threads are queued to the UI thread.
        logbus.message.connect(self.view.appendPlainText)
