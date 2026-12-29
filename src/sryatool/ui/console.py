"""The two places that report work: the Connection box and the console below."""

from collections.abc import Callable
from datetime import datetime
from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from sryatool.ui.icons import connect_picture, icon
from sryatool.ui.strings import tr

_KINDS = {"INFO": ("#58d8d0", "#eaf1fb"), "OK": ("#5be36a", "#7beb6e"),
          "WARN": ("#ffb84d", "#ffd89a"), "ERROR": ("#ff6b6b", "#ffb3b3")}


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
        layout.setSpacing(12)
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
        """Lines may also be separated by " | ", as in the one-line log."""
        if self._fresh:
            self.view.clear()
            self._fresh = False
        for line in text.replace(" | ", "\n").splitlines():
            name, colon, value = line.partition(": ")
            if colon and value and len(name) < 32:
                self.view.appendHtml(
                    # The mark after the colon keeps 2024-05-01 and 84% in order.
                    f'<p dir="ltr" style="margin:0"><span style="color:#5b6c88">'
                    f'{escape(name)}:\u200e</span> '
                    f'<b style="color:#0660bf">{escape(value)}</b></p>')
            elif line.endswith("]") and not colon:  # the title of a read
                self.view.appendHtml(
                    f'<b style="color:#0a4ba0; font-size:17px">{escape(line)}</b>')
            else:
                self.view.appendPlainText(line)
        self.setCurrentWidget(self.view)

    def reset(self) -> None:
        self.view.clear()
        self.setCurrentIndex(0)


class Console(QFrame):
    """Short timed lines, and the questions to answer before a phone is changed."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Console")
        self._on_yes: Callable[[], None] | None = None
        title = QLabel(tr("console"))
        title.setObjectName("ConsoleTitle")
        self.clear_button = QPushButton(icon("trash"), tr("clear_log"))
        self.clear_button.setObjectName("Quiet")
        head = QFrame()
        head.setObjectName("ConsoleHead")
        row = QHBoxLayout(head)
        row.setContentsMargins(12, 4, 6, 4)
        row.addWidget(title, 1)
        row.addWidget(self.clear_button)

        self.view = QPlainTextEdit()
        self.view.setObjectName("ConsoleView")
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(1000)
        self.view.setMinimumHeight(40)
        self.clear_button.clicked.connect(self.view.clear)

        self.question = QLabel()
        self.question.setWordWrap(True)
        self.yes_button = QPushButton(tr("yes"))
        self.yes_button.setObjectName("Primary")
        self.yes_button.clicked.connect(lambda: self._answer(True))
        self.no_button = QPushButton(tr("no"))
        self.no_button.clicked.connect(lambda: self._answer(False))
        self.bar = QFrame()
        self.bar.setObjectName("Ask")
        ask = QHBoxLayout(self.bar)
        ask.setContentsMargins(12, 5, 8, 5)
        ask.addWidget(self.question, 1)
        ask.addWidget(self.yes_button)
        ask.addWidget(self.no_button)
        self.bar.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(head)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.bar)

    def say(self, text: str, kind: str = "INFO") -> None:
        """The first line has the time and the mark; what to do about it goes below."""
        mark, color = _KINDS[kind]
        text, *more = text.splitlines() or [""]
        # Isolated, so Arabic text can't reorder the time and the mark before it.
        self.view.appendHtml(
            f'<span style="color:#3db2f2">[{datetime.now():%H:%M:%S}]</span> '
            f'<span style="color:{mark}">{kind}</span> '
            f'<span style="color:{color}">: \u2068{escape(text)}\u2069</span>')
        for line in more:
            self.view.appendHtml(
                f'<span style="color:#8fd3ff">&nbsp;&nbsp;&nbsp;&nbsp;'
                f'\u2068{escape(line)}\u2069</span>')

    def ask(self, question: str, on_yes: Callable[[], None]) -> None:
        """Nothing happens to the phone unless Yes is clicked."""
        self._on_yes = on_yes
        self.question.setText(question)
        self.bar.show()
        self.no_button.setFocus()

    def withdraw(self) -> None:
        """Another phone or another job: an old Yes must not count for it."""
        self._on_yes = None
        self.bar.hide()

    def _answer(self, yes: bool) -> None:
        action, question = self._on_yes, self.question.text()
        self.withdraw()
        if action is None:
            return
        self.say(f"{question} {tr('yes') if yes else tr('no')}", "OK" if yes else "WARN")
        if yes:
            action()
