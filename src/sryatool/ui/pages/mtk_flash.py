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

from sryatool.core.backup_worker import BACKUP_DIR
from sryatool.core.flash_worker import FlashParams, FlashWorker
from sryatool.engines.mtk_engine import chip_problem
from sryatool.scatter.parser import is_protected, parse_platform, parse_scatter
from sryatool.ui.confirm import confirm
from sryatool.ui.present import (
    size_text,
    describe_event,
    is_selectable,
    result_lines,
    why_locked,
)
from sryatool.ui.strings import tr
from sryatool.ui.workers import start_in_thread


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
        self._device_busy = False
        self._platform: str | None = None  # the chip the loaded firmware is for
        self._chip: str | None = None  # hw code of the connected phone, if it was read
        self.waiting = False  # nothing is written yet; can be cancelled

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
        self.backup = QCheckBox(f"{tr('backup_first')} ({BACKUP_DIR})")
        self.backup.setChecked(True)
        self.preflight_label = QLabel(tr("preflight_idle"))
        self.preflight_label.setObjectName("PreflightCard")
        self.preflight_label.setWordWrap(True)
        self.flash_button = QPushButton(tr("flash_selected"))
        self.flash_button.setObjectName("Danger")
        self.flash_button.clicked.connect(self._confirm_and_start_flash)
        self.cancel_button = QPushButton(tr("cancel"))
        self.cancel_button.clicked.connect(self.cancel_wait)
        self.cancel_button.hide()
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.current = QLabel()
        self.current.setWordWrap(True)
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
        title = QLabel(tr("mtk_flash"))
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        layout.addWidget(self.pick_button)
        layout.addWidget(self.path_label)
        layout.addWidget(self.list, 2)
        layout.addLayout(selection)
        layout.addWidget(self.backup)
        layout.addWidget(self.preflight_label)
        layout.addWidget(self.flash_button)
        layout.addWidget(self.current)
        layout.addWidget(self.cancel_button)
        layout.addWidget(self.progress)
        layout.addWidget(self.log_view, 1)
        layout.addWidget(self.banner)
        self._update_controls()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def set_device_busy(self, busy: bool) -> None:
        """Don't start a flash while another page uses the device."""
        self._device_busy = busy
        self._update_controls()

    def on_event(self, event) -> None:
        if self.busy:
            self.log_view.appendPlainText(describe_event(event))

    def _reset_banner(self) -> None:
        self.banner.setStyleSheet("")
        self.banner.setText(why_locked(self.engines.mtk))
        problem = self._firmware_problem()
        if problem:
            self.banner.setStyleSheet("background: #c62828; color: white; padding: 8px;")
            self.banner.setText(problem)

    def _firmware_problem(self) -> str | None:
        """What is already known to forbid this flash; the engine checks again itself."""
        if not self._partitions:
            return None
        if self._platform is None:
            return tr("platform_missing")
        return chip_problem(self._platform, self._chip) if self._chip else None

    def set_chip(self, hw_code: str | None) -> None:
        """The chip of the phone that was just read, or None once it is unplugged."""
        self._chip = hw_code
        if not self.busy:
            self._reset_banner()
            self._update_controls()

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
        self._platform = None
        self._reset_banner()
        self.progress.setValue(0)
        try:
            with open(path, encoding="utf-8-sig") as handle:
                text = handle.read()
            partitions, platform = parse_scatter(text), parse_platform(text)
        except (OSError, ValueError) as exc:
            self.path_label.setText(f"{tr('scatter_error')}: {exc}")
            self.logbus.log(self.path_label.text())
            self._update_controls()
            return

        self._partitions = partitions
        self._platform = platform
        self._firmware_dir = os.path.dirname(os.path.abspath(path))
        self.path_label.setText(f"{path}\n{tr('firmware_platform')}: {platform or '—'}")
        self._reset_banner()
        for part in partitions:
            item = QListWidgetItem(_label(part))
            item.setCheckState(Qt.CheckState.Checked if is_selectable(part)
                               else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        self._apply_guard()

    def select_all(self) -> None:
        self._set_checks(is_selectable)

    def select_none(self) -> None:
        self._set_checks(lambda _part: False)

    def _set_checks(self, wanted) -> None:
        for row, part in enumerate(self._partitions):
            self.list.item(row).setCheckState(
                Qt.CheckState.Checked if wanted(part) else Qt.CheckState.Unchecked)
        self._update_controls()

    def _apply_guard(self) -> None:
        """Enable what may be ticked, and untick everything else."""
        for row, part in enumerate(self._partitions):
            item = self.list.item(row)
            if is_selectable(part):
                item.setFlags(Qt.ItemFlag.ItemIsEnabled
                              | Qt.ItemFlag.ItemIsUserCheckable)
            else:
                item.setCheckState(Qt.CheckState.Unchecked)
                item.setFlags(Qt.ItemFlag.ItemIsUserCheckable)  # greyed out
        self._update_controls()

    def selected_names(self) -> list[str]:
        return [
            part.name for row, part in enumerate(self._partitions)
            if self.list.item(row).checkState() == Qt.CheckState.Checked
            and is_selectable(part)
        ]

    def _update_controls(self) -> None:
        idle = not self.busy
        for widget in (self.pick_button, self.list, self.all_button,
                       self.none_button, self.backup):
            widget.setEnabled(idle)
        selected = self.selected_names()
        self.flash_button.setEnabled(
            idle and not self._device_busy and not why_locked(self.engines.mtk)
            and not self._firmware_problem()
            and bool(selected))
        self._refresh_preflight(selected)

    def _refresh_preflight(self, selected: list[str]) -> None:
        if not self._partitions:
            self.preflight_label.setText(tr("preflight_idle"))
            return
        sel_parts = [p for p in self._partitions if p.name in selected]
        prot = [p.name for p in self._partitions if is_protected(p.name, "mtk")]
        total_sz = size_text(sum(p.size for p in sel_parts))
        bkp = tr("preflight_backup_on" if self.backup.isChecked() else "preflight_backup_off")
        self.preflight_label.setText(
            f"{tr('preflight_summary')}: {len(sel_parts)} ({total_sz})  |  "
            f"{tr('preflight_protected')}: {len(prot)}  |  {bkp}"
        )

    def _confirm_and_start_flash(self) -> None:
        names = self.selected_names()
        if self.busy or self._device_busy or why_locked(self.engines.mtk) or not names:
            return
        if self._firmware_problem():
            return
        prot = [p.name for p in self._partitions if is_protected(p.name, "mtk")]
        total_sz = size_text(sum(p.size for p in self._partitions if p.name in names))
        preview = ", ".join(names[:10]) + (f" (+{len(names) - 10})" if len(names) > 10 else "")
        body = (
            f"{tr('flash_confirm_intro')}\n"
            f"• {tr('firmware_platform')}: {self._platform or '—'}\n"
            f"• {tr('preflight_summary')}: {len(names)} ({total_sz}) -> {preview}\n"
            f"• {tr('preflight_protected')}: {', '.join(prot[:6]) or '—'}\n"
            f"• {tr('preflight_verify_note')}"
        )
        if not confirm(self, tr("flash_confirm_title"), body, tr("flash_selected")):
            return
        self.start_flash()

    def start_flash(self) -> None:
        names = self.selected_names()
        if self.busy or self._device_busy or why_locked(self.engines.mtk) or not names:
            return
        if self._firmware_problem():
            return
        params = FlashParams(
            partitions=list(self._partitions),
            selected_names=names,
            firmware_dir=self._firmware_dir,
            platform=self._platform,
            backup_dir=BACKUP_DIR if self.backup.isChecked() else None,
            lock_manager=getattr(self.engines, "locks", None),
            report_store=getattr(self.engines, "report_store", None),
        )
        self._result = None
        self._reset_banner()
        self.log_view.clear()
        self.progress.setValue(0)
        self.current.setText(tr("wait_hint"))
        self._set_waiting(True)

        self._worker = FlashWorker(self.engines.mtk, params)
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
        self.engines.mtk.cancel_read()  # does nothing once the phone was checked

    @Slot(str, int)
    def _on_progress(self, name: str, pct: int) -> None:
        self._set_waiting(False)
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
        self._set_waiting(False)
        result = self._result
        if result is not None:
            color = "#2e7d32" if result.ok else "#c62828"
            self.banner.setStyleSheet(
                f"background: {color}; color: white; padding: 8px;")
            self.banner.setText("\n".join(result_lines(result)))
        self.current.setText("")
        self.progress.setValue(0)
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
