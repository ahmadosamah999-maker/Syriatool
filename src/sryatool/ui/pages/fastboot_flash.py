"""Fastboot branch: write one official image to one partition."""

import os

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from sryatool.engines.fastboot_engine import FLASHABLE
from sryatool.ui.confirm import confirm
from sryatool.ui.present import task_result_text, why_locked
from sryatool.ui.strings import tr
from sryatool.ui.workers import JobWorker, start_in_thread


class FastbootFlashPage(QWidget):
    """The engine checks the lock, the partition and the image again itself."""

    busy_changed = Signal(bool)
    waiting = False  # a write is never cut, so there is nothing to cancel

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self._worker = None
        self._thread = None
        self._device_busy = False
        self._image = ""

        title = QLabel(tr("fastboot_flash_title"))
        title.setObjectName("PageTitle")
        hint = QLabel(tr("fastboot_flash_hint"))
        hint.setWordWrap(True)
        self.partition = QComboBox()
        self.partition.addItems(FLASHABLE)
        self.partition.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.pick_button = QPushButton(tr("pick_image"))
        self.pick_button.clicked.connect(self._pick)
        self.path_label = QLabel(tr("no_image_picked"))
        self.path_label.setWordWrap(True)
        self.flash_button = QPushButton(tr("fastboot_flash_go"))
        self.flash_button.setObjectName("Danger")
        self.flash_button.clicked.connect(self.start_flash)
        self.banner = QLabel()
        self.banner.setTextFormat(Qt.TextFormat.PlainText)
        self.banner.setWordWrap(True)

        choice = QHBoxLayout()
        choice.addWidget(QLabel(f"{tr('fastboot_partition')}:"))
        choice.addWidget(self.partition, 1)
        choice.addWidget(self.pick_button, 1)
        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(hint)
        layout.addLayout(choice)
        layout.addWidget(self.path_label)
        layout.addWidget(self.flash_button)
        layout.addWidget(self.banner)
        layout.addStretch()
        self._reset_banner()
        self._update_controls()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def set_device_busy(self, busy: bool) -> None:
        """Another page owns the device, so nothing here may talk to it."""
        self._device_busy = busy
        self._update_controls()

    def on_event(self, event) -> None:
        """The window forwards USB events; this page keeps no per-phone state."""

    def _pick(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, tr("pick_image"), os.path.dirname(self._image),
            f"{tr('image_filter')};;All files (*)")
        if path:
            self.set_image(path)

    def set_image(self, path: str) -> None:
        self._image = path
        self.path_label.setText(path)
        self._reset_banner()
        self._update_controls()

    def _locked(self) -> str:
        engine = getattr(self.engines, "fastboot", None)
        return tr("engine_missing") if engine is None else why_locked(engine)

    def _reset_banner(self) -> None:
        self.banner.setStyleSheet("")
        self.banner.setText(self._locked())

    def _update_controls(self) -> None:
        idle = not self.busy
        self.partition.setEnabled(idle)
        self.pick_button.setEnabled(idle)
        self.flash_button.setEnabled(
            idle and not self._device_busy and not self._locked() and bool(self._image))

    def start_flash(self) -> None:
        if self.busy or self._device_busy or self._locked() or not self._image:
            return
        partition, image = self.partition.currentText(), self._image
        text = (f"{tr('fastboot_confirm')}\n\n{tr('fastboot_partition')}: {partition}\n"
                f"{os.path.basename(image)}")
        if not confirm(self, tr("fastboot_flash_title"), text, tr("fastboot_flash_go")):
            return
        # The dialog ran an event loop, so another page may have the phone by now.
        if self.busy or self._device_busy:
            return
        engine = self.engines.fastboot
        self._worker = JobWorker(lambda line: engine.flash(partition, image, line))
        self._worker.line.connect(self._on_line)
        self._worker.finished.connect(self._on_result)
        self._thread = start_in_thread(self._worker, self, self._done)
        self._reset_banner()
        self._update_controls()
        self.busy_changed.emit(True)
        self._on_line(f"{tr('flash_started')}: {partition}")

    @Slot(str)
    def _on_line(self, line: str) -> None:
        self.logbus.log(line)

    @Slot(object)
    def _on_result(self, result) -> None:
        text = task_result_text(result)
        color = "#2e7d32" if result.ok else "#c62828"
        self.banner.setStyleSheet(f"background: {color}; color: white; padding: 8px;")
        self.banner.setText(text)
        self.logbus.log(text)

    @Slot()
    def _done(self) -> None:
        self._worker = self._thread = None
        self._update_controls()
        self.busy_changed.emit(False)
