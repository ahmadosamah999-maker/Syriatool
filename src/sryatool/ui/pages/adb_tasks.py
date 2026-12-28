"""ADB tasks: one button for each task in the technician's JSON file."""

from PySide6.QtCore import Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from sryatool.engines.adb_engine import AdbTask, ensure_tasks_file, load_tasks
from sryatool.ui.confirm import confirm
from sryatool.ui.present import describe_event, task_result_text
from sryatool.ui.strings import tr
from sryatool.ui.workers import TaskWorker, start_in_thread


class AdbTasksPage(QWidget):
    """Empty until ``load`` is given the tasks file."""

    busy_changed = Signal(bool)

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self.task_buttons: list[QPushButton] = []
        self._path = ""
        self._worker = None
        self._thread = None
        self._device_busy = False

        title = QLabel(tr("adb_tasks"))
        title.setObjectName("PageTitle")
        self.status = QLabel(tr("adb_tasks_hint"))
        self.status.setWordWrap(True)
        self.reload_button = QPushButton(tr("tasks_reload"))
        self.reload_button.clicked.connect(lambda: self.load(self._path))
        self.open_button = QPushButton(tr("tasks_open"))
        self.open_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self._path)))
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.banner = QLabel()
        self.banner.setWordWrap(True)

        files = QHBoxLayout()
        files.addWidget(self.reload_button)
        files.addWidget(self.open_button)
        files.addStretch()

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.status)
        layout.addWidget(self._scroll, 1)
        layout.addLayout(files)
        layout.addWidget(self.progress)
        layout.addWidget(self.log_view, 1)
        layout.addWidget(self.banner)
        self._show_tasks([])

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

    def load(self, path: str) -> None:
        """Show the tasks in ``path``, creating it with the defaults if missing."""
        self._path = path
        try:
            ensure_tasks_file(path)
            tasks = load_tasks(path)
        except (OSError, ValueError) as exc:
            tasks = []
            self.status.setText(f"{tr('tasks_error')}: {exc}")
            self.logbus.log(self.status.text())
        else:
            self.status.setText(tr("adb_tasks_hint"))
        self._show_tasks(tasks)

    def _show_tasks(self, tasks: list[AdbTask]) -> None:
        content = QWidget()
        rows = QVBoxLayout(content)
        self.task_buttons = []
        for task in tasks:
            button = QPushButton(task.name)
            button.clicked.connect(lambda _checked=False, t=task: self.start_task(t))
            description = QLabel(task.description)
            description.setTextFormat(Qt.TextFormat.PlainText)  # it comes from a file
            description.setWordWrap(True)
            row = QHBoxLayout()
            row.addWidget(button)
            row.addWidget(description, 1)
            rows.addLayout(row)
            self.task_buttons.append(button)
        rows.addStretch()
        self._scroll.setWidget(content)  # deletes the previous one
        self._update_controls()

    def _update_controls(self) -> None:
        for button in self.task_buttons:
            button.setEnabled(not self.busy and not self._device_busy)
        self.reload_button.setEnabled(not self.busy and bool(self._path))
        self.open_button.setEnabled(bool(self._path))

    def start_task(self, task: AdbTask) -> None:
        if self.busy or self._device_busy:
            return
        steps = "\n".join(f"adb {' '.join(command)}" for command in task.commands)
        if not confirm(self, tr("task_confirm_title"),
                       f"{tr('task_confirm')} {task.name}\n\n{steps}", tr("task_run")):
            return
        # The dialog ran an event loop, so another page may have the phone by now.
        if self.busy or self._device_busy:
            return
        self.log_view.clear()
        self.banner.setStyleSheet("")
        self.banner.setText("")
        self.progress.setValue(0)
        self._on_line(f"{tr('task_started')}: {task.name}")
        self._worker = TaskWorker(self.engines.adb, task)
        # Bound @Slot methods of widgets, so these are queued to the UI thread.
        self._worker.line.connect(self._on_line)
        self._worker.progress.connect(self.progress.setValue)
        self._worker.finished.connect(self._on_result)
        self._thread = start_in_thread(self._worker, self, self._on_idle)
        self._update_controls()
        self.busy_changed.emit(True)

    @Slot(str)
    def _on_line(self, message: str) -> None:
        self.log_view.appendPlainText(message)
        self.logbus.log(message)

    @Slot(object)
    def _on_result(self, result) -> None:
        color = "#2e7d32" if result.ok else "#c62828"
        self.banner.setStyleSheet(f"background: {color}; color: white; padding: 8px;")
        self.banner.setText(task_result_text(result))
        self._on_line(self.banner.text())

    @Slot()
    def _on_idle(self) -> None:
        self._worker = self._thread = None
        self._update_controls()
        self.busy_changed.emit(False)
