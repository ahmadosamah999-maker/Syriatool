"""Device information page."""

from datetime import datetime

from PySide6.QtCore import Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from sryatool.core.types import DeviceMode
from sryatool.ui.present import (
    DevicePresence,
    device_report,
    engine_for,
    info_lines,
    mode_text,
    report_file_name,
)
from sryatool.ui.save import save_text_as
from sryatool.ui.strings import tr
from sryatool.ui.workers import InfoWorker, start_in_thread


class DeviceInfoPage(QWidget):
    """Read details with the engine that matches the current mode."""

    busy_changed = Signal(bool)

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self.presence = DevicePresence()
        self._worker = None
        self._thread = None
        self._flash_busy = False
        self._changes = 0  # target changes; a read they overlap is stale
        self._changes_at_start = 0

        title = QLabel(tr("device_info"))
        self.read_button = QPushButton(tr("read_info"))
        self.read_button.clicked.connect(self.read)
        self.details = QLabel(tr("device_info_hint"))
        self.details.setWordWrap(True)

        self.copy_button = QPushButton(tr("copy_report"))
        self.copy_button.clicked.connect(self._copy)
        self.save_button = QPushButton(tr("save_report"))
        self.save_button.clicked.connect(self._save)
        self._set_report(None)
        report_buttons = QHBoxLayout()
        report_buttons.addWidget(self.copy_button)
        report_buttons.addWidget(self.save_button)
        report_buttons.addStretch()

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.read_button)
        layout.addWidget(self.details)
        layout.addLayout(report_buttons)
        layout.addStretch()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def on_event(self, event) -> None:
        if not self.presence.update(event):
            return  # some other device: keep the details and any read
        self._changes += 1
        self._set_report(None)
        self.details.setText(tr("device_info_hint"))

    def set_flash_busy(self, flashing: bool) -> None:
        """A flash owns the device, so nothing else may talk to it."""
        self._flash_busy = flashing
        self.read_button.setEnabled(not flashing and not self.busy)

    def read(self) -> None:
        if self.busy or self._flash_busy:
            return
        mode = self.presence.mode
        engine = engine_for(mode, self.engines)
        if engine is None:
            self.details.setText(f"{mode_text(mode)}\n{tr('no_engine')}")
            return

        self._changes_at_start = self._changes
        self.read_button.setEnabled(False)
        self._set_report(None)
        self.details.setText(tr("reading"))
        self._worker = InfoWorker(engine, mode or DeviceMode.ADB)
        self._worker.finished.connect(self._show)
        self._thread = start_in_thread(self._worker, self, self._done)
        self.busy_changed.emit(True)

    @Slot(object)
    def _show(self, info) -> None:
        if self._changes != self._changes_at_start:
            return
        lines = info_lines(info)
        mode = self.presence.mode
        if info.extra.get("status") == "none" and mode is DeviceMode.UNKNOWN:
            lines = [mode_text(mode)] + lines
        elif not info.extra.get("status"):
            # The detected mode: the MTK engine always reports BROM.
            shown = mode if mode not in (None, DeviceMode.UNKNOWN) else info.mode
            lines = [f"{tr('detected_mode')}: {mode_text(shown)}"] + lines
        self.details.setText("\n".join(lines))
        if not info.extra.get("status"):
            now = datetime.now()
            self._set_report((report_file_name(info, now), device_report(lines, now)))
        self.logbus.log(" | ".join(lines))

    def _set_report(self, report: tuple[str, str] | None) -> None:
        """(file name, text) of the last good read, or None if there is none."""
        self._report = report
        self.copy_button.setEnabled(report is not None)
        self.save_button.setEnabled(report is not None)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self._report[1])
        self.logbus.log(tr("copied"))

    def _save(self) -> None:
        name, text = self._report
        save_text_as(self, tr("save_report"), name, text, self.logbus.log)

    @Slot()
    def _done(self) -> None:
        self._worker = self._thread = None
        self.read_button.setEnabled(not self._flash_busy)
        self.busy_changed.emit(False)
