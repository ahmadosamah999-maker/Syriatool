"""Guarded Unisoc / Spreadtrum (SPD) service engine: info, backup, and safe erase.

Protects boot and NV identity partitions (splloader, uboot, fixnv1/2,
runtimenv1/2, prodnv) against erasing while supporting full single-session
NV/partition backups and verified FRP/cache/userdata resets.
"""

import contextlib
import os
import re
from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from sryatool.core.types import DeviceInfo, DeviceMode, Partition
from sryatool.engines.mtk_engine import (
    BackupResult,
    ProgressCallback,
    ReadCancelled,
    WipeResult,
    phone_partitions,
    wipe_partitions,
    wipe_problem,
)
from sryatool.ui.strings import tr

_SAFE_NAME = re.compile(r"[A-Za-z0-9_-]+")


class SpdBackend(Protocol):
    writing_enabled: bool

    def read_info(self) -> dict:
        """Return chipset/storage summary for the connected SPD device."""

    def list_partitions(self) -> dict[str, tuple[int, int]]:
        """Return name -> (start, size) in bytes, from the phone's own table."""

    def read_partition(self, name: str, out_path: str, progress_cb: ProgressCallback) -> None:
        """Dump the whole partition to ``out_path``."""

    def erasable(self, names: list[str]) -> list[str]:
        """Return those the phone has; raise if erasing any is not allowed."""

    def erase_partition(self, name: str, progress_cb: ProgressCallback) -> None:
        """Erase the whole partition and check that it is blank."""


class SpdEngine:
    def __init__(self, backend: SpdBackend):
        self._backend = backend

    @property
    def writing_enabled(self) -> bool:
        return getattr(self._backend, "writing_enabled", False)

    @property
    def supports_single_session_wipe(self) -> bool:
        return getattr(self._backend, "wipe_session", None) is not None

    def read_info(self) -> DeviceInfo:
        info = DeviceInfo(mode=DeviceMode.SPD_DOWNLOAD)
        try:
            details = dict(self._backend.read_info())
        except ReadCancelled:
            info.extra = {"status": "cancelled"}
            return info
        except Exception as exc:
            info.extra = {"status": "error", "error": str(exc) or type(exc).__name__}
            return info
        info.chipset = details.pop("chipset", None)
        info.storage = details.pop("storage", None)
        info.extra = details
        return info

    def cancel_read(self) -> None:
        stop = getattr(self._backend, "cancel_read", None)
        if stop is not None:
            stop()

    def list_partitions(self) -> list[Partition]:
        return phone_partitions(self._backend)

    def backup(
        self,
        partitions: list[Partition],
        selected_names: list[str],
        out_dir: str,
        progress_cb: ProgressCallback,
    ) -> BackupResult:
        """Dump selected SPD partitions (including NV backups) into a timestamped folder."""
        saved: list[str] = []
        current = None
        try:
            plan = [p for p in partitions if p.name in selected_names]
            unknown = set(selected_names) - {p.name for p in partitions}
            if unknown:
                return BackupResult(False, saved, f"unknown partitions: {', '.join(sorted(unknown))}")
            if not plan:
                return BackupResult(False, saved, "nothing selected to back up")
            unsafe = [p.name for p in plan if not _SAFE_NAME.fullmatch(p.name)]
            if unsafe:
                return BackupResult(False, saved, f"unsafe partition name: {', '.join(unsafe)}")
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            folder = os.path.join(out_dir, f"spd_backup_{stamp}")
            os.makedirs(folder, exist_ok=True)

            batch_read = getattr(self._backend, "read_partitions", None)
            if batch_read is not None:
                items = [(p.name, os.path.join(folder, f"{p.name}.bin.part")) for p in plan]
                current = ", ".join(p.name for p in plan)
                try:
                    done = batch_read(items, progress_cb)
                    if done is False:
                        raise RuntimeError("the device returned no dump")
                    for part, (_name, partial) in zip(plan, items):
                        path = os.path.join(folder, f"{part.name}.bin")
                        if not os.path.isfile(partial) or not os.path.getsize(partial):
                            raise RuntimeError(f"the device returned no dump for {part.name}")
                        os.replace(partial, path)
                        saved.append(path)
                finally:
                    for _name, partial in items:
                        with contextlib.suppress(FileNotFoundError):
                            os.unlink(partial)
            else:
                for part in plan:
                    current = part.name
                    path = os.path.join(folder, f"{part.name}.bin")
                    partial = f"{path}.part"
                    try:
                        done = self._backend.read_partition(part.name, partial, progress_cb)
                        if done is False or not os.path.isfile(partial) or not os.path.getsize(partial):
                            raise RuntimeError("the device returned no dump")
                        os.replace(partial, path)
                    finally:
                        with contextlib.suppress(FileNotFoundError):
                            os.unlink(partial)
                    saved.append(path)
        except ReadCancelled:
            return BackupResult(False, saved, tr("status_cancelled"))
        except Exception as exc:
            where = f"backup of {current} failed" if current else "backup failed"
            return BackupResult(False, saved, f"{where}: {str(exc) or type(exc).__name__}")
        return BackupResult(True, saved)

    def wipe_session(
        self,
        names: list[str],
        progress_cb: ProgressCallback,
        before_erase: Callable[[list[str]], bool] | None = None,
    ) -> WipeResult:
        """Single-session SPD wipe (partition_list + commit + erase + blank verify)."""
        problem = wipe_problem(names, "spd")
        if problem:
            return WipeResult(False, [], problem, [])
        session_fn = getattr(self._backend, "wipe_session", None)
        if session_fn is None:
            return self.wipe(names, progress_cb)
        try:
            erased, skipped = session_fn(list(names), progress_cb, before_erase=before_erase)
            if not erased:
                return WipeResult(False, [], "nothing to erase: no such partition on this phone", skipped)
            return WipeResult(True, erased, skipped=skipped)
        except ReadCancelled:
            raise
        except Exception as exc:
            return WipeResult(False, [], f"erasing failed: {str(exc) or type(exc).__name__}")

    def wipe(self, names: list[str], progress_cb: ProgressCallback) -> WipeResult:
        if self.supports_single_session_wipe:
            return self.wipe_session(names, progress_cb)
        erase_many = getattr(self._backend, "erase_many", None)
        if erase_many is None:
            return wipe_partitions(self._backend, names, progress_cb, "spd")
        problem = wipe_problem(names, "spd")
        if problem:
            return WipeResult(False, [], problem, [])
        try:
            present = self._backend.erasable(list(names))
            skipped = [name for name in names if name not in present]
            plan = [name for name in names if name in present]
            if not plan:
                return WipeResult(False, [], "nothing to erase: no such partition on this phone", skipped)
            erased = erase_many(plan, progress_cb)
            return WipeResult(True, erased, skipped=skipped)
        except Exception as exc:
            return WipeResult(False, [], f"erasing failed: {str(exc) or type(exc).__name__}")
