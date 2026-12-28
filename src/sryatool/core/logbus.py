"""Application-wide live log channel."""

from PySide6.QtCore import QObject, Signal


class LogBus(QObject):
    """Relay log lines to whoever is connected to ``message``.

    Lines are not stored, so connect before logging.
    """

    message = Signal(str)

    def log(self, msg: str) -> None:
        self.message.emit(msg)
