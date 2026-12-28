"""MediaTek flashing page."""

import os

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.flash_worker import FlashParams, FlashWorker
from sryatool.scatter.parser import is_protected, parse_scatter
from sryatool.ui.present import describe_event, is_default_selected, is_selectable
from sryatool.ui.strings import tr
from sryatool.ui.workers import start_in_thread

BACKUP_DIR = os.path.join(os.path.expanduser("~"), "SryaTool", "backups")


class MtkFlashPage(QWidget):
    """Pick a scatter file, tick partitions and flash them on a worker thread."""

    busy_changed = Signal(bool)

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self._partitions = []
        self._firmware_dir = ""
        self._worker = None
        self._thread = None
        self._result = None
        self._info_busy = False

        self.pick_button = QPushButton(tr("pick_scatter"))
        self.pick_button.clicked.connect(self._pick_scatter)
        self.path_label = QLabel(tr("mtk_flash_hint"))
        self.path_label.setWordWrap(True)
        self.list = QListWidget()
        self.list.itemChanged.connect(lambda _item: self._update_controls())
        self.all_button = QPushButton(tr("select_all"))
        self.all_button.clicked.connect(self.select_all)
        self.none_button = QPushButton(tr("select_none"))
        self.none_button.clicked.connect(self.select_none)
        self.dead_boot = QCheckBox(tr("dead_boot"))
        self.dead_boot.toggled.connect(lambda _on: self._apply_guard())
        self.backup = QCheckBox(f"{tr('backup_first')} ({BACKUP_DIR})")
        self.backup.setChecked(True)
        self.flash_button = QPushButton(tr("flash_selected"))
        self.flash_button.clicked.connect(self.start_flash)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.current = QLabel()
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.banner = QLabel()
        self.banner.setWordWrap(True)
        self._reset_banner()

        selection = QHBoxLayout()
        selection.addWidget(self.all_button)
        selection.addWidget(self.none_button)
        selection.addStretch()

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("mtk_flash")))
        layout.addWidget(self.pick_button)
        layout.addWidget(self.path_label)
        layout.addWidget(self.list, 2)
        layout.addLayout(selection)
        layout.addWidget(self.dead_boot)
        layout.addWidget(self.backup)
        layout.addWidget(self.flash_button)
        layout.addWidget(self.current)
        layout.addWidget(self.progress)
        layout.addWidget(self.log_view, 1)
        layout.addWidget(self.banner)
        self._update_controls()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def set_info_busy(self, reading: bool) -> None:
        """Don't start a flash while the device is being read."""
        self._info_busy = reading
        self._update_controls()

    def on_event(self, event) -> None:
        if self.busy:
            self.log_view.appendPlainText(describe_event(event))

    def _reset_banner(self) -> None:
        self.banner.setStyleSheet("")
        self.banner.setText(
            tr("flash_no_engine") if self.engines.mtk is None else "")

    def _pick_scatter(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, tr("pick_scatter"), self._firmware_dir,
            "Scatter (*.txt);;All files (*)")
        if path:
            self.load_scatter(path)

    def load_scatter(self, path: str) -> None:
        """Show the partitions of the scatter at ``path``; its folder has the images."""
        self.list.clear()
        self._partitions = []
        self._reset_banner()
        self.progress.setValue(0)
        self.dead_boot.setChecked(False)  # opted into for one firmware only
        try:
            with open(path, encoding="utf-8-sig") as handle:
                partitions = parse_scatter(handle.read())
        except (OSError, ValueError) as exc:
            self.path_label.setText(f"{tr('scatter_error')}: {exc}")
            self.logbus.log(self.path_label.text())
            self._update_controls()
            return

        self._partitions = partitions
        self._firmware_dir = os.path.dirname(os.path.abspath(path))
        self.path_label.setText(path)
        for part in partitions:
            item = QListWidgetItem(_label(part))
            item.setCheckState(Qt.CheckState.Checked if is_default_selected(part)
                               else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        self._apply_guard()

    def select_all(self) -> None:
        self._set_checks(is_default_selected)

    def select_none(self) -> None:
        self._set_checks(lambda _part: False)

    def _set_checks(self, wanted) -> None:
        for row, part in enumerate(self._partitions):
            self.list.item(row).setCheckState(
                Qt.CheckState.Checked if wanted(part) else Qt.CheckState.Unchecked)
        self._update_controls()

    def _apply_guard(self) -> None:
        """Enable what may be ticked, and untick everything else."""
        dead_boot = self.dead_boot.isChecked()
        for row, part in enumerate(self._partitions):
            item = self.list.item(row)
            if is_selectable(part, dead_boot):
                item.setFlags(Qt.ItemFlag.ItemIsEnabled
                              | Qt.ItemFlag.ItemIsUserCheckable)
            else:
                item.setCheckState(Qt.CheckState.Unchecked)
                item.setFlags(Qt.ItemFlag.ItemIsUserCheckable)  # greyed out
        self._update_controls()

    def selected_names(self) -> list[str]:
        dead_boot = self.dead_boot.isChecked()
        return [
            part.name for row, part in enumerate(self._partitions)
            if self.list.item(row).checkState() == Qt.CheckState.Checked
            and is_selectable(part, dead_boot)
        ]

    def _update_controls(self) -> None:
        idle = not self.busy
        for widget in (self.pick_button, self.list, self.all_button,
                       self.none_button, self.dead_boot, self.backup):
            widget.setEnabled(idle)
        self.flash_button.setEnabled(
            idle and not self._info_busy and self.engines.mtk is not None
            and bool(self.selected_names()))

    def start_flash(self) -> None:
        names = self.selected_names()
        if self.busy or self._info_busy or self.engines.mtk is None or not names:
            return
        params = FlashParams(
            partitions=list(self._partitions),
            selected_names=names,
            firmware_dir=self._firmware_dir,
            allow_protected=self.dead_boot.isChecked(),
            backup_dir=BACKUP_DIR if self.backup.isChecked() else None,
        )
        self._result = None
        self._reset_banner()
        self.log_view.clear()
        self.progress.setValue(0)

        self._worker = FlashWorker(self.engines.mtk, params)
        # Bound @Slot methods of widgets, so these are queued to the UI thread.
        self._worker.progress.connect(self._on_progress)
        self._worker.line.connect(self._on_line)
        self._worker.finished.connect(self._on_result)
        self._thread = start_in_thread(self._worker, self, self._on_idle)
        self._update_controls()
        self.busy_changed.emit(True)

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
        self._result = result

    @Slot()
    def _on_idle(self) -> None:
        self._worker = self._thread = None
        result = self._result
        if result is not None:
            text = [tr("flash_ok") if result.ok
                    else f"{tr('flash_failed')}: {result.error}"]
            if result.written:
                text.append(f"{tr('flash_written')}: {', '.join(result.written)}")
            if result.skipped:
                text.append(f"{tr('flash_skipped')}: {', '.join(result.skipped)}")
            color = "#2e7d32" if result.ok else "#c62828"
            self.banner.setStyleSheet(
                f"background: {color}; color: white; padding: 8px;")
            self.banner.setText("\n".join(text))
        self.current.setText("")
        self.progress.setValue(0)
        self.dead_boot.setChecked(False)  # the opt-in covers one flash only
        self._update_controls()
        self.busy_changed.emit(False)


def _label(part) -> str:
    marks = []
    if is_protected(part.name):
        marks.append(tr("protected_mark"))
    if not part.is_download:
        marks.append(tr("not_download_mark"))
    elif not part.file_name:
        marks.append(tr("no_image_mark"))
    details = part.file_name or ""
    return "  ".join([part.name, details, *marks]).strip()
