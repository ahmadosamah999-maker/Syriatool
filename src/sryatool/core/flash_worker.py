"""Backup-then-flash orchestration, and the Qt worker that runs it off the UI thread.

``run_flash`` has no Qt dependency, so it is testable without PySide6.
"""

from collections.abc import Callable
from dataclasses import dataclass

from sryatool.core.types import Partition
from sryatool.engines.mtk_engine import FlashResult, ProgressCallback
from sryatool.ui.strings import tr

try:
    from PySide6.QtCore import QObject, Signal, Slot
except ImportError:  # the synchronous core stays usable without Qt
    QObject = None

LineCallback = Callable[[str], None]


def run_flash(engine, partitions: list[Partition], selected_names: list[str],
              firmware_dir: str, on_progress: ProgressCallback,
              on_line: LineCallback, allow_protected: bool = False,
              backup_dir: str | None = None) -> FlashResult:
    """Back up (if ``backup_dir`` is given), then flash; never raises.

    Nothing is flashed unless the backup succeeded.
    """
    skipped: list[str] = []
    flashing = False
    try:
        names = [p.name for p in engine.plan_flash(
            partitions, selected_names, allow_protected)]
        skipped = list(dict.fromkeys(
            p.name for p in partitions
            if p.name in selected_names and p.name not in names))
        if skipped:
            on_line(f"{tr('flash_skipped')}: {', '.join(skipped)}")

        if backup_dir:
            on_line(f"{tr('backup_started')}: {', '.join(names)}")
            backup = engine.backup(partitions, names, backup_dir, on_progress)
            if not backup.ok:
                error = f"{tr('backup_failed')}: {backup.error}"
                on_line(error)
                return FlashResult(False, [], error, skipped)
            for path in backup.saved:
                on_line(f"{tr('backup_saved')}: {path}")

        on_line(f"{tr('flash_started')}: {', '.join(names)}")
        flashing = True
        result = engine.flash(partitions, selected_names, firmware_dir,
                              on_progress, allow_protected)
    except Exception as exc:
        # After flash() has started, what reached the device is unknown.
        key = "flash_crashed" if flashing else "flash_not_started"
        result = FlashResult(
            False, [], f"{tr(key)}: {str(exc) or type(exc).__name__}", skipped)

    if result.written:
        on_line(f"{tr('flash_written')}: {', '.join(result.written)}")
    on_line(tr("flash_ok") if result.ok else f"{tr('flash_failed')}: {result.error}")
    return result


@dataclass(frozen=True)
class FlashParams:
    """Arguments of one flash run, copied from the UI before the thread starts."""

    partitions: list[Partition]
    selected_names: list[str]
    firmware_dir: str
    allow_protected: bool = False
    backup_dir: str | None = None


if QObject is not None:

    class FlashWorker(QObject):
        """Run one flash on whichever thread this object is moved to."""

        progress = Signal(str, int)
        line = Signal(str)
        finished = Signal(object)  # FlashResult

        def __init__(self, engine, params: FlashParams):
            super().__init__()  # no parent, or moveToThread would fail
            self._engine = engine
            self._params = params

        @Slot()
        def run(self) -> None:
            p = self._params
            self.finished.emit(run_flash(
                self._engine, p.partitions, p.selected_names, p.firmware_dir,
                on_progress=self.progress.emit, on_line=self.line.emit,
                allow_protected=p.allow_protected, backup_dir=p.backup_dir))
