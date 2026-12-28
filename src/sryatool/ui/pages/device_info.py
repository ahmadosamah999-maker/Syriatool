"""Device information page."""

from PySide6.QtCore import Signal, Slot
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from sryatool.core.types import DeviceMode
from sryatool.ui.present import DevicePresence, engine_for, info_lines, mode_text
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

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.read_button)
        layout.addWidget(self.details)
        layout.addStretch()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def on_event(self, event) -> None:
        if not self.presence.update(event):
            return  # some other device: keep the details and any read
        self._changes += 1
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
        self.logbus.log(" | ".join(lines))

    @Slot()
    def _done(self) -> None:
        self._worker = self._thread = None
        self.read_button.setEnabled(not self._flash_busy)
        self.busy_changed.emit(False)
