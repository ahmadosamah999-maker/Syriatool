"""Backup-then-flash orchestration with DeviceLockManager, Sparse pre-flight & VerificationReportStore.

``run_flash`` has no Qt dependency, so it is testable without PySide6.
"""

import os
import time
import uuid
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone

from sryatool.core.backup_worker import free_bytes
from sryatool.core.job_manager import (
    DeviceBusyError,
    DeviceLockManager,
    VerificationReport,
    VerificationReportStore,
)
from sryatool.core.sparse_image import SparseImageError, is_sparse_file, parse_sparse_image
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


def _sparse_problems(plan: list[Partition], firmware_dir: str) -> list[str]:
    """Validate Android Sparse headers and unpacked sizes BEFORE backup or flashing."""
    problems: list[str] = []
    for part in plan:
        if not part.file_name:
            continue
        img_path = os.path.join(firmware_dir, part.file_name)
        if not os.path.isfile(img_path) or not is_sparse_file(img_path):
            continue
        try:
            sp = parse_sparse_image(img_path)
            if part.size > 0 and sp.unpacked_size > part.size:
                problems.append(
                    f"{part.name}: حجم صورة Sparse بعد فك الضغط ({size_text(sp.unpacked_size)}) "
                    f"أكبر من حجم القسم ({size_text(part.size)})"
                )
        except SparseImageError as exc:
            problems.append(f"{part.name}: صورة Android Sparse تالفة ({exc})")
    return problems


def run_flash(engine, partitions: list[Partition], selected_names: list[str],
              firmware_dir: str, on_progress: ProgressCallback,
              on_line: LineCallback, *, platform: str | None,
              backup_dir: str | None = None,
              lock_manager: DeviceLockManager | None = None,
              report_store: VerificationReportStore | None = None,
              device_key: str = "mtk:default") -> FlashResult:
    """Back up (if ``backup_dir`` is given), then flash under DeviceLockManager; never raises.

    Validates images, Android Sparse headers, chip match, and free space BEFORE touching
    the phone, and records a PII-redacted VerificationReport into ``report_store``.
    """
    job_id = f"FLS-{uuid.uuid4().hex[:8].upper()}"
    started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    t0 = time.monotonic()
    skipped: list[str] = []
    flashing = False

    def _finish(result: FlashResult) -> FlashResult:
        if report_store is not None:
            evidence = (
                f"SHA-256 read-back verified ({len(result.written)} partitions: {', '.join(result.written)})"
                if result.ok and result.written
                else ""
            )
            report_store.save(
                VerificationReport(
                    job_id=job_id,
                    operation="MTK Scatter Flash",
                    platform="mtk",
                    device_key=device_key,
                    connection_mode=f"MTK ({platform or '?'})",
                    started_at=started_at,
                    finished_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    duration_s=round(time.monotonic() - t0, 3),
                    ok=result.ok,
                    verified=bool(result.ok and result.written),
                    verification_method="sha256_readback" if result.ok else "preflight_or_write",
                    verification_evidence=evidence,
                    excluded_protected=tuple(result.skipped),
                    error=result.error,
                )
            )
        return result

    guard = lock_manager.lock(device_key, job_id) if lock_manager is not None else nullcontext()
    try:
        with guard:
            plan = engine.plan_flash(partitions, selected_names)
            names = [p.name for p in plan]
            skipped = list(dict.fromkeys(
                p.name for p in partitions
                if p.name in selected_names and p.name not in names))
            if skipped:
                on_line(f"{tr('flash_skipped')}: {', '.join(skipped)}")

            problems = validate_images(plan, firmware_dir) + _sparse_problems(plan, firmware_dir)
            if problems:
                result = FlashResult(False, [], "; ".join(problems), skipped)
                on_line(result_lines(result)[0])
                return _finish(result)

            if backup_dir:
                problem = engine.flash_problem(
                    partitions, selected_names, firmware_dir, platform)
                needed, free = sum(p.size for p in plan), free_bytes(backup_dir)
                if not problem and free < needed:
                    problem = f"{tr('disk_full')} ({size_text(needed)} / {size_text(free)})"
                if problem:
                    result = FlashResult(False, [], problem, skipped)
                    on_line(result_lines(result)[0])
                    return _finish(result)
                on_line(f"{tr('backup_started')}: {', '.join(names)}")
                backup = engine.backup(partitions, names, backup_dir, on_progress)
                if not backup.ok:
                    error = f"{tr('backup_failed')}: {backup.error}"
                    on_line(error)
                    return _finish(FlashResult(False, [], error, skipped))
                for path in backup.saved:
                    on_line(f"{tr('backup_saved')}: {path}")

            on_line(f"{tr('flash_started')}: {', '.join(names)}")
            flashing = True
            result = engine.flash(
                partitions, selected_names, firmware_dir, on_progress, platform=platform)
    except DeviceBusyError as exc:
        result = FlashResult(False, [], str(exc), skipped)
    except Exception as exc:
        # After flash() has started, what reached the device is unknown.
        key = "flash_crashed" if flashing else "flash_not_started"
        result = FlashResult(
            False, [], f"{tr(key)}: {str(exc) or type(exc).__name__}", skipped)

    for text in result_lines(result):
        on_line(text)
    return _finish(result)


@dataclass(frozen=True)
class FlashParams:
    """Arguments of one flash run, copied from the UI before the thread starts."""

    partitions: list[Partition]
    selected_names: list[str]
    firmware_dir: str
    platform: str | None = None  # from the scatter; None is refused
    backup_dir: str | None = None
    lock_manager: DeviceLockManager | None = None
    report_store: VerificationReportStore | None = None
    device_key: str = "mtk:default"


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
                platform=p.platform, backup_dir=p.backup_dir,
                lock_manager=p.lock_manager, report_store=p.report_store,
                device_key=p.device_key))
