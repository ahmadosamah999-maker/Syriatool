"""Connection box: find the phone, read it as soon as it is plugged in, show the work."""

from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.types import DeviceInfo
from sryatool.ui.console import WorkView
from sryatool.ui.icons import icon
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
    notice = Signal(str)  # what is going on, for ``work``

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self.presence = DevicePresence()
        self._auto = AutoConnect()
        self._worker = None
        self._thread = None
        self._device_busy = False
        self._passive = False
        self.waiting = False  # mtk is waiting for the phone or reading it

        title = QLabel(tr("connect"))
        title.setObjectName("BoxTitle")
        self.adb_button = QPushButton(icon("phone"), "Scan ADB")
        self.port_button = QPushButton(icon("usb"), "Scan PORT")
        for button in (self.adb_button, self.port_button):
            button.setObjectName("Primary")
        self.status = QLabel()
        self.status.setObjectName("Device")
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.details = QLabel()  # shown in ``work``
        self.auto = QCheckBox(tr("auto"))
        self.auto.setObjectName("Auto")
        self.auto.setToolTip(f"{tr('auto_connect')}\n{tr('auto_hint')}")
        self.auto.toggled.connect(self._toggle_auto)
        self.cancel_button = QPushButton(icon("stop"), tr("stop"))  # for any page's wait
        self.cancel_button.setObjectName("Danger")
        self.cancel_button.setEnabled(False)

        controls = QFrame()
        controls.setObjectName("Controls")
        grid = QGridLayout(controls)
        grid.setContentsMargins(6, 6, 6, 6)
        grid.setSpacing(5)
        grid.addWidget(self.adb_button, 0, 0)
        grid.addWidget(self.port_button, 1, 0)
        grid.addWidget(self.status, 0, 1, 2, 1)
        grid.addWidget(self.cancel_button, 0, 2)
        grid.addWidget(self.auto, 1, 2)
        grid.setColumnStretch(1, 1)
        self.work = WorkView()
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 5)
        layout.setSpacing(5)
        layout.addWidget(title)
        layout.addWidget(controls)
        layout.addWidget(self.work, 1)
        layout.addWidget(self.progress)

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

    def set_passive(self) -> None:
        """The Workspace reads the phone; two readers would fight over it."""
        self._passive = True
        self.auto.hide()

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
        if self._passive:
            return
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
        self.busy_changed.emit(True)
        self.notice.emit(self.details.text())

    def cancel_wait(self) -> None:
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
        self.notice.emit(text)
        if not info.extra.get("status"):
            self.progress.setValue(100)
            self.info_read.emit(info)

    @Slot()
    def _done(self) -> None:
        self._worker = self._thread = None
        self.waiting = False
        self.busy_changed.emit(False)
