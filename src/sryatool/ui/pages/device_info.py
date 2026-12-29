"""Tools of each branch: read a phone's details and restart it."""

import threading
from datetime import datetime
from types import SimpleNamespace

from PySide6.QtCore import Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.types import DeviceMode
from sryatool.engines.adb_engine import (
    READ_BATTERY,
    REBOOT_RECOVERY,
    REBOOT_SYSTEM,
    AdbTask,
    TaskResult,
)
from sryatool.ui.icons import icon
from sryatool.ui.present import (
    DevicePresence,
    device_report,
    info_lines,
    lock_mark,
    mode_text,
    report_file_name,
    task_result_text,
)
from sryatool.ui.printing import print_text
from sryatool.ui.save import save_text_as
from sryatool.ui.strings import tr
from sryatool.ui.workers import InfoWorker, JobWorker, TaskWorker, start_in_thread


class DeviceInfoPage(QWidget):
    """Read details and restart, each time with the engine of the open branch."""

    busy_changed = Signal(bool)
    notice = Signal(str)  # what is going on, for the Connection box
    advanced = Signal(int)  # percent of the running command
    ask = Signal(str, object)  # question, and what to call on a yes
    info_read = Signal(object)  # DeviceInfo of a successful read

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self.presence = DevicePresence()
        self._worker = None
        self._thread = None
        self._device_busy = False
        self.waiting = False  # for a MediaTek or SPD phone that is not connected yet
        self._stop = lambda: None  # ends that wait
        self._result_note = ""  # what to do after a restart that worked
        self._changes = 0  # target changes; a read they overlap is stale
        self._changes_at_start = 0

        self.read_button = _tool("read_info", "info", self.read)
        self.mtp_button = _tool("read_mtp", "phone", self.read_mtp)
        self.battery_button = _tool("battery_info", "battery", self.read_battery)
        self.wait_button = _tool("wait_mtk", "chip", self._toggle_wait)
        self.diag_button = _tool("spd_diag", "usb", self.connect_diag)
        self.spd_button = _tool("spd_read", "chip", self.read_spd)
        self.reboot_button = _tool("reboot_system", "power", self.reboot_system)
        self.recovery_button = _tool("reboot_recovery", "restart", self.reboot_recovery)
        self.details = QLabel(tr("device_info_hint"))
        self.details.setWordWrap(True)
        self.details.hide()  # shown in the Connection box; kept for the report

        self.copy_button = QPushButton(tr("copy_report"))
        self.copy_button.clicked.connect(self._copy)
        self.save_button = QPushButton(tr("save_report"))
        self.save_button.clicked.connect(self._save)
        self.print_button = QPushButton(tr("print_report"))
        self.print_button.clicked.connect(
            lambda: print_text(self, tr("device_info"), self._report[1]))
        self._report_buttons = (self.copy_button, self.save_button, self.print_button)
        self._set_report(None)
        report_buttons = QHBoxLayout()
        for button in self._report_buttons:
            report_buttons.addWidget(button)
        report_buttons.addStretch()

        grid = QGridLayout()
        grid.setSpacing(8)
        self._section = "adb"
        self._tools = (self.read_button, self.mtp_button, self.battery_button,
                       self.wait_button, self.diag_button, self.spd_button,
                       self.reboot_button, self.recovery_button)
        self._grid = grid

        layout = QVBoxLayout(self)
        layout.addLayout(grid)
        layout.addLayout(report_buttons)
        layout.addWidget(self.details)
        self._update_buttons()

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
        """Always the adb engine, so the phone shows its USB-debug prompt."""
        if self.busy or self._device_busy:
            return
        self._start(self.engines.adb, DeviceMode.ADB, tr("reading"))

    def read_mtp(self) -> None:
        engine = getattr(self.engines, "mtp", None)
        if engine is not None and not self.busy and not self._device_busy:
            self._start(engine, DeviceMode.MTP, tr("reading"))

    def read_spd(self) -> None:
        if not self.busy and not self._device_busy and not self._spd_problem():
            self._start_spd(self.engines.spd.read_info, tr("spd_wait"))

    def connect_diag(self) -> None:
        """Bring an SPD phone into download mode without its keys."""
        if not self.busy and not self._device_busy and not self._spd_problem(diag=True):
            self._result_note = tr("spd_diag_done")
            self._start_spd(self.engines.spd.connect_diag, tr("spd_diag_wait"))

    def _start_spd(self, read, message: str) -> None:
        stop = threading.Event()
        self._stop, self.waiting = stop.set, True
        self._start(SimpleNamespace(read_info=lambda: read(stop.is_set)),
                    DeviceMode.SPD_DOWNLOAD, message)

    def _spd_problem(self, diag: bool = False) -> str:
        """Why the SPD engine can't start, or ""."""
        engine = getattr(self.engines, "spd", None)
        if engine is None:
            return tr("spd_no_engine")
        return engine.diag_problem() if diag else engine.backup_problem()

    def read_battery(self) -> None:
        self._run(tr("battery_info"), READ_BATTERY)

    def reboot_system(self) -> None:
        self._ask_restart("ask_reboot", "reboot_system", REBOOT_SYSTEM)

    def reboot_recovery(self) -> None:
        self._ask_restart("ask_recovery", "reboot_recovery", REBOOT_RECOVERY)

    def _ask_restart(self, question: str, name: str, command: tuple[str, ...]) -> None:
        section = self._section

        def go() -> None:
            # The question stays open while the technician works, so check again here.
            if self._section != section or self.busy or self._device_busy:
                return
            if section == "mtk":
                mtk = self.engines.mtk
                self._result_note = tr("mtk_restarted")
                self._run_job(tr(name), lambda _line: mtk.restart(), mtk.cancel_read,
                              tr("wait_hint"))
            elif section == "spd":
                spd, stop = self.engines.spd, threading.Event()
                recovery = command == REBOOT_RECOVERY
                self._run_job(tr(name), lambda _line: spd.restart(recovery, stop.is_set),
                              stop.set, tr("spd_wait"))
            else:
                self._run(tr(name), command)

        self.ask.emit(tr(question), go)

    def _run_job(self, name: str, job, stop, message: str) -> None:
        """Run a restart that first has to wait for the phone."""
        self._stop, self.waiting = stop, True
        self._worker = JobWorker(job)
        self._launch(name)
        self._on_line(message)

    def _run(self, name: str, command: tuple[str, ...]) -> None:
        if self.busy or self._device_busy:
            return
        engine = self.engines.adb
        fastboot = getattr(self.engines, "fastboot", None)
        in_fastboot = (self.presence.mode is DeviceMode.FASTBOOT
                       or self._section == "fastboot")
        if in_fastboot and command != READ_BATTERY and fastboot:
            engine = fastboot
        self._worker = TaskWorker(engine, AdbTask(name, "", (command,), timeout=30))
        self._worker.progress.connect(self.advanced)
        self._launch(name)

    def _launch(self, name: str) -> None:
        self._worker.line.connect(self._on_line)
        self._worker.finished.connect(self._on_task)
        self._thread = start_in_thread(self._worker, self, self._done)
        self._update_buttons()
        self.busy_changed.emit(True)
        self._on_line(f"{tr('task_started')}: {name}")

    @Slot(str)
    def _on_line(self, line: str) -> None:
        self.logbus.log(line)

    @Slot(object)
    def _on_task(self, result: TaskResult) -> None:
        self.logbus.log(task_result_text(result))
        if result.ok and self._result_note:
            self.logbus.log(self._result_note)

    def show_section(self, section: str) -> None:
        """Offer only what works for a phone in this state."""
        self._section = section
        shown = {
            "adb": (self.read_button, self.mtp_button, self.reboot_button,
                    self.recovery_button, self.battery_button),
            "fastboot": (self.reboot_button, self.recovery_button),
            "mtk": (self.wait_button, self.reboot_button),
            "spd": (self.diag_button, self.spd_button, self.reboot_button,
                    self.recovery_button)}.get(section, ())
        for button in self._tools:
            self._grid.removeWidget(button)
            button.setVisible(button in shown)
        for number, button in enumerate(shown):  # a hidden row would leave a gap
            alone = number == len(shown) - 1 and number % 2 == 0
            self._grid.addWidget(button, number // 2, number % 2, 1, 2 if alone else 1)
        for button in self._report_buttons:
            button.setVisible(section in ("adb", "mtk", "spd"))
        self.setVisible(bool(shown))
        self._update_buttons()
        self.layout().activate()
        self.updateGeometry()

    def _toggle_wait(self) -> None:
        if self.waiting:
            self.cancel_wait()
        elif not self.busy and not self._device_busy:
            # mtk starts first and waits by itself: a preloader shows up for only a
            # few seconds, too short to notice the phone and then start mtk.
            self._stop, self.waiting = self.engines.mtk.cancel_read, True
            self._start(self.engines.mtk, DeviceMode.MTK_BROM, tr("wait_hint"))

    def cancel_wait(self) -> None:
        self.wait_button.setEnabled(False)
        self._stop()

    @Slot()
    def refresh(self) -> None:
        """The technician's files changed, which can unlock buttons."""
        self._update_buttons()

    def _update_buttons(self) -> None:
        idle = not self.busy and not self._device_busy
        for button in (self.read_button, self.battery_button):
            button.setEnabled(idle)
        no_restart = no_recovery = ""  # why not, in this branch
        if self._section == "mtk":
            no_restart = "" if hasattr(self.engines.mtk, "restart") else tr("flash_no_engine")
        elif self._section == "spd":
            no_restart = no_recovery = self._spd_problem()
            spd = getattr(self.engines, "spd", None)
            if not getattr(spd, "recovery_enabled", False):  # it writes to misc
                no_recovery = tr("writing_locked")
        for button, problem in (
                (self.reboot_button, no_restart), (self.recovery_button, no_recovery),
                (self.spd_button, self._spd_problem()),
                (self.diag_button, self._spd_problem(diag=True))):
            button.setEnabled(idle and not problem)
            button.setToolTip(problem)
        self.recovery_button.setText(lock_mark(
            tr("reboot_recovery"), no_recovery == tr("writing_locked")))
        self.mtp_button.setEnabled(idle and getattr(self.engines, "mtp", None) is not None)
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
        self.notice.emit(message)

    @Slot(object)
    def _show(self, info) -> None:
        if self._changes != self._changes_at_start and not self.waiting:
            return
        mode = self.presence.mode
        lines = info_lines(info, mode)
        if not info.extra.get("status"):
            # The detected mode: the MTK engine always reports BROM.
            known = mode not in (None, DeviceMode.UNKNOWN) and info.mode is not DeviceMode.MTP
            shown = mode if known else info.mode
            lines.insert(1, f"{tr('detected_mode')}: {mode_text(shown)}")
        self.details.setText("\n".join(lines))
        if not info.extra.get("status"):
            now = datetime.now()
            self._set_report((report_file_name(info, now), device_report(lines, now)))
        self.logbus.log(" | ".join(lines))
        if self._result_note and not info.extra.get("status"):
            self.notice.emit(self._result_note)
        if not info.extra.get("status"):
            self.info_read.emit(info)

    def _set_report(self, report: tuple[str, str] | None) -> None:
        """(file name, text) of the last good read, or None if there is none."""
        self._report = report
        for button in self._report_buttons:
            button.setEnabled(report is not None)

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
        self._result_note = ""
        self._update_buttons()
        self.busy_changed.emit(False)


def _tool(key: str, picture: str, action) -> QPushButton:
    button = QPushButton(icon(picture), tr(key))
    button.setObjectName("Primary")
    button.clicked.connect(lambda _checked=False: action())
    return button
