"""Backup page: save partitions from the phone; it never writes to it."""

import os

from PySide6.QtCore import Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.backup_worker import BACKUP_DIR, BackupWorker, ListWorker
from sryatool.scatter.parser import is_protected
from sryatool.ui.present import (
    backup_result_lines,
    describe_event,
    is_backup_default,
    is_nv_identity,
    size_text,
)
from sryatool.ui.strings import tr
from sryatool.ui.workers import start_in_thread


class BackupPage(QWidget):
    """List the phone's own partitions, tick some and save them to a folder."""

    busy_changed = Signal(bool)

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self._platform = "mtk"
        self._partitions = []
        self._folder = BACKUP_DIR
        self._worker = None
        self._thread = None
        self._device_busy = False
        self.waiting = False  # listing, which waits for the phone; can be cancelled

        title = QLabel(tr("backup"))
        title.setObjectName("PageTitle")
        self.read_button = QPushButton()
        self.read_button.setObjectName("Primary")
        self.read_button.clicked.connect(self._toggle_read)
        self.status = QLabel(tr("backup_hint"))
        self.status.setWordWrap(True)
        self.list = QTableWidget(0, 3)
        self.list.setHorizontalHeaderLabels(
            [tr("col_name"), tr("col_size"), tr("col_start")])
        self.list.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.list.verticalHeader().hide()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list.itemChanged.connect(lambda _item: self._update_controls())
        self.all_button = QPushButton(tr("select_all"))
        self.all_button.clicked.connect(lambda: self._set_checks(lambda _name: True))
        self.default_button = QPushButton(tr("select_default"))
        self.default_button.clicked.connect(lambda: self._set_checks(is_backup_default))
        self.nv_button = QPushButton(tr("select_nv"))
        self.nv_button.clicked.connect(
            lambda: self._set_checks(lambda name: is_nv_identity(name, self._platform)))
        self.none_button = QPushButton(tr("select_none"))
        self.none_button.clicked.connect(lambda: self._set_checks(lambda _name: False))
        self.total = QLabel()
        self.folder_button = QPushButton(tr("pick_folder"))
        self.folder_button.clicked.connect(self._pick_folder)
        self.open_button = QPushButton(tr("open_folder"))
        self.open_button.clicked.connect(self._open_folder)
        self.folder_label = QLabel()
        self.folder_label.setWordWrap(True)
        self.backup_button = QPushButton(tr("backup_selected"))
        self.backup_button.setObjectName("Primary")
        self.backup_button.clicked.connect(self.start_backup)
        self.current = QLabel()
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.banner = QLabel()
        self.banner.setWordWrap(True)
        self._reset_banner()

        selection = QHBoxLayout()
        for widget in (self.all_button, self.default_button, self.nv_button, self.none_button):
            selection.addWidget(widget)
        selection.addStretch()
        selection.addWidget(self.total)
        folder = QHBoxLayout()
        folder.addWidget(self.folder_button)
        folder.addWidget(self.open_button)
        folder.addWidget(self.folder_label, 1)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.read_button)
        layout.addWidget(self.status)
        layout.addWidget(self.list, 2)
        layout.addLayout(selection)
        layout.addLayout(folder)
        layout.addWidget(self.backup_button)
        layout.addWidget(self.current)
        layout.addWidget(self.progress)
        layout.addWidget(self.log_view, 1)
        layout.addWidget(self.banner)
        self.set_folder(BACKUP_DIR)
        self._update_controls()

    def set_platform(self, platform: str) -> None:
        if self.busy or platform == self._platform:
            return
        self._platform = platform
        self._show_partitions([])
        self._reset_banner()
        self._update_controls()

    def _active_engine(self):
        return getattr(self.engines, self._platform, None)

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

    def set_folder(self, folder: str) -> None:
        self._folder = folder
        self.folder_label.setText(folder)

    def _pick_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("pick_folder"), self._folder)
        if folder:
            self.set_folder(folder)

    def _open_folder(self) -> None:
        try:
            os.makedirs(self._folder, exist_ok=True)
        except OSError as exc:
            self.logbus.log(f"{tr('backup_error')}: {exc}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(self._folder))

    def _toggle_read(self) -> None:
        if self.waiting:
            self.cancel_wait()
            return
        engine = self._active_engine()
        if self.busy or self._device_busy or engine is None:
            return
        # Another phone may be connected by now: never keep the old one's list.
        self._show_partitions([])
        self._reset_banner()
        self.log_view.clear()
        self.status.setText(tr("wait_hint"))
        self.waiting = True
        worker = ListWorker(engine)
        worker.finished.connect(self._on_list)
        self._start(worker)

    def cancel_wait(self) -> None:
        self.read_button.setEnabled(False)
        engine = self._active_engine()
        if engine is not None:
            engine.cancel_read()

    def start_backup(self) -> None:
        names = self.selected_names()
        engine = self._active_engine()
        if self.busy or self._device_busy or engine is None or not names:
            return
        self._reset_banner()
        self.log_view.clear()
        worker = BackupWorker(
            engine, self._partitions, names, self._folder,
            lock_manager=getattr(self.engines, "locks", None),
            report_store=getattr(self.engines, "report_store", None),
            platform=self._platform,
        )
        # Bound @Slot methods of widgets, so these are queued to the UI thread.
        worker.progress.connect(self._on_progress)
        worker.line.connect(self._on_line)
        worker.finished.connect(self._on_result)
        self._start(worker)

    def _start(self, worker) -> None:
        self._worker = worker
        self._thread = start_in_thread(worker, self, self._on_idle)
        self._update_controls()
        self.busy_changed.emit(True)

    def _show_partitions(self, partitions) -> None:
        self._partitions = []  # rows and partitions differ until the list is filled
        self.list.setRowCount(0)
        self.list.setRowCount(len(partitions))
        for row, part in enumerate(partitions):
            mark = f"  {tr('protected_mark')}" if is_protected(part.name, self._platform) else ""
            item = QTableWidgetItem(part.name + mark)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if is_backup_default(part.name)
                               else Qt.CheckState.Unchecked)
            self.list.setItem(row, 0, item)
            for column, text in ((1, size_text(part.size)), (2, f"0x{part.start:X}")):
                cell = QTableWidgetItem(text)
                cell.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.list.setItem(row, column, cell)
        self._partitions = list(partitions)
        self._update_controls()

    def _set_checks(self, wanted) -> None:
        for row, part in enumerate(self._partitions):
            self.list.item(row, 0).setCheckState(
                Qt.CheckState.Checked if wanted(part.name) else Qt.CheckState.Unchecked)
        self._update_controls()

    def _selected(self) -> list:
        return [part for row, part in enumerate(self._partitions)
                if self.list.item(row, 0).checkState() == Qt.CheckState.Checked]

    def selected_names(self) -> list[str]:
        return [part.name for part in self._selected()]

    def _update_controls(self) -> None:
        idle = not self.busy
        selected = self._selected()
        free = idle and not self._device_busy and self._active_engine() is not None
        self.read_button.setEnabled(self.waiting or free)
        self.read_button.setText(tr("cancel" if self.waiting else "read_partitions"))
        self.list.setEnabled(idle)
        for button in (self.all_button, self.default_button, self.nv_button, self.none_button):
            button.setEnabled(idle and bool(self._partitions))
        self.folder_button.setEnabled(idle)
        self.backup_button.setEnabled(free and bool(selected))
        self.total.setText(f"{tr('total_size')}: {size_text(sum(p.size for p in selected))}"
                           if selected else "")

    def _reset_banner(self) -> None:
        self.banner.setStyleSheet("")
        self.banner.setText(
            tr("flash_no_engine") if self._active_engine() is None else "")

    @Slot(object)
    def _on_list(self, result) -> None:
        self._show_partitions(result.partitions)
        self.status.setText(result.error or tr("backup_choose"))
        self.logbus.log(
            result.error or f"{tr('read_partitions')}: {len(result.partitions)}")

    @Slot(str, int)
    def _on_progress(self, name: str, pct: int) -> None:
        self.current.setText(name)
        self.progress.setValue(max(0, min(100, pct)))

    @Slot(str)
    def _on_line(self, message: str) -> None:
        self.log_view.appendPlainText(message)
        self.logbus.log(message)

    @Slot(object)
    def _on_result(self, result) -> None:
        color = "#2e7d32" if result.ok else "#c62828"
        self.banner.setStyleSheet(f"background: {color}; color: white; padding: 8px;")
        self.banner.setText("\n".join(backup_result_lines(result)))

    @Slot()
    def _on_idle(self) -> None:
        self._worker = self._thread = None
        self.waiting = False
        self.current.setText("")
        self.progress.setValue(0)
        self._update_controls()
        self.busy_changed.emit(False)
