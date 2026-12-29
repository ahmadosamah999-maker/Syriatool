"""Guarded Unisoc / Spreadtrum (SPD) service engine: info, backup, and safe erase.

Protects boot and NV identity partitions (splloader, uboot, fixnv1/2,
runtimenv1/2, prodnv) against erasing while supporting full NV/partition
backups and verified FRP/cache/userdata resets.
"""

import contextlib
import os
import re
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

    def wipe(self, names: list[str], progress_cb: ProgressCallback) -> WipeResult:
        return wipe_partitions(self._backend, names, progress_cb, "spd")
