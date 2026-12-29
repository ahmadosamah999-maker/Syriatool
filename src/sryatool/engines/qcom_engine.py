"""Guarded Qualcomm EDL 9008 service engine: Sahara info, EFS/partition backup & safe erase.

Strictly fail-closed on writing and protects all Qualcomm EFS/modem/boot partitions
(modemst1/2, fsg, fsc, persist, xbl, sbl1, tz, rpm, hyp, devinfo, etc.) while
supporting read-only backups and verified FRP/cache/userdata resets.
"""

from __future__ import annotations

import contextlib
import os
import re
from datetime import datetime
from typing import Protocol

from sryatool.core.types import DeviceInfo, DeviceMode, Partition
from sryatool.engines.mtk_engine import (
    BackupResult,
    FlashResult,
    ProgressCallback,
    ReadCancelled,
    WipeResult,
    phone_partitions,
    wipe_partitions,
)
from sryatool.engines.qcom_backend import parse_rawprogram_xml
from sryatool.scatter.parser import is_protected
from sryatool.ui.strings import tr

_SAFE_NAME = re.compile(r"[A-Za-z0-9_-]+")


class QcomBackend(Protocol):
    writing_enabled: bool

    def read_info(self) -> dict:
        """Return chipset/storage/hwid/pk_hash summary for the connected EDL 9008 device."""

    def list_partitions(self) -> dict[str, tuple[int, int]]:
        """Return name -> (start, size) in bytes from the phone's GPT."""

    def read_partition(self, name: str, out_path: str, progress_cb: ProgressCallback) -> None:
        """Dump one partition to ``out_path``."""

    def erasable(self, names: list[str]) -> list[str]:
        """Return those present on the phone; raise if any is protected or disallowed."""

    def erase_partition(self, name: str, progress_cb: ProgressCallback) -> None:
        """Erase one partition and verify blank."""


class QcomEngine:
    def __init__(self, backend: QcomBackend):
        self._backend = backend

    @property
    def writing_enabled(self) -> bool:
        return bool(getattr(self._backend, "writing_enabled", False))

    def read_info(self) -> DeviceInfo:
        info = DeviceInfo(mode=DeviceMode.QUALCOMM_EDL)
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
        """Dump selected Qualcomm partitions (including EFS/modemst/persist backups)."""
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
            folder = os.path.join(out_dir, f"qcom_backup_{stamp}")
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
        """Erase allowed Qualcomm partitions (frp/config/cache/userdata+metadata) with blank check."""
        return wipe_partitions(self._backend, names, progress_cb, "qcom")

    def flash_rawprogram(
        self,
        xml_path: str,
        firmware_dir: str,
        selected_labels: list[str] | None,
        progress_cb: ProgressCallback,
    ) -> FlashResult:
        """Flash non-protected partitions from a Qualcomm rawprogram*.xml with SHA-256 read-back."""
        written: list[str] = []
        skipped: list[str] = []
        if not self.writing_enabled:
            return FlashResult(False, [], "Qualcomm EDL writing is disabled (read-only mode)")
        try:
            with open(xml_path, encoding="utf-8-sig") as handle:
                items = parse_rawprogram_xml(handle.read())
        except Exception as exc:
            return FlashResult(False, [], str(exc) or type(exc).__name__)
        if not items:
            return FlashResult(False, [], "rawprogram XML contains no downloadable partitions")

        wanted = {n.lower() for n in selected_labels} if selected_labels is not None else None
        plan = []
        for item in items:
            if wanted is not None and item.label.lower() not in wanted:
                continue
            if is_protected(item.label, "qcom"):
                if item.label not in skipped:
                    skipped.append(item.label)
                continue
            plan.append(item)
        if not plan:
            return FlashResult(False, [], "no writable partitions selected", skipped)

        # Pre-validate every image on disk BEFORE touching the device
        missing = []
        for item in plan:
            img = os.path.join(firmware_dir, item.filename)
            if not os.path.isfile(img) or os.path.getsize(img) == 0:
                missing.append(f"{item.label}: {item.filename}")
        if missing:
            return FlashResult(False, [], "missing firmware images: " + ", ".join(missing), skipped)

        current = ""
        try:
            for item in plan:
                current = item.label
                img = os.path.join(firmware_dir, item.filename)
                ok = self._backend.write_partition(item.label, img, progress_cb)
                if ok is False:
                    raise RuntimeError(f"write of {item.label} returned failure")
                written.append(item.label)
        except ReadCancelled:
            return FlashResult(False, written, tr("status_cancelled"), skipped)
        except Exception as exc:
            where = f"flashing {current} failed" if current else "flashing failed"
            return FlashResult(False, written, f"{where}: {str(exc) or type(exc).__name__}", skipped)
        return FlashResult(True, written, None, skipped)

    def flash_rawprogram(
        self,
        xml_path: str,
        firmware_dir: str,
        selected_labels: list[str] | None,
        progress_cb: ProgressCallback,
    ) -> FlashResult:
        """Flash non-protected partitions from a Qualcomm rawprogram*.xml with SHA-256 read-back."""
        written: list[str] = []
        skipped: list[str] = []
        if not self.writing_enabled:
            return FlashResult(False, [], "Qualcomm EDL writing is disabled (read-only mode)")
        try:
            with open(xml_path, encoding="utf-8-sig") as handle:
                items = parse_rawprogram_xml(handle.read())
        except Exception as exc:
            return FlashResult(False, [], str(exc) or type(exc).__name__)
        if not items:
            return FlashResult(False, [], "rawprogram XML contains no downloadable partitions")

        wanted = {n.lower() for n in selected_labels} if selected_labels is not None else None
        plan = []
        for item in items:
            if wanted is not None and item.label.lower() not in wanted:
                continue
            if is_protected(item.label, "qcom"):
                if item.label not in skipped:
                    skipped.append(item.label)
                continue
            plan.append(item)
        if not plan:
            return FlashResult(False, [], "no writable partitions selected", skipped)

        # Pre-validate every image on disk BEFORE touching the device
        missing = []
        for item in plan:
            img = os.path.join(firmware_dir, item.filename)
            if not os.path.isfile(img) or os.path.getsize(img) == 0:
                missing.append(f"{item.label}: {item.filename}")
        if missing:
            return FlashResult(False, [], "missing firmware images: " + ", ".join(missing), skipped)

        current = ""
        try:
            for item in plan:
                current = item.label
                img = os.path.join(firmware_dir, item.filename)
                ok = self._backend.write_partition(item.label, img, progress_cb)
                if ok is False:
                    raise RuntimeError(f"write of {item.label} returned failure")
                written.append(item.label)
        except ReadCancelled:
            return FlashResult(False, written, tr("status_cancelled"), skipped)
        except Exception as exc:
            where = f"flashing {current} failed" if current else "flashing failed"
            return FlashResult(False, written, f"{where}: {str(exc) or type(exc).__name__}", skipped)
        return FlashResult(True, written, None, skipped)
