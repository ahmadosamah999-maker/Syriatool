"""What the pages that run maintenance tasks share: start, watch and stop one."""

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QInputDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QWidget,
)

from sryatool.core.maintenance_profiles import Profile
from sryatool.core.maintenance_service import MaintenanceService
from sryatool.ui.confirm import confirm
from sryatool.ui.present import describe_event
from sryatool.ui.strings import tr
from sryatool.ui.workers import MaintenanceWorker, start_in_thread


class TaskPage(QWidget):
    """Runs one ``Profile`` at a time off the UI thread, logging every line.

    A subclass lays out the widgets made here and has ``_update_controls``.
    """

    busy_changed = Signal(bool)

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.service = MaintenanceService(engines)
        self.logbus = logbus
        self._worker = None
        self._thread = None
        self._erasing = False
        self._device_busy = False
        self.waiting = False  # the task can be stopped; an erase only while it waits

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.cancel_button = QPushButton(tr("cancel"))
        self.cancel_button.clicked.connect(self.cancel_wait)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.log_view.setMaximumHeight(110)  # the rest is for the tasks
        self.banner = QLabel()
        self.banner.setTextFormat(Qt.TextFormat.PlainText)
        self.banner.setWordWrap(True)
        self.status.hide()  # both only take room while they say something
        self.banner.hide()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def set_device_busy(self, busy: bool) -> None:
        """Another page owns the device, so nothing here may talk to it."""
        self._device_busy = busy
        self._update_controls()

    def on_event(self, event) -> None:
        self.service.on_event(event)
        if self.busy:
            self.log_view.appendPlainText(describe_event(event))

    def _update_controls(self) -> None:
        raise NotImplementedError

    def start(self, profile: Profile) -> None:
        if self.busy or self._device_busy or self.service.why_locked(
                profile.platform, profile.action_type):
            return
        value = ""
        if profile.requires_input:
            value, accepted = QInputDialog.getText(
                self, profile.label, *(
                    (tr("task_text"), QLineEdit.EchoMode.Normal) if profile.platform == "adb"
                    else (tr("task_input"), QLineEdit.EchoMode.Password)))
            value = value.strip()
            if not accepted or not value:
                return
        if profile.action_type == "erase":
            names = profile.target_partitions
            text = f"{tr('wipe_confirm')}\n{', '.join(names)}"
            if "userdata" in names:
                text += f"\n\n{tr('wipe_confirm_data')}"
            if not confirm(self, tr("wipe_confirm_title"), text, tr("wipe_start")):
                return
        # The dialogs ran an event loop, so another page may have the phone by now.
        if self.busy or self._device_busy:
            return
        self.log_view.clear()
        self.banner.setStyleSheet("")
        self.banner.setText("")
        self.banner.hide()
        self.progress.setValue(0)
        self._on_line(f"{tr('task_started')}: {profile.label}")
        self._worker = MaintenanceWorker(self.service, profile, value)
        # Bound @Slot methods of widgets, so these are queued to the UI thread.
        self._worker.line.connect(self._on_line)
        self._worker.progress.connect(self.progress.setValue)
        self._worker.phase.connect(self._on_phase)
        self._worker.finished.connect(self._on_result)
        self._erasing = profile.action_type == "erase"
        self._set_waiting(True)
        self.status.setText({"mtk": tr("wait_hint"), "spd": tr("spd_wait")}.get(
            profile.platform, f"{tr('waiting_device')}…"))
        self.status.show()
        self._thread = start_in_thread(self._worker, self, self._on_idle)
        self._update_controls()
        self.busy_changed.emit(True)

    def _set_waiting(self, waiting: bool) -> None:
        self.waiting = waiting
        self._show_can_stop(waiting)

    def _show_can_stop(self, can_stop: bool) -> None:
        self.cancel_button.setVisible(can_stop)

    def cancel_wait(self) -> None:
        if self._worker is not None:
            self._worker.cancel()  # does nothing once the phone is being erased

    @Slot(str)
    def _on_phase(self, phase: str) -> None:
        if phase == "running":
            self._set_waiting(not self._erasing)
            self.status.setText(tr("busy_close" if self._erasing else "running_can_stop"))

    @Slot(str)
    def _on_line(self, message: str) -> None:
        self.log_view.appendPlainText(message)
        self.logbus.log(message)

    @Slot(object)
    def _on_result(self, result) -> None:
        color = "#2e7d32" if result.ok else "#c62828"
        self.banner.setStyleSheet(f"background: {color}; color: white; padding: 8px;")
        self.banner.setText("\n".join(result.lines))
        self.banner.show()

    @Slot()
    def _on_idle(self) -> None:
        self._worker = self._thread = None
        self._set_waiting(False)
        self.status.hide()
        self._update_controls()
        self.busy_changed.emit(False)
