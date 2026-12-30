"""System maintenance: one button per task in config/maintenance_profiles.json."""

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QButtonGroup,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.maintenance_profiles import PLATFORMS, Profile, load_profiles
from sryatool.core.maintenance_service import MaintenanceService
from sryatool.ui.confirm import confirm
from sryatool.ui.present import describe_event
from sryatool.ui.strings import tr
from sryatool.ui.workers import MaintenanceWorker, start_in_thread


class SystemMaintenancePage(QWidget):
    """Empty until ``load`` is given the profiles file."""

    busy_changed = Signal(bool)

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.service = MaintenanceService(engines)
        self.logbus = logbus
        self.task_buttons: dict[str, QPushButton] = {}  # by profile id
        self.notes: dict[str, QLabel] = {}  # why a platform is locked
        self.filters: dict[str, QPushButton] = {}
        self._groups: dict[str, QGroupBox] = {}
        self._profiles: list[Profile] = []
        self._worker = None
        self._thread = None
        self._device_busy = False
        self.waiting = False  # nothing has been done to the phone yet; can be cancelled

        title = QLabel(tr("system_maintenance"))
        title.setObjectName("PageTitle")
        self.hint = QLabel(tr("system_maintenance_hint"))
        self.hint.setWordWrap(True)
        self.detected = QLabel()

        filters = QHBoxLayout()
        group = QButtonGroup(self)
        group.setExclusive(True)
        for name in ("all", *PLATFORMS):
            button = QPushButton(
                tr("filter_all") if name == "all" else tr(f"platform_{name}"))
            button.setObjectName("Filter")
            button.setCheckable(True)
            button.clicked.connect(self._apply_filter)
            group.addButton(button)
            filters.addWidget(button)
            self.filters[name] = button
        self.filters["all"].setChecked(True)
        filters.addStretch()

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.cancel_button = QPushButton(tr("cancel"))
        self.cancel_button.clicked.connect(self.cancel_wait)
        self.cancel_button.hide()
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.log_view.setMaximumHeight(110)  # the rest is for the tasks
        self.banner = QLabel()
        self.banner.setTextFormat(Qt.TextFormat.PlainText)
        self.banner.setWordWrap(True)
        self.status.hide()  # both only take room while they say something
        self.banner.hide()

        layout = QVBoxLayout(self)
        for widget in (title, self.hint, self.detected):
            layout.addWidget(widget)
        layout.addLayout(filters)
        layout.addWidget(self._scroll, 3)
        for widget in (self.status, self.cancel_button, self.progress):
            layout.addWidget(widget)
        layout.addWidget(self.log_view, 1)
        layout.addWidget(self.banner)
        self._show_detected()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def set_device_busy(self, busy: bool) -> None:
        """Another page owns the device, so nothing here may talk to it."""
        self._device_busy = busy
        self._update_controls()

    def on_event(self, event) -> None:
        self.service.on_event(event)
        self._show_detected()
        if self.busy:
            self.log_view.appendPlainText(describe_event(event))

    def _show_detected(self) -> None:
        platform = self.service.connected()
        name = tr(f"platform_{platform}") if platform else tr("detected_none")
        self.detected.setText(f"{tr('detected_now')}: {name}")

    def load(self, path: str) -> None:
        """Show the tasks in ``path``; none at all if any of them is unusable."""
        try:
            self._profiles = load_profiles(path)
        except (OSError, ValueError) as exc:
            self._profiles = []
            self.hint.setText(f"{tr('profiles_error')}: {exc}")
            self.logbus.log(self.hint.text())
        else:
            self.hint.setText(tr("system_maintenance_hint"))
        self._show_tasks()

    def _show_tasks(self) -> None:
        content = QWidget()
        column = QVBoxLayout(content)
        self.task_buttons, self.notes, self._groups = {}, {}, {}
        for platform in PLATFORMS:
            profiles = [p for p in self._profiles if p.platform == platform]
            if not profiles:
                continue
            box = QGroupBox(tr(f"platform_{platform}"))
            rows = QVBoxLayout(box)
            note = QLabel(self.service.why_locked(platform))
            note.setWordWrap(True)
            note.setVisible(bool(note.text()))
            rows.addWidget(note)
            for profile in profiles:
                button = QPushButton(profile.label)
                if _is_destructive(profile):
                    button.setObjectName("Danger")
                button.clicked.connect(lambda _checked=False, p=profile: self.start(p))
                description = QLabel(profile.description)
                description.setTextFormat(Qt.TextFormat.PlainText)  # it comes from a file
                description.setWordWrap(True)
                row = QHBoxLayout()
                row.addWidget(button)
                row.addWidget(description, 1)
                rows.addLayout(row)
                self.task_buttons[profile.id] = button
            column.addWidget(box)
            self._groups[platform], self.notes[platform] = box, note
        column.addStretch()
        self._scroll.setWidget(content)  # deletes the previous one
        for platform in PLATFORMS:
            self.filters[platform].setVisible(
                platform in self._groups and not self.service.why_locked(platform))
        self._apply_filter()
        self._update_controls()

    @Slot()
    def _apply_filter(self) -> None:
        """Show the chosen platform's tasks, and never a platform that can't run any."""
        chosen = next(name for name, button in self.filters.items() if button.isChecked())
        for platform, box in self._groups.items():
            box.setVisible(chosen in ("all", platform)
                           and not self.service.why_locked(platform))

    def _update_controls(self) -> None:
        free = not self.busy and not self._device_busy
        for profile in self._profiles:
            self.task_buttons[profile.id].setEnabled(
                free and not self.service.why_locked(profile.platform))

    def start(self, profile: Profile) -> None:
        if self.busy or self._device_busy or self.service.why_locked(profile.platform):
            return
        value = ""
        if profile.requires_input:
            value, accepted = QInputDialog.getText(
                self, profile.label, tr("task_input"), QLineEdit.EchoMode.Password)
            value = value.strip()
            if not accepted or not value:
                return
        if profile.action_type == "erase":
            names = profile.target_partitions
            text = (
                f"{tr('wipe_confirm')}\n"
                f"• {tr('audit_col_platform')}: {profile.platform.upper()}\n"
                f"• {', '.join(names)}\n"
                f"• {tr('preflight_verify_note')}"
            )
            if "userdata" in names:
                text += "\n\n" + tr("wipe_confirm_data")
            if not confirm(self, tr("wipe_confirm_title"), text, tr("wipe_start")):
                return
        elif _is_destructive(profile):
            text = tr("command_confirm") + "\n" + profile.label + "\n\n" + profile.description
            if not confirm(self, tr("command_confirm_title"), text, tr("run_now")):
                return
        # The dialogs ran an event loop, so another page may have the phone by now.
        if self.busy or self._device_busy:
            return
        self.log_view.clear()
        self.banner.setStyleSheet("")
        self.banner.setText("")
        self.banner.hide()
        self.progress.setValue(0)
        self._on_line(f"{tr('task_started')}: {profile.label}")
        self._worker = MaintenanceWorker(self.service, profile, value)
        # Bound @Slot methods of widgets, so these are queued to the UI thread.
        self._worker.line.connect(self._on_line)
        self._worker.progress.connect(self.progress.setValue)
        self._worker.phase.connect(self._on_phase)
        self._worker.finished.connect(self._on_result)
        self._set_waiting(True)
        self.status.setText(tr("wait_hint") if profile.platform == "mtk"
                            else f"{tr('waiting_device')}…")
        self.status.show()
        self._thread = start_in_thread(self._worker, self, self._on_idle)
        self._update_controls()
        self.busy_changed.emit(True)

    def _set_waiting(self, waiting: bool) -> None:
        self.waiting = waiting
        self.cancel_button.setVisible(waiting)

    def cancel_wait(self) -> None:
        if self._worker is not None:
            self._worker.cancel()  # does nothing once the phone is being changed

    @Slot(str)
    def _on_phase(self, phase: str) -> None:
        if phase == "running":
            self._set_waiting(False)
            self.status.setText(tr("busy_close"))

    @Slot(str)
    def _on_line(self, message: str) -> None:
        self.log_view.appendPlainText(message)
        self.logbus.log(message)

    @Slot(object)
    def _on_result(self, result) -> None:
        color = "#2e7d32" if result.ok else "#c62828"
        self.banner.setStyleSheet(f"background: {color}; color: white; padding: 8px;")
        self.banner.setText("\n".join(result.lines))
        self.banner.show()

    def start_by_id(self, profile_id: str) -> None:
        """Trigger a loaded profile by its id (used by quick buttons in Tools)."""
        match = next((p for p in self._profiles if p.id == profile_id), None)
        if match is not None:
            self.start(match)

    def refresh_locks(self) -> None:
        """Re-evaluate platform lock banners and visibility after Settings change."""
        if self._profiles:
            self._show_tasks()

    @Slot()
    def _on_idle(self) -> None:
        self._worker = self._thread = None
        self._set_waiting(False)
        self.status.hide()
        self._update_controls()
        self.busy_changed.emit(False)


def _is_destructive(profile: Profile) -> bool:
    if profile.action_type == "erase":
        return True
    for cmd in profile.commands:
        text = " ".join(cmd)
        if any(word in text for word in ("erase", "unlock", "lock", "settings put")):
            return True
    return False
