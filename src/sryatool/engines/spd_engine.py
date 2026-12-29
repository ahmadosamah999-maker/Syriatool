"""Information, restarts, backup and guarded data wipe for Unisoc (SPD) phones, over an injected backend.

The only real backend, spd_backend, reads: it backs up but can't erase, so erasing
stays locked. A backend that erases must raise on any failure and return only once the
operation has completed.
"""

from collections.abc import Callable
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


class SpdBackend(Protocol):
    writing_enabled: bool  # False until erasing is validated on a real phone

    def list_partitions(self) -> dict[str, tuple[int, int]]:
        """Return name -> (start, size) in bytes, from the phone's own table."""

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

    def list_partitions(self) -> list[Partition]:
        return phone_partitions(self._backend)

    def backup_problem(self) -> str:
        """Which of the technician's files is missing; "" if a backup can start."""
        problem = getattr(self._backend, "problem", None)
        return problem() if problem else ""

    def diag_problem(self) -> str:
        """Like ``backup_problem``, for ``connect_diag``, which needs no FDL."""
        return self._backend.problem(tool_only=True)

    @property
    def recovery_enabled(self) -> bool:
        return getattr(self._backend, "allow_recovery", False)

    def read_info(self, stopped: Callable[[], bool]) -> DeviceInfo:
        """Wait for the phone, read what it tells and restart it; never raises."""
        return self._info(self._backend.read_info, stopped)

    def connect_diag(self, stopped: Callable[[], bool]) -> DeviceInfo:
        """Bring a phone into download mode over its diag port; never raises."""
        return self._info(self._backend.connect_diag, stopped)

    @staticmethod
    def _info(read, stopped) -> DeviceInfo:
        info = DeviceInfo(DeviceMode.SPD_DOWNLOAD)
        try:
            details = dict(read(stopped))
        except ReadCancelled:
            info.extra = {"status": "cancelled"}
        except Exception as exc:
            info.extra = {"status": "error", "error": str(exc) or type(exc).__name__}
        else:
            info.storage, info.extra = details.pop("storage", None), details
        return info

    def restart(self, recovery: bool, stopped: Callable[[], bool]) -> None:
        """Raises if the phone did not accept it, or ReadCancelled if stopped."""
        self._backend.restart(recovery, stopped)

    def backup(self, names: list[str], out_dir: str, on_line: Callable[[str], None],
               on_progress: Callable[[int], None],
               stopped: Callable[[], bool]) -> BackupResult:
        """Wait for the phone and save the partitions it has; reading only."""
        return self._backend.backup(names, out_dir, on_line, on_progress, stopped)

    def wipe(self, names: list[str], progress_cb: ProgressCallback) -> WipeResult:
        return wipe_partitions(self._backend, names, progress_cb, "spd")
