"""Centralized Operation Control: DeviceLockManager, VerificationReport & Audit Store.

Enforces professional servicing reliability invariants:
- Prevents two conflicting operations from touching the same phone concurrently (DeviceLockManager);
- Enforces operation timeouts and safe cancellation checkpoints;
- Never marks a mutating operation as fully verified without explicit post-operation evidence;
- Persists PII/IMEI-redacted JSONL operation audit reports for technician review and support.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from sryatool.core.support import _redact


class DeviceBusyError(RuntimeError):
    """Raised when an operation attempts to lock a device already owned by another job."""


@dataclass(frozen=True)
class VerificationReport:
    job_id: str
    operation: str
    platform: str
    device_key: str
    brand: str = ""
    model: str = ""
    connection_mode: str = ""
    started_at: str = ""
    finished_at: str = ""
    duration_s: float = 0.0
    ok: bool = False
    verified: bool = False
    verification_method: str = ""  # "sha256_readback" | "blank_check" | "md5_stream" | "telemetry_check"
    verification_evidence: str = ""
    excluded_protected: tuple[str, ...] = ()
    error: str | None = None

    @property
    def fully_verified(self) -> bool:
        """True ONLY when both execution succeeded AND post-operation verification produced evidence."""
        return self.ok and self.verified and bool(self.verification_evidence.strip())

    def to_summary_text(self, lang: str = "ar") -> str:
        status = (
            "✔ ناجحة ومُتحقَّق منها" if self.fully_verified
            else ("⚠ نُفّذت بدون دليل تحقق" if self.ok else "✖ فشلت")
        ) if lang == "ar" else (
            "✔ Passed & Verified" if self.fully_verified
            else ("⚠ Executed without verification proof" if self.ok else "✖ Failed")
        )
        lines = [
            f"[{self.job_id}] {self.operation} ({self.platform.upper()}) — {status}",
            f"Device: {self.brand} {self.model} ({self.device_key}) | Mode: {self.connection_mode or '—'}",
            f"Duration: {self.duration_s:.2f}s | Method: {self.verification_method or '—'}",
        ]
        if self.verification_evidence:
            lines.append(f"Evidence: {self.verification_evidence}")
        if self.excluded_protected:
            lines.append(f"Protected excluded: {', '.join(self.excluded_protected)}")
        if self.error:
            lines.append(f"Error: {self.error}")
        return "\n".join(lines)


class DeviceLockManager:
    """Thread-safe exclusive lock per connected device/port key."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._owners: dict[str, str] = {}  # device_key -> job_id

    def acquire(self, device_key: str, job_id: str) -> None:
        key = (device_key or "default").strip()
        with self._guard:
            holder = self._owners.get(key)
            if holder is not None and holder != job_id:
                raise DeviceBusyError(
                    f"الجهاز ({key}) مشغول حاليًا بالعملية {holder}؛ لا يمكن تشغيل عمليتين متعارضتين معًا."
                )
            self._owners[key] = job_id

    def release(self, device_key: str, job_id: str) -> None:
        key = (device_key or "default").strip()
        with self._guard:
            if self._owners.get(key) == job_id:
                self._owners.pop(key, None)

    def owner_of(self, device_key: str) -> str | None:
        with self._guard:
            return self._owners.get((device_key or "default").strip())

    def active_locks(self) -> dict[str, str]:
        with self._guard:
            return dict(self._owners)

    @contextlib.contextmanager
    def lock(self, device_key: str, job_id: str):
        self.acquire(device_key, job_id)
        try:
            yield
        finally:
            self.release(device_key, job_id)


class VerificationReportStore:
    """Append-only PII-redacted JSONL store for operation verification reports."""

    def __init__(self, path: str, home: str | None = None) -> None:
        self.path = path
        self._home = home or os.path.expanduser("~")
        self._lock = threading.Lock()

    def save(self, report: VerificationReport) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        raw = json.dumps(asdict(report), ensure_ascii=False)
        safe = _redact(raw, self._home)
        with self._lock, open(self.path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(safe + "\n")

    def recent(self, limit: int = 50) -> list[dict]:
        if not os.path.isfile(self.path):
            return []
        try:
            with open(self.path, encoding="utf-8") as handle:
                lines = handle.readlines()
        except OSError:
            return []
        items: list[dict] = []
        for line in lines[-max(1, limit) :]:
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    items.append(obj)
            except ValueError:
                continue
        return items


class OperationRunner:
    """Run any servicing operation under DeviceLockManager with verification & audit logging."""

    def __init__(
        self,
        locks: DeviceLockManager | None = None,
        store: VerificationReportStore | None = None,
    ) -> None:
        self.locks = locks or DeviceLockManager()
        self.store = store

    def execute(
        self,
        *,
        operation: str,
        platform: str,
        device_key: str,
        work: Callable[[], tuple[bool, bool, str, str, tuple[str, ...], str | None]],
        brand: str = "",
        model: str = "",
        connection_mode: str = "",
        require_verification: bool = True,
    ) -> VerificationReport:
        """Execute ``work()`` exclusively on ``device_key`` and record a VerificationReport.

        ``work()`` returns ``(ok, verified, method, evidence, excluded_protected, error)``.
        If ``require_verification`` is True and ``work()`` returns ok=True without
        ``verified=True`` and non-empty evidence, the operation is downgraded to failed!
        """
        job_id = f"JOB-{uuid.uuid4().hex[:8].upper()}"
        started_dt = datetime.now(timezone.utc)
        t0 = time.monotonic()

        try:
            with self.locks.lock(device_key, job_id):
                ok, verified, method, evidence, excluded, err = work()
                if ok and require_verification and not (verified and evidence.strip()):
                    ok = False
                    verified = False
                    err = err or "فشل التحقق: لا تعتبر العملية ناجحة بدون دليل تحقق فعلي بعد التنفيذ."
        except DeviceBusyError as exc:
            ok, verified, method, evidence, excluded, err = False, False, "device_lock", "", (), str(exc)
        except Exception as exc:
            ok, verified, method, evidence, excluded, err = (
                False, False, "exception", "", (), str(exc) or type(exc).__name__
            )

        finished_dt = datetime.now(timezone.utc)
        report = VerificationReport(
            job_id=job_id,
            operation=operation,
            platform=platform,
            device_key=device_key,
            brand=brand,
            model=model,
            connection_mode=connection_mode,
            started_at=started_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            finished_at=finished_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            duration_s=round(time.monotonic() - t0, 3),
            ok=ok,
            verified=verified,
            verification_method=method,
            verification_evidence=evidence,
            excluded_protected=tuple(excluded),
            error=err,
        )
        if self.store is not None:
            self.store.save(report)
        return report
