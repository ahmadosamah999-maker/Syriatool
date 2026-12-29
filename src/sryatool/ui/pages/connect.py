"""Connection box: find the phone, read it as soon as it is plugged in, show the work."""

from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.ui.console import WorkView
from sryatool.ui.icons import icon
from sryatool.ui.present import (
    MTK_MODES,
    AutoConnect,
    DevicePresence,
    engine_for,
    info_lines,
    mode_text,
    phone_label,
    port_labels,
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
    phone_chosen = Signal(str)  # serial number, or "" for none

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
        title.setObjectName("BoxTitle")
        self.adb_button = QPushButton(icon("phone"), "Scan ADB")
        self.port_button = QPushButton(icon("usb"), "Scan PORT")
        for button in (self.adb_button, self.port_button):
            button.setObjectName("Primary")
        self.phone_box = _box("no_adb_phone")
        self.phone_box.currentIndexChanged.connect(self._choose)
        self.port_box = _box("no_com_port")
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
        grid.setSpacing(8)
        grid.addWidget(self.adb_button, 0, 0)
        grid.addWidget(self.port_button, 1, 0)
        # The boxes get the whole width: a model with its serial number is long.
        grid.addWidget(self.phone_box, 0, 1, 1, 2)
        grid.addWidget(self.port_box, 1, 1, 1, 2)
        grid.addWidget(self.auto, 2, 0)
        grid.addWidget(self.status, 2, 1)
        grid.addWidget(self.cancel_button, 2, 2)
        grid.setColumnStretch(1, 1)
        self.work = WorkView()
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 8)
        layout.setSpacing(6)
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

    def on_event(self, event) -> None:
        if not self.presence.update(event):
            return
        if not self.busy and self.presence.mode is not None:
            self.details.setText("")  # what is shown was read from another phone
        if self.presence.mode is None:
            self.unplugged.emit()
        self._render()
        self._consider(changed=True)

    def show_phones(self, phones) -> None:
        """Fill the ADB box. The only usable phone is chosen, never one of several."""
        before = self.phone_box.currentData()
        self.phone_box.blockSignals(True)
        self.phone_box.clear()
        for phone in phones:
            self.phone_box.addItem(icon("phone"), phone_label(phone), phone.serial)
        chosen = self.phone_box.findData(before) if before else -1
        if chosen < 0 and len(phones) == 1:
            chosen = 0
        self.phone_box.setCurrentIndex(chosen)
        self.phone_box.setPlaceholderText(tr("pick_phone" if phones else "no_adb_phone"))
        self.phone_box.setEnabled(bool(phones))
        self.phone_box.blockSignals(False)
        self._choose()

    def _choose(self, _index: int = 0) -> None:
        self.phone_box.setToolTip(self.phone_box.currentText())
        self.phone_chosen.emit(self.phone_box.currentData() or "")

    def show_ports(self, devices) -> None:
        """Fill the COM box; the port of a phone is chosen by itself."""
        labels, before = port_labels(devices), self.port_box.currentText()
        self.port_box.clear()
        self.port_box.addItems(labels)
        if labels:
            self.port_box.setCurrentIndex(max(0, self.port_box.findText(before)))
        self.port_box.setEnabled(bool(labels))
        self.port_box.setToolTip(self.port_box.currentText())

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
        self.busy_changed.emit(True)
        self.notice.emit(self.details.text())

    def cancel_wait(self) -> None:
        self.engines.mtk.cancel_read()

    def _render(self) -> None:
        mode = self.presence.mode
        if mode is not None:
            self.status.setText(mode_text(mode))
        else:
            self.status.setText(tr("waiting_phone" if self.auto.isChecked()
                                   else "connect_hint"))

    @Slot(object)
    def _show(self, info: DeviceInfo) -> None:
        self._auto.finished(info)
        lines = info_lines(info, self.presence.mode)
        if info.mode is DeviceMode.MTP and not info.extra.get("status"):
            lines.append(tr("status_adb_off"))
        text = "\n".join(lines)
        if text != self.details.text():
            self.logbus.log(" | ".join(lines))
        self.details.setText(text)
        self.notice.emit(text)
        if not info.extra.get("status"):
            self.info_read.emit(info)

    @Slot()
    def _done(self) -> None:
        self._worker = self._thread = None
        self.waiting = False
        self.busy_changed.emit(False)


def _box(empty: str) -> QComboBox:
    box = QComboBox()
    box.setObjectName("DeviceBox")
    box.setPlaceholderText(tr(empty))
    # A long name must not widen the window; the tool tip has all of it.
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(8)
    box.setLayoutDirection(Qt.LayoutDirection.LeftToRight)  # names and numbers
    box.setEnabled(False)
    return box
