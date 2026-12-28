"""Connection status page, which can also read a phone as soon as it is plugged in."""

from PySide6.QtCore import QTimer, Signal, Slot
from PySide6.QtWidgets import QCheckBox, QLabel, QPushButton, QVBoxLayout, QWidget

from sryatool.core.types import DeviceInfo
from sryatool.ui.present import (
    MTK_MODES,
    AutoConnect,
    DevicePresence,
    engine_for,
    info_lines,
    mode_text,
)
from sryatool.ui.strings import tr
from sryatool.ui.workers import InfoWorker, start_in_thread

CHECK_INTERVAL_MS = 1000


class ConnectPage(QWidget):
    """Show the mode of the connected phone and, with auto-connect, its details."""

    busy_changed = Signal(bool)
    info_read = Signal(object)  # DeviceInfo of a successful read
    unplugged = Signal()

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self.presence = DevicePresence()
        self._auto = AutoConnect()
        self._worker = None
        self._thread = None
        self._device_busy = False
        self.waiting = False  # mtk is waiting for the phone or reading it

        title = QLabel(tr("connect"))
        title.setObjectName("PageTitle")
        self.auto = QCheckBox(tr("auto_connect"))
        self.auto.toggled.connect(self._toggle_auto)
        hint = QLabel(tr("auto_hint"))
        hint.setWordWrap(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.cancel_button = QPushButton(tr("cancel"))
        self.cancel_button.clicked.connect(self.cancel_wait)
        self.cancel_button.hide()

        layout = QVBoxLayout(self)
        for widget in (title, self.auto, hint, self.status, self.details,
                       self.cancel_button):
            layout.addWidget(widget)
        layout.addStretch()

        self._timer = QTimer(self)  # an unauthorized phone sends no event when allowed
        self._timer.timeout.connect(lambda: self._consider(changed=False))
        self._timer.start(CHECK_INTERVAL_MS)
        self._render()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def set_device_busy(self, busy: bool) -> None:
        """Another page owns the device, so nothing here may talk to it."""
        self._device_busy = busy

    def on_event(self, event) -> None:
        if not self.presence.update(event):
            return
        if not self.busy and self.presence.mode is not None:
            self.details.setText("")  # what is shown was read from another phone
        if self.presence.mode is None:
            self.unplugged.emit()
        self._render()
        self._consider(changed=True)

    def _toggle_auto(self, enabled: bool) -> None:
        self._auto.enabled = enabled
        self._render()
        self._consider(changed=enabled)  # a phone that is already here counts as new

    def _consider(self, changed: bool) -> None:
        mode = self.presence.mode
        wanted = self._auto.should_read(mode, changed)
        if not wanted or self.busy or self._device_busy:
            return
        engine = engine_for(mode, self.engines)
        if engine is None:
            return
        self.waiting = mode in MTK_MODES
        self.details.setText(tr("auto_mtk_reading" if self.waiting else "reading"))
        self._worker = InfoWorker(engine, mode)
        self._worker.finished.connect(self._show)
        self._thread = start_in_thread(self._worker, self, self._done)
        self.cancel_button.setEnabled(True)
        self.cancel_button.setVisible(self.waiting)
        self.busy_changed.emit(True)

    def cancel_wait(self) -> None:
        self.cancel_button.setEnabled(False)
        self.engines.mtk.cancel_read()

    def _render(self) -> None:
        mode = self.presence.mode
        if mode is not None:
            self.status.setText(mode_text(mode))
        else:
            self.status.setText(tr("waiting_device" if self.auto.isChecked()
                                   else "connect_hint"))

    @Slot(object)
    def _show(self, info: DeviceInfo) -> None:
        self._auto.finished(info)
        lines = info_lines(info)
        text = "\n".join(lines)
        if text != self.details.text():
            self.logbus.log(" | ".join(lines))
        self.details.setText(text)
        if not info.extra.get("status"):
            self.info_read.emit(info)

    @Slot()
    def _done(self) -> None:
        self._worker = self._thread = None
        self.waiting = False
        self.cancel_button.hide()
        self.busy_changed.emit(False)
