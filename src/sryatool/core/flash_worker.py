"""Backup-then-flash orchestration, and the Qt worker that runs it off the UI thread.

``run_flash`` has no Qt dependency, so it is testable without PySide6.
"""

from collections.abc import Callable
from dataclasses import dataclass

from sryatool.core.backup_worker import free_bytes
from sryatool.core.maintenance_service import CancelToken
from sryatool.core.types import Partition
from sryatool.engines.mtk_engine import FlashResult, ProgressCallback
from sryatool.scatter.parser import validate_images
from sryatool.ui.present import result_lines, size_text
from sryatool.ui.strings import tr

try:
    from PySide6.QtCore import QObject, Signal, Slot
except ImportError:  # the synchronous core stays usable without Qt
    QObject = None

LineCallback = Callable[[str], None]


def run_flash(engine, partitions: list[Partition], selected_names: list[str],
              firmware_dir: str, on_progress: ProgressCallback,
              on_line: LineCallback, *, platform: str | None,
              backup_dir: str | None = None,
              may_start: Callable[[], bool] = lambda: True) -> FlashResult:
    """Back up (if ``backup_dir`` is given), then flash; never raises.

    Whatever would stop the flash is looked for first, on the phone too, so it fails
    before a long dump. Nothing is flashed unless the backup succeeded. ``may_start``
    is asked before the backup and again before the first write; False ends it.
    """
    skipped: list[str] = []
    flashing = False
    try:
        plan = engine.plan_flash(partitions, selected_names)
        names = [p.name for p in plan]
        skipped = list(dict.fromkeys(
            p.name for p in partitions
            if p.name in selected_names and p.name not in names))
        if skipped:
            on_line(f"{tr('flash_skipped')}: {', '.join(skipped)}")

        problems = validate_images(plan, firmware_dir)
        if problems:
            result = FlashResult(False, [], "; ".join(problems), skipped)
            on_line(result_lines(result)[0])
            return result

        if backup_dir:
            problem = engine.flash_problem(
                partitions, selected_names, firmware_dir, platform)
            needed, free = sum(p.size for p in plan), free_bytes(backup_dir)
            if not problem and free < needed:
                problem = f"{tr('disk_full')} ({size_text(needed)} / {size_text(free)})"
            if not problem and not may_start():
                problem = tr("status_cancelled")
            if problem:
                result = FlashResult(False, [], problem, skipped)
                on_line(result_lines(result)[0])
                return result
            on_line(f"{tr('backup_started')}: {', '.join(names)}")
            backup = engine.backup(partitions, names, backup_dir, on_progress)
            if not backup.ok:
                error = f"{tr('backup_failed')}: {backup.error}"
                result = FlashResult(False, [], error, skipped)
                on_line(result_lines(result)[0])
                return result
            for path in backup.saved:
                on_line(f"{tr('backup_saved')}: {path}")

        on_line(f"{tr('flash_started')}: {', '.join(names)}")
        flashing = True
        result = engine.flash(
            partitions, selected_names, firmware_dir, on_progress, platform=platform,
            may_start=may_start)
    except Exception as exc:
        # After flash() has started, what reached the device is unknown.
        key = "flash_crashed" if flashing else "flash_not_started"
        result = FlashResult(
            False, [], f"{tr(key)}: {str(exc) or type(exc).__name__}", skipped)

    for text in result_lines(result):
        on_line(text)
    return result


@dataclass(frozen=True)
class FlashParams:
    """Arguments of one flash run, copied from the UI before the thread starts."""

    partitions: list[Partition]
    selected_names: list[str]
    firmware_dir: str
    platform: str | None = None  # from the scatter; None is refused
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
            self._token = CancelToken()

        def cancel(self) -> bool:
            """Called from the UI thread; False once the phone is being written."""
            if not self._token.cancel():
                return False
            self._engine.cancel_read()
            return True

        @Slot()
        def run(self) -> None:
            p = self._params
            self.finished.emit(run_flash(
                self._engine, p.partitions, p.selected_names, p.firmware_dir,
                on_progress=self.progress.emit, on_line=self.line.emit,
                platform=p.platform, backup_dir=p.backup_dir,
                may_start=self._token.commit))
