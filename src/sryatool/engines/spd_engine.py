"""Guarded data wipe for Unisoc (SPD) phones, over an injected backend.

There is no real backend yet: nothing in this project talks to a phone in SPD
download mode, so the app runs without this engine and says so. A backend must
raise on any failure and return only once the operation has completed.
"""

from typing import Protocol

from sryatool.core.types import Partition
from sryatool.engines.mtk_engine import (
    ProgressCallback,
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

    def wipe(self, names: list[str], progress_cb: ProgressCallback) -> WipeResult:
        return wipe_partitions(self._backend, names, progress_cb, "spd")
