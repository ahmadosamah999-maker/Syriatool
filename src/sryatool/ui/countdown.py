"""Drive a progress bar from the time an operation has been running.

The window owns one of these and points its ``tick`` at the Connection box's
bar. ``start`` is called when a device page becomes busy and ``stop`` when it is
free again; between them the bar fills toward :data:`DEADLINE_SECONDS`. The bar
reaching full is only a hint to the technician — each engine's own timeout is
what actually ends an operation.
"""

import time

from PySide6.QtCore import QObject, QTimer, Signal

from sryatool.core.countdown import DEADLINE_SECONDS, elapsed_percent

_TICK_MS = 500


class Countdown(QObject):
    """Emit a rising 0..100 percent while an operation runs; stop when it ends."""

    tick = Signal(int)  # percent, for the progress bar

    def __init__(self, total: float = DEADLINE_SECONDS, parent=None):
        super().__init__(parent)
        self._total = total
        self._started_at: float | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(_TICK_MS)
        self._timer.timeout.connect(self._update)

    @property
    def running(self) -> bool:
        return self._started_at is not None

    def start(self, total: float | None = None) -> None:
        """Begin filling now; ``total`` overrides the deadline for this run."""
        if total is not None:
            self._total = total
        self._started_at = time.monotonic()
        self.tick.emit(0)
        self._timer.start()

    def stop(self) -> None:
        """End the fill; the bar keeps whatever value it reached."""
        self._timer.stop()
        self._started_at = None

    def _update(self) -> None:
        if self._started_at is None:
            return
        percent = elapsed_percent(time.monotonic() - self._started_at, self._total)
        self.tick.emit(percent)
        if percent >= 100:  # full: hold, and let the engine timeout do the ending
            self._timer.stop()
