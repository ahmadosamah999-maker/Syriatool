"""Read-only backup with DeviceLockManager and VerificationReportStore persistence.

``run_list`` and ``run_backup`` have no Qt dependency, so they are testable
without PySide6; ``ListWorker`` and ``BackupWorker`` run them off the UI thread.
"""

import os
import shutil
import time
import uuid
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sryatool.core.job_manager import (
    DeviceBusyError,
    DeviceLockManager,
    VerificationReport,
    VerificationReportStore,
)
from sryatool.core.types import Partition
from sryatool.engines.mtk_engine import BackupResult, ProgressCallback, ReadCancelled
from sryatool.ui.present import backup_result_lines, size_text
from sryatool.ui.strings import tr

try:
    from PySide6.QtCore import QObject, Signal, Slot
except ImportError:  # the synchronous core stays usable without Qt
    QObject = None

BACKUP_DIR = os.path.join(os.path.expanduser("~"), "Syriatool", "backups")


@dataclass
class ListResult:
    partitions: list[Partition] = field(default_factory=list)
    error: str | None = None


def run_list(engine) -> ListResult:
    """Ask the phone for its partitions; never raises."""
    try:
        return ListResult(engine.list_partitions())
    except ReadCancelled:
        return ListResult(error=tr("status_cancelled"))
    except Exception as exc:
        return ListResult(error=f"{tr('list_failed')}: {_describe(exc)}")


def free_bytes(path: str) -> int:
    """Free space where ``path`` is, or will be created."""
    path = os.path.abspath(path)
    while not os.path.exists(path) and os.path.dirname(path) != path:
        path = os.path.dirname(path)
    return shutil.disk_usage(path).free


def run_backup(engine, partitions: list[Partition], selected_names: list[str],
               out_dir: str, on_progress: ProgressCallback,
               on_line: Callable[[str], None], free_space=free_bytes,
               *, lock_manager: DeviceLockManager | None = None,
               report_store: VerificationReportStore | None = None,
               platform: str = "mtk",
               device_key: str | None = None) -> BackupResult:
    """Save the selection under ``out_dir`` under DeviceLockManager; never raises.

    ``on_progress`` gets the partition being read and the overall percentage.
    """
    job_id = f"BKP-{uuid.uuid4().hex[:8].upper()}"
    started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    t0 = time.monotonic()
    key = device_key or f"{platform}:default"

    sizes = {p.name: p.size for p in partitions if p.name in selected_names}
    total = sum(sizes.values())
    finished: set[str] = set()

    def overall(name: str, pct: int) -> None:
        clamped = max(0, min(100, pct))
        if total <= 0:
            done_count = len(finished - {name})
            count = max(1, len(sizes))
            on_progress(name, int(100 * (done_count + clamped / 100) / count))
        else:
            done = sum(sizes[n] for n in finished if n != name)
            on_progress(name, int(100 * (done + sizes.get(name, 0) * clamped / 100) / total))
        if clamped >= 100:
            finished.add(name)

    guard = lock_manager.lock(key, job_id) if lock_manager is not None else nullcontext()
    try:
        with guard:
            free = free_space(out_dir)
            if free < total:
                result = BackupResult(False, [], (
                    f"{tr('disk_full')} ({size_text(total)} / {size_text(free)})"))
            else:
                on_line(f"{tr('backup_started')}: {', '.join(sizes)} ({size_text(total)})")
                result = engine.backup(partitions, selected_names, out_dir, overall)
    except DeviceBusyError as exc:
        result = BackupResult(False, [], str(exc))
    except Exception as exc:
        result = BackupResult(False, [], _describe(exc))

    for path in result.saved:
        on_line(f"{tr('backup_saved')}: {path}")
    for text in backup_result_lines(result):
        on_line(text)

    if report_store is not None:
        evidence = (
            f"Saved {len(result.saved)} verified backup image(s)"
            if result.ok and result.saved
            else ""
        )
        report_store.save(
            VerificationReport(
                job_id=job_id,
                operation="Partition Backup",
                platform=platform,
                device_key=key,
                connection_mode=platform.upper(),
                started_at=started_at,
                finished_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                duration_s=round(time.monotonic() - t0, 3),
                ok=result.ok,
                verified=bool(result.ok and result.saved),
                verification_method="file_size_check",
                verification_evidence=evidence,
                error=result.error,
            )
        )
    return result


def _describe(exc: Exception) -> str:
    return str(exc) or type(exc).__name__


if QObject is not None:

    class ListWorker(QObject):
        """Run ``run_list`` on whichever thread this object is moved to."""

        finished = Signal(object)  # ListResult

        def __init__(self, engine):
            super().__init__()  # no parent, or moveToThread would fail
            self._engine = engine

        @Slot()
        def run(self) -> None:
            self.finished.emit(run_list(self._engine))

    class BackupWorker(QObject):
        """Run one backup on whichever thread this object is moved to."""

        progress = Signal(str, int)
        line = Signal(str)
        finished = Signal(object)  # BackupResult

        def __init__(self, engine, partitions: list[Partition],
                     selected_names: list[str], out_dir: str,
                     *, lock_manager: DeviceLockManager | None = None,
                     report_store: VerificationReportStore | None = None,
                     platform: str = "mtk"):
            super().__init__()
            self._engine = engine
            self._args = (list(partitions), list(selected_names), out_dir)
            self._lock_manager = lock_manager
            self._report_store = report_store
            self._platform = platform

        @Slot()
        def run(self) -> None:
            self.finished.emit(run_backup(
                self._engine, *self._args,
                on_progress=self.progress.emit, on_line=self.line.emit,
                lock_manager=self._lock_manager, report_store=self._report_store,
                platform=self._platform))
