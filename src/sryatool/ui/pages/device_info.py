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
    info_read = Signal(object)  # DeviceInfo of a successful read

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self.presence = DevicePresence()
        self._worker = None
        self._thread = None
        self._device_busy = False
        self.waiting = False  # for a MediaTek phone that is not connected yet
        self._changes = 0  # target changes; a read they overlap is stale
        self._changes_at_start = 0

        title = QLabel(tr("device_info"))
        title.setObjectName("PageTitle")
        self.read_button = QPushButton(tr("read_info"))
        self.read_button.setObjectName("Primary")
        self.read_button.clicked.connect(self.read)
        self.wait_button = QPushButton(tr("wait_mtk"))
        self.wait_button.clicked.connect(self._toggle_wait)
        self.wait_button.setEnabled(engines.mtk is not None)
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
        layout.addWidget(self.wait_button)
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
        if self.waiting:
            return  # the phone it waits for, which may also reconnect in BROM
        if self.presence.mode is None and self._report is not None:
            return  # unplugged after a good read: keep it to copy or save
        self._set_report(None)
        self.details.setText(tr("device_info_hint"))

    def set_device_busy(self, busy: bool) -> None:
        """Another page owns the device, so nothing here may talk to it."""
        self._device_busy = busy
        self._update_buttons()

    def read(self) -> None:
        if self.busy or self._device_busy:
            return
        mode = self.presence.mode
        engine = engine_for(mode, self.engines)
        if engine is None:
            self.details.setText(f"{mode_text(mode)}\n{tr('no_engine')}")
            return

        self._start(engine, mode or DeviceMode.ADB, tr("reading"))

    def _toggle_wait(self) -> None:
        if self.waiting:
            self.cancel_wait()
        elif not self.busy and not self._device_busy:
            # mtk starts first and waits by itself: a preloader shows up for only a
            # few seconds, too short to notice the phone and then start mtk.
            self.waiting = True
            self._start(self.engines.mtk, DeviceMode.MTK_BROM, tr("wait_hint"))

    def cancel_wait(self) -> None:
        self.wait_button.setEnabled(False)
        self.engines.mtk.cancel_read()

    def _update_buttons(self) -> None:
        idle = not self.busy and not self._device_busy
        self.read_button.setEnabled(idle)
        self.wait_button.setEnabled(self.waiting or (idle and self.engines.mtk is not None))
        self.wait_button.setText(tr("cancel" if self.waiting else "wait_mtk"))

    def _start(self, engine, mode: DeviceMode, message: str) -> None:
        self._changes_at_start = self._changes
        self._set_report(None)
        self.details.setText(message)
        self._worker = InfoWorker(engine, mode)
        self._worker.finished.connect(self._show)
        self._thread = start_in_thread(self._worker, self, self._done)
        self._update_buttons()
        self.busy_changed.emit(True)

    @Slot(object)
    def _show(self, info) -> None:
        if self._changes != self._changes_at_start and not self.waiting:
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
        if not info.extra.get("status"):
            self.info_read.emit(info)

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
        self.waiting = False
        self._update_buttons()
        self.busy_changed.emit(False)
