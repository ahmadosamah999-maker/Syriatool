"""System maintenance: one button per task in config/maintenance_profiles.json."""

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QButtonGroup,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.maintenance_profiles import PLATFORMS, Profile, load_profiles
from sryatool.ui.pages.task_page import TaskPage
from sryatool.ui.strings import tr


class SystemMaintenancePage(TaskPage):
    """Empty until ``load`` is given the profiles file."""

    def __init__(self, engines, logbus, parent=None):
        super().__init__(engines, logbus, parent)
        self.task_buttons: dict[str, QPushButton] = {}  # by profile id
        self.notes: dict[str, QLabel] = {}  # why a platform is locked
        self.filters: dict[str, QPushButton] = {}
        self._groups: dict[str, QGroupBox] = {}
        self._profiles: list[Profile] = []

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
        self.cancel_button.hide()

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

    def on_event(self, event) -> None:
        super().on_event(event)
        self._show_detected()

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
                if profile.action_type == "erase":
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
