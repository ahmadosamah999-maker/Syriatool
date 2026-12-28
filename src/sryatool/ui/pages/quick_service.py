"""Quick Service: a tab per platform, and a button per entry of quick_tools.json."""

import os

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QButtonGroup,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.maintenance_profiles import PLATFORMS, Profile
from sryatool.core.quick_tools import load_tools
from sryatool.ui.pages.task_page import TaskPage
from sryatool.ui.strings import tr

_COLUMNS = 3


class QuickServicePage(TaskPage):
    """Empty until ``load`` is given the tools file."""

    files_wanted = Signal()  # the technician wants to choose loaders or tools

    def __init__(self, engines, logbus, parent=None):
        super().__init__(engines, logbus, parent)
        self.tools: list[Profile] = []
        self.tool_buttons: dict[str, QPushButton] = {}  # by profile id
        self.tabs: dict[str, QPushButton] = {}
        self.notes: dict[str, QLabel] = {}  # why buttons of a tab are locked
        self._path = ""

        title = QLabel(tr("quick_service"))
        title.setObjectName("PageTitle")
        self.hint = QLabel(tr("quick_service_hint"))
        self.hint.setTextFormat(Qt.TextFormat.PlainText)  # it can quote the file
        self.hint.setWordWrap(True)

        tabs = QHBoxLayout()
        group = QButtonGroup(self)
        group.setExclusive(True)
        for name in PLATFORMS:
            button = QPushButton(tr(f"platform_{name}"))
            button.setObjectName("Filter")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, n=name: self.choose(n))
            group.addButton(button)
            tabs.addWidget(button, 1)
            self.tabs[name] = button
        self._stack = QStackedWidget()

        self.cancel_button.setText(tr("stop_task"))
        self.cancel_button.setObjectName("Danger")
        self.files_button = QPushButton(tr("quick_files"))
        self.files_button.clicked.connect(self.files_wanted)
        self.reload_button = QPushButton(tr("quick_reload"))
        self.reload_button.clicked.connect(lambda: self.load(self._path))
        actions = QHBoxLayout()
        actions.addWidget(self.cancel_button, 2)
        actions.addWidget(self.files_button, 1)
        actions.addWidget(self.reload_button, 1)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.hint)
        layout.addLayout(tabs)
        layout.addWidget(self._stack, 3)
        layout.addWidget(self.status)
        layout.addLayout(actions)
        layout.addWidget(self.progress)
        layout.addWidget(self.log_view, 1)
        layout.addWidget(self.banner)
        self._show_can_stop(False)
        self._show_tools()
        self.choose(PLATFORMS[0])

    def _show_can_stop(self, can_stop: bool) -> None:
        self.cancel_button.setEnabled(can_stop)  # always in the same place

    def load(self, path: str) -> None:
        """Show the usable buttons in ``path`` and name the others."""
        if self.busy:
            return
        self._path = path
        try:
            self.tools, problems = load_tools(path)
        except (OSError, ValueError) as exc:
            self.tools = []
            messages = [f"{tr('quick_error')}: {exc}"]
        else:
            messages = [f"{tr('quick_left_out')} — {problem}" for problem in problems]
        self.hint.setText("\n".join(messages) or tr("quick_service_hint"))
        self.hint.setToolTip(os.path.normpath(path))
        for message in messages:
            self.logbus.log(message)
        self._show_tools()

    def choose(self, tab: str) -> None:
        self.tabs[tab].setChecked(True)
        self._stack.setCurrentIndex(PLATFORMS.index(tab))

    def _show_tools(self) -> None:
        current = max(0, self._stack.currentIndex())
        while self._stack.count():
            old = self._stack.widget(0)
            self._stack.removeWidget(old)
            old.deleteLater()
        self.tool_buttons, self.notes = {}, {}
        for platform in PLATFORMS:
            self._stack.addWidget(self._tab(platform))
        self._stack.setCurrentIndex(current)
        self._update_controls()

    def _tab(self, platform: str) -> QScrollArea:
        content = QWidget()
        column = QVBoxLayout(content)
        tools = [tool for tool in self.tools if tool.platform == platform]
        note = QLabel()
        note.setWordWrap(True)
        column.addWidget(note)
        self.notes[platform] = note
        grid = QGridLayout()
        for index, tool in enumerate(tools):
            button = QPushButton(tool.label.replace("&", "&&"))
            button.setMinimumHeight(42)
            if tool.action_type == "erase":
                button.setObjectName("Danger")
            button.setToolTip(", ".join(tool.target_partitions)
                              or "\n".join(" ".join(c) for c in tool.commands))
            button.clicked.connect(lambda _checked=False, t=tool: self.start(t))
            grid.addWidget(button, index // _COLUMNS, index % _COLUMNS)
            self.tool_buttons[tool.id] = button
        for index in range(_COLUMNS):
            grid.setColumnStretch(index, 1)
        column.addLayout(grid)
        column.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        return scroll

    @Slot()
    def refresh(self) -> None:
        """The technician's files changed, which can unlock buttons."""
        self._update_controls()

    def _update_controls(self) -> None:
        free = not self.busy and not self._device_busy
        self.reload_button.setEnabled(not self.busy)
        for platform, note in self.notes.items():
            reasons = []
            for tool in self.tools:
                if tool.platform == platform:
                    locked = self.service.why_locked(platform, tool.action_type)
                    self.tool_buttons[tool.id].setEnabled(free and not locked)
                    if locked and locked not in reasons:
                        reasons.append(locked)
            if not any(tool.platform == platform for tool in self.tools):
                reasons.append(tr("quick_empty"))
            note.setText("\n".join(reasons))
            note.setVisible(bool(reasons))
