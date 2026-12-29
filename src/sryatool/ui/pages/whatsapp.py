"""WhatsApp tab (ADB phones): move, back up, restore and reinstall WhatsApp.

Every button is an ordinary app action over adb, on the one connected phone, run
off the UI thread. The commands are built and checked in ``core.whatsapp``; the
engine runs them only if ``whatsapp.is_allowed`` accepts each one, so nothing
here can reach another package or an action the project forbids. The APK files
are the technician's own; the program ships and downloads none.
"""

import os
from datetime import datetime

from PySide6.QtCore import QStandardPaths, Signal, Slot
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from sryatool.core import whatsapp
from sryatool.engines.adb_engine import AdbTask
from sryatool.ui.confirm import confirm
from sryatool.ui.icons import icon
from sryatool.ui.present import task_result_text
from sryatool.ui.strings import tr
from sryatool.ui.workers import TaskWorker, start_in_thread

_UNINSTALL_TIMEOUT = 120  # seconds


class WhatsAppPage(QWidget):
    """Buttons for one connected phone; shown only while a phone is in ADB mode."""

    busy_changed = Signal(bool)
    advanced = Signal(int)  # percent of the running command, for the Connection box

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self._worker = None
        self._thread = None
        self._device_busy = False
        # True while a command runs: these are ordinary app actions (install,
        # backup, uninstall), safe to cut, so the window's Stop button reaches them.
        self.waiting = False
        self._pkg = whatsapp.PACKAGES[0]
        self._reading = False
        self._buffer: list[str] = []

        hint = QLabel(tr("wa_hint"))
        hint.setWordWrap(True)

        self._normal = QRadioButton(tr("wa_pkg_normal"))
        self._business = QRadioButton(tr("wa_pkg_business"))
        self._normal.setChecked(True)
        group = QButtonGroup(self)
        group.addButton(self._normal)
        group.addButton(self._business)
        self._normal.toggled.connect(self._choose_package)
        target = QHBoxLayout()
        target.addWidget(QLabel(f"{tr('wa_target')}:"))
        target.addWidget(self._normal)
        target.addWidget(self._business)
        target.addStretch()

        self.read_button = _tool("wa_read", "info", self.read_info)
        self.backup_button = _tool("wa_backup", "usb", self.backup)
        self.restore_button = _tool("wa_restore", "restart", self.restore)
        self.install_button = _tool("wa_install", "phone", self.install_version)
        self.keep_button = _tool("wa_uninstall_keep", "trash", self.uninstall_keep)
        self.full_button = _tool("wa_uninstall_full", "trash", self.uninstall_full)
        self.full_button.setObjectName("Danger")
        self.other_button = _tool("wa_install_any", "phone", self.install_other)
        self._buttons = (self.read_button, self.backup_button, self.restore_button,
                         self.install_button, self.keep_button, self.full_button,
                         self.other_button)

        grid = QGridLayout()
        grid.setSpacing(8)
        for number, button in enumerate(self._buttons):
            grid.addWidget(button, number // 2, number % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.hide()

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addLayout(target)
        layout.addLayout(grid)
        layout.addWidget(self.details)
        layout.addStretch()
        self._update_buttons()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def _choose_package(self, _checked=False) -> None:
        self._pkg = whatsapp.PACKAGES[0] if self._normal.isChecked() else whatsapp.PACKAGES[1]

    def set_device_busy(self, busy: bool) -> None:
        """Another page owns the device, so nothing here may talk to it."""
        self._device_busy = busy
        self._update_buttons()

    def on_event(self, event) -> None:
        """The window forwards USB events; this page keeps no per-phone state."""

    # --- the buttons ---------------------------------------------------------

    def read_info(self) -> None:
        self._start(tr("wa_read"), whatsapp.info_command(self._pkg),
                    whatsapp.READ_TIMEOUT, reading=True)

    def backup(self) -> None:
        path = self._save_path()
        if not path:
            return
        if not whatsapp.is_archive_path(path):
            self.logbus.log(tr("wa_bad_backup"))
            return
        self.logbus.log(tr("wa_tap_phone"))
        self._start(tr("wa_backup"), whatsapp.backup_command(self._pkg, path),
                    whatsapp.BACKUP_TIMEOUT)

    def restore(self) -> None:
        path = self._open_path(tr("wa_pick_backup"), tr("wa_backup_filter"))
        if not path:
            return
        if not whatsapp.is_archive_path(path):
            self.logbus.log(tr("wa_bad_backup"))
            return
        if not confirm(self, tr("wa_restore"), tr("wa_confirm_restore"), tr("wa_restore_go")):
            return
        if self.busy or self._device_busy:  # the dialog ran an event loop
            return
        self.logbus.log(tr("wa_tap_phone"))
        self._start(tr("wa_restore"), whatsapp.restore_command(path),
                    whatsapp.BACKUP_TIMEOUT)

    def install_version(self) -> None:
        self._install(tr("wa_install"))

    def install_other(self) -> None:
        self._install(tr("wa_install_any"))

    def _install(self, name: str) -> None:
        apk = self._open_path(tr("wa_pick_apk"), tr("wa_apk_filter"))
        if not apk:
            return
        if not whatsapp.is_apk_path(apk):
            self.logbus.log(tr("wa_bad_apk"))
            return
        self._start(name, whatsapp.install_command(apk), whatsapp.INSTALL_TIMEOUT)

    def uninstall_keep(self) -> None:
        self._start(tr("wa_uninstall_keep"),
                    whatsapp.uninstall_command(self._pkg, keep_data=True), _UNINSTALL_TIMEOUT)

    def uninstall_full(self) -> None:
        if not confirm(self, tr("wa_uninstall_full"), tr("wa_confirm_uninstall"),
                       tr("wa_uninstall_go")):
            return
        if self.busy or self._device_busy:
            return
        self._start(tr("wa_uninstall_full"),
                    whatsapp.uninstall_command(self._pkg, keep_data=False), _UNINSTALL_TIMEOUT)

    # --- file dialogs --------------------------------------------------------

    def _desktop(self) -> str:
        return QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DesktopLocation)

    def _save_path(self) -> str:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        start = os.path.join(self._desktop(), f"whatsapp-{stamp}.ab")
        path, _filter = QFileDialog.getSaveFileName(
            self, tr("wa_save_backup"), start, tr("wa_backup_filter"))
        return path

    def _open_path(self, title: str, file_filter: str) -> str:
        path, _filter = QFileDialog.getOpenFileName(self, title, self._desktop(), file_filter)
        return path

    # --- running a command ---------------------------------------------------

    def _start(self, name: str, command: tuple[str, ...], timeout: int,
               reading: bool = False) -> None:
        if self.busy or self._device_busy:
            return
        adb = getattr(self.engines, "adb", None)
        if adb is None:
            return
        self._reading = reading
        self._buffer = []
        self._worker = TaskWorker(adb, AdbTask(name, "", (command,), timeout=timeout),
                                  allow=whatsapp.is_allowed)
        self._worker.line.connect(self._on_line)
        self._worker.progress.connect(self.advanced)
        self._worker.finished.connect(self._on_info if reading else self._on_task)
        self._thread = start_in_thread(self._worker, self, self._done)
        self.waiting = True  # the window's Stop button may cut it
        self._update_buttons()
        self.busy_changed.emit(True)
        self.logbus.log(f"{tr('task_started')}: {name}")

    def cancel_wait(self) -> None:
        """Stop the running command. These are app actions (install, backup,
        uninstall over adb), safe to cut, so the window's Stop button calls this."""
        adb = getattr(self.engines, "adb", None)
        stop = getattr(adb, "cancel_read", None)
        if stop is not None:
            stop()

    @Slot(str)
    def _on_line(self, line: str) -> None:
        if self._reading:
            self._buffer.append(line)  # dumpsys is long; keep it out of the console
        else:
            self.logbus.log(line)

    @Slot(object)
    def _on_task(self, result) -> None:
        self.logbus.log(task_result_text(result))

    @Slot(object)
    def _on_info(self, result) -> None:
        version = whatsapp.version_name("\n".join(self._buffer))
        if result.ok and version:
            text = f"{tr(self._radio_key())} — {tr('wa_installed')}: {version}"
        elif result.ok:
            text = tr("wa_not_installed")
        else:
            text = task_result_text(result)
        self.details.setText(text)
        self.details.show()
        self.logbus.log(text)

    def _radio_key(self) -> str:
        return "wa_pkg_normal" if self._pkg == whatsapp.PACKAGES[0] else "wa_pkg_business"

    def _update_buttons(self) -> None:
        idle = not self.busy and not self._device_busy and getattr(
            self.engines, "adb", None) is not None
        for button in self._buttons:
            button.setEnabled(idle)
        self._normal.setEnabled(idle)
        self._business.setEnabled(idle)

    @Slot()
    def _done(self) -> None:
        self._worker = self._thread = None
        self.waiting = False
        self._update_buttons()
        self.busy_changed.emit(False)


def _tool(key: str, picture: str, action) -> QPushButton:
    button = QPushButton(icon(picture), tr(key))
    button.setObjectName("Primary")
    button.setMinimumHeight(34)
    button.clicked.connect(lambda _checked=False: action())
    return button
