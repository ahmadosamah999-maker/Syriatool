"""Qualcomm EDL rawprogram*.xml flashing orchestration with DeviceLockManager & VerificationReportStore.

``run_qcom_flash`` has no Qt dependency so it is fully unit-testable without PySide6.
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone

from sryatool.core.job_manager import (
    DeviceBusyError,
    DeviceLockManager,
    VerificationReport,
    VerificationReportStore,
)
from sryatool.engines.mtk_engine import FlashResult, ProgressCallback
from sryatool.ui.present import result_lines
from sryatool.ui.strings import tr

try:
    from PySide6.QtCore import QObject, Signal, Slot
except ImportError:
    QObject = None

LineCallback = Callable[[str], None]


def run_qcom_flash(
    engine,
    xml_path: str,
    firmware_dir: str,
    selected_labels: list[str] | None,
    on_progress: ProgressCallback,
    on_line: LineCallback,
    *,
    lock_manager: DeviceLockManager | None = None,
    report_store: VerificationReportStore | None = None,
    device_key: str = "qcom:default",
) -> FlashResult:
    """Flash non-protected Qualcomm partitions from rawprogram*.xml under DeviceLockManager."""
    job_id = f"QFL-{uuid.uuid4().hex[:8].upper()}"
    started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    t0 = time.monotonic()

    def _finish(result: FlashResult) -> FlashResult:
        for text in result_lines(result):
            on_line(text)
        if report_store is not None:
            evidence = (
                f"SHA-256 read-back verified ({len(result.written)} partitions: {', '.join(result.written)})"
                if result.ok and result.written
                else ""
            )
            report_store.save(
                VerificationReport(
                    job_id=job_id,
                    operation="Qualcomm EDL XML Flash",
                    platform="qcom",
                    device_key=device_key,
                    connection_mode="QUALCOMM_EDL",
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
            on_line(f"{tr('flash_started')}: {os.path.basename(xml_path)}")
            result = engine.flash_rawprogram(xml_path, firmware_dir, selected_labels, on_progress)
            if result.skipped:
                on_line(f"{tr('flash_skipped')}: {', '.join(result.skipped)}")
            return _finish(result)
    except DeviceBusyError as exc:
        return _finish(FlashResult(False, [], str(exc)))
    except Exception as exc:
        return _finish(FlashResult(False, [], f"{tr('flash_crashed')}: {str(exc) or type(exc).__name__}"))


@dataclass(frozen=True)
class QcomFlashParams:
    xml_path: str
    firmware_dir: str
    selected_labels: list[str]
    lock_manager: DeviceLockManager | None = None
    report_store: VerificationReportStore | None = None
    device_key: str = "qcom:default"


if QObject is not None:

    class QcomFlashWorker(QObject):
        progress = Signal(str, int)
        line = Signal(str)
        finished = Signal(object)  # FlashResult

        def __init__(self, engine, params: QcomFlashParams):
            super().__init__()
            self._engine = engine
            self._params = params

        @Slot()
        def run(self) -> None:
            p = self._params
            self.finished.emit(
                run_qcom_flash(
                    self._engine,
                    p.xml_path,
                    p.firmware_dir,
                    p.selected_labels,
                    on_progress=self.progress.emit,
                    on_line=self.line.emit,
                    lock_manager=p.lock_manager,
                    report_store=p.report_store,
                    device_key=p.device_key,
                )
            )
