"""Data wipe for a phone stuck at its logo, off the UI thread.

``run_wipe`` has no Qt dependency, so it is testable without PySide6.
"""

from collections.abc import Callable

from sryatool.engines.mtk_engine import ProgressCallback, WipeResult
from sryatool.ui.present import wipe_result_lines
from sryatool.ui.strings import tr

try:
    from PySide6.QtCore import QObject, Signal, Slot
except ImportError:  # the synchronous core stays usable without Qt
    QObject = None


def run_wipe(engine, names: list[str], on_progress: ProgressCallback,
             on_line: Callable[[str], None]) -> WipeResult:
    """Erase ``names`` and log the outcome; never raises.

    ``on_progress`` gets the partition being erased and the overall percentage.
    """
    def overall(name: str, pct: int) -> None:
        on_progress(name, (100 * names.index(name) + pct) // len(names))

    on_line(f"{tr('wipe_started')}: {', '.join(names)}")
    try:
        result = engine.wipe(names, overall)
    except Exception as exc:
        result = WipeResult(False, [], str(exc) or type(exc).__name__)
    if result.ok and names:
        on_progress(result.erased[-1], 100)  # skipped ones never report
    for text in wipe_result_lines(result):
        on_line(text)
    return result


if QObject is not None:

    class WipeWorker(QObject):
        """Run one wipe on whichever thread this object is moved to."""

        progress = Signal(str, int)
        line = Signal(str)
        finished = Signal(object)  # WipeResult

        def __init__(self, engine, names: list[str]):
            super().__init__()  # no parent, or moveToThread would fail
            self._engine = engine
            self._names = list(names)

        @Slot()
        def run(self) -> None:
            self.finished.emit(run_wipe(
                self._engine, self._names,
                on_progress=self.progress.emit, on_line=self.line.emit))
