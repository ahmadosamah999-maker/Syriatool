"""Bootloop repair: erase the data partitions of a phone that hangs at its logo."""

from PySide6.QtCore import Signal, Slot
from PySide6.QtWidgets import (
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.wipe_worker import WipeWorker
from sryatool.engines.mtk_engine import SAFE_WIPE_PARTITIONS
from sryatool.ui.confirm import confirm
from sryatool.ui.present import describe_event, why_locked, wipe_result_lines
from sryatool.ui.strings import tr
from sryatool.ui.workers import start_in_thread


class MaintenancePage(QWidget):
    """Two fixed choices; there is no way to name any other partition."""

    busy_changed = Signal(bool)

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self._worker = None
        self._thread = None
        self._device_busy = False
        self.waiting = False  # nothing is erased yet; can be cancelled

        title = QLabel(tr("maintenance"))
        title.setObjectName("PageTitle")
        hint = QLabel(tr("maintenance_hint"))
        hint.setWordWrap(True)
        self.cache_only = QRadioButton(tr("wipe_cache"))
        self.cache_only.setChecked(True)  # the choice that loses nothing
        self.full_reset = QRadioButton(tr("wipe_all"))
        self.wipe_button = QPushButton(tr("wipe_start"))
        self.wipe_button.setObjectName("Danger")
        self.wipe_button.clicked.connect(self.start_wipe)
        self.cancel_button = QPushButton(tr("cancel"))
        self.cancel_button.clicked.connect(self.cancel_wait)
        self.cancel_button.hide()
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.banner = QLabel(why_locked(engines.mtk))
        self.banner.setWordWrap(True)

        layout = QVBoxLayout(self)
        for widget in (title, hint, self.cache_only, self.full_reset, self.wipe_button,
                       self.status, self.cancel_button, self.progress):
            layout.addWidget(widget)
        layout.addWidget(self.log_view, 1)
        layout.addWidget(self.banner)
        self._update_controls()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def set_device_busy(self, busy: bool) -> None:
        """Another page owns the device, so nothing here may talk to it."""
        self._device_busy = busy
        self._update_controls()

    def on_event(self, event) -> None:
        if self.busy:
            self.log_view.appendPlainText(describe_event(event))

    def names(self) -> list[str]:
        return list(SAFE_WIPE_PARTITIONS) if self.full_reset.isChecked() else ["cache"]

    def _update_controls(self) -> None:
        idle = not self.busy
        self.cache_only.setEnabled(idle)
        self.full_reset.setEnabled(idle)
        self.wipe_button.setEnabled(
            idle and not self._device_busy and not why_locked(self.engines.mtk))

    def start_wipe(self) -> None:
        if self.busy or self._device_busy or why_locked(self.engines.mtk):
            return
        names = self.names()
        text = f"{tr('wipe_confirm')}\n{', '.join(names)}"
        if "userdata" in names:
            text += f"\n\n{tr('wipe_confirm_data')}"
        if not confirm(self, tr("wipe_confirm_title"), text, tr("wipe_start")):
            return
        # The dialog ran an event loop, so another page may have the phone by now.
        if self.busy or self._device_busy:
            return
        self.log_view.clear()
        self.banner.setStyleSheet("")
        self.banner.setText("")
        self.status.setText(tr("wait_hint"))
        self._set_waiting(True)
        self._worker = WipeWorker(self.engines.mtk, names)
        # Bound @Slot methods of widgets, so these are queued to the UI thread.
        self._worker.progress.connect(self._on_progress)
        self._worker.line.connect(self._on_line)
        self._worker.finished.connect(self._on_result)
        self._thread = start_in_thread(self._worker, self, self._on_idle)
        self._update_controls()
        self.busy_changed.emit(True)

    def _set_waiting(self, waiting: bool) -> None:
        self.waiting = waiting
        self.cancel_button.setEnabled(waiting)
        self.cancel_button.setVisible(waiting)

    def cancel_wait(self) -> None:
        self.cancel_button.setEnabled(False)
        self.engines.mtk.cancel_read()  # does nothing once erasing has started

    @Slot(str, int)
    def _on_progress(self, name: str, pct: int) -> None:
        self._set_waiting(False)
        self.status.setText(f"{tr('wipe_started')}: {name}")
        self.progress.setValue(max(0, min(100, pct)))

    @Slot(str)
    def _on_line(self, message: str) -> None:
        self.log_view.appendPlainText(message)
        self.logbus.log(message)

    @Slot(object)
    def _on_result(self, result) -> None:
        color = "#2e7d32" if result.ok else "#c62828"
        self.banner.setStyleSheet(f"background: {color}; color: white; padding: 8px;")
        self.banner.setText("\n".join(wipe_result_lines(result)))

    @Slot()
    def _on_idle(self) -> None:
        self._worker = self._thread = None
        self._set_waiting(False)
        self.status.setText("")
        self.progress.setValue(0)
        self.cache_only.setChecked(True)  # a full reset is chosen for one phone only
        self._update_controls()
        self.busy_changed.emit(False)
