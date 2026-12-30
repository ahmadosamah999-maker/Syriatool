"""The two places that report work: the Connection box and the dark DFT-Pro console + DIAG codes."""

from collections.abc import Callable
from datetime import datetime
from html import escape

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from sryatool.ui.icons import connect_picture, icon
from sryatool.ui.strings import tr

_KINDS = {
    "INFO": ("#38bdf8", "#e2e8f0"),
    "OK": ("#4ade80", "#bbf7d0"),
    "WARN": ("#facc15", "#fef08a"),
}

DIAG_CODES_REFERENCE: tuple[tuple[str, str], ...] = (
    ("Samsung Test Mode (ADB FRP)", "*#0*#  |  *#0808# (USB Settings)"),
    ("Xiaomi Qualcomm DIAG", "*#*#717717#*#*  &  *#*#13491#*#*"),
    ("Xiaomi New DIAG Code", "*#*#73694364#*#*"),
    ("Huawei / Honor Project Menu", "*#*#2846579#*#*"),
    ("Infinix / Tecno DIAG Code", "####7878#  |  ####8787#"),
    ("Enable USB Debug (Infinix / Tecno)", "*#85#  &  *#*#49#*#*"),
    ("OnePlus DIAG Code", "*#801#  &  *#8011# (Rndis, diag = ON)"),
    ("Vivo DIAG Code", "*#558# (Quality verification / Debug port)"),
    ("MEIZU DIAG Code", "*#*#88#*#*"),
    ("Vestel Qualcomm DIAG", "*#*#20081111#*#*"),
    ("RedMagic DIAG Code", "*#7678#"),
)


class WorkView(QStackedWidget):
    """Asks for a phone; once there is work, shows its lines instead."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._fresh = False
        picture = QLabel()
        picture.setPixmap(connect_picture())
        title = QLabel(tr("connect_title"))
        title.setObjectName("ConnectTitle")
        steps = QLabel(tr("connect_steps"))
        steps.setObjectName("ConnectSteps")
        idle = QWidget()
        idle.setObjectName("WorkIdle")
        layout = QVBoxLayout(idle)
        layout.setSpacing(10)
        layout.addStretch()
        for label in (picture, title, steps):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(label)
        layout.addStretch()
        self.view = QPlainTextEdit()
        self.view.setObjectName("WorkLog")
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(3000)
        self.addWidget(idle)
        self.addWidget(self.view)

    def begin(self) -> None:
        """The next line starts a new job; until then the last one stays readable."""
        self._fresh = True

    def append(self, text: str) -> None:
        """Lines may also be separated by ' | ', as in the one-line log."""
        if self._fresh:
            self.view.clear()
            self._fresh = False
        for line in text.replace(" | ", "\n").splitlines():
            name, colon, value = line.partition(": ")
            if colon and value and len(name) < 32:
                self.view.appendHtml(
                    f'<span style="color:#94a3b8">{escape(name)}:</span> '
                    f'<b style="color:#f8fafc">{escape(value)}</b>'
                )
            else:
                self.view.appendPlainText(line)
        self.setCurrentWidget(self.view)

    def reset(self) -> None:
        self.view.clear()
        self.setCurrentIndex(0)


class Console(QFrame):
    """Dark timed live console + Dial DIAG Codes quick reference + inline confirmation bar."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Console")
        self._on_yes: Callable[[], None] | None = None

        self.live_tab_button = QPushButton(icon("logs"), tr("console_tab_live"))
        self.live_tab_button.setIconSize(QSize(14, 14))
        self.live_tab_button.setObjectName("SubTab")
        self.live_tab_button.setCheckable(True)
        self.live_tab_button.setChecked(True)

        self.diag_tab_button = QPushButton(icon("phone"), tr("console_tab_diag"))
        self.diag_tab_button.setIconSize(QSize(14, 14))
        self.diag_tab_button.setObjectName("SubTab")
        self.diag_tab_button.setCheckable(True)

        tab_grp = QButtonGroup(self)
        tab_grp.setExclusive(True)
        tab_grp.addButton(self.live_tab_button)
        tab_grp.addButton(self.diag_tab_button)

        self.clear_button = QPushButton(icon("trash"), tr("clear_log"))
        self.clear_button.setIconSize(QSize(14, 14))
        self.clear_button.setObjectName("Quiet")

        head = QFrame()
        head.setObjectName("ConsoleHead")
        row = QHBoxLayout(head)
        row.setContentsMargins(6, 3, 6, 3)
        row.setSpacing(6)
        row.addWidget(self.live_tab_button)
        row.addWidget(self.diag_tab_button)
        row.addStretch(1)
        row.addWidget(self.clear_button)

        self.view = QPlainTextEdit()
        self.view.setObjectName("ConsoleView")
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(1000)
        self.view.setMinimumHeight(40)
        self.clear_button.clicked.connect(self.view.clear)

        self.diag_scroll = self._build_diag_panel()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.view)
        self.stack.addWidget(self.diag_scroll)

        self.live_tab_button.clicked.connect(lambda: self.stack.setCurrentWidget(self.view))
        self.diag_tab_button.clicked.connect(lambda: self.stack.setCurrentWidget(self.diag_scroll))

        self.question = QLabel()
        self.question.setWordWrap(True)
        self.yes_button = QPushButton(tr("yes"))
        self.yes_button.setObjectName("StartBtn")
        self.yes_button.clicked.connect(lambda: self._answer(True))
        self.no_button = QPushButton(tr("no"))
        self.no_button.clicked.connect(lambda: self._answer(False))
        self.bar = QFrame()
        self.bar.setObjectName("Ask")
        ask = QHBoxLayout(self.bar)
        ask.setContentsMargins(10, 4, 8, 4)
        ask.addWidget(self.question, 1)
        ask.addWidget(self.yes_button)
        ask.addWidget(self.no_button)
        self.bar.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(head)
        layout.addWidget(self.stack, 1)
        layout.addWidget(self.bar)

    def _build_diag_panel(self) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        vbox = QVBoxLayout(inner)
        vbox.setContentsMargins(6, 6, 6, 6)
        vbox.setSpacing(4)
        for brand_name, code_str in DIAG_CODES_REFERENCE:
            card = QFrame()
            card.setObjectName("DiagCard")
            row = QHBoxLayout(card)
            row.setContentsMargins(8, 4, 8, 4)
            row.setSpacing(8)
            lbl_b = QLabel(brand_name)
            lbl_b.setStyleSheet("color: #38bdf8; font-weight: 700; font-size: 12px;")
            lbl_c = QLabel(code_str)
            lbl_c.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lbl_c.setStyleSheet("color: #f1f5f9; font-family: Consolas, monospace; font-size: 12px;")
            row.addWidget(lbl_b)
            row.addStretch(1)
            row.addWidget(lbl_c)
            vbox.addWidget(card)
        vbox.addStretch(1)
        scroll.setWidget(inner)
        return scroll

    def say(self, text: str, kind: str = "INFO") -> None:
        mark, color = _KINDS[kind]
        self.view.appendHtml(
            f'<span style="color:#38bdf8">[{datetime.now():%H:%M:%S}]</span> '
            f'<span style="color:{mark}"><b>{kind}</b></span> '
            f'<span style="color:{color}">: {escape(text)}</span>'
        )

    def ask(self, question: str, on_yes: Callable[[], None]) -> None:
        """Nothing happens to the phone unless Yes is clicked."""
        self.live_tab_button.setChecked(True)
        self.stack.setCurrentWidget(self.view)
        self._on_yes = on_yes
        self.question.setText(question)
        self.bar.show()
        self.no_button.setFocus()

    def withdraw(self) -> None:
        """Another phone or another job: an old Yes must not count for it."""
        self._on_yes = None
        self.bar.hide()

    def _answer(self, accepted: bool) -> None:
        action = self._on_yes
        self.withdraw()
        if accepted and action is not None:
            action()
