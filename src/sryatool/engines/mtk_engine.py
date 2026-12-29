"""MediaTek flash-mode info, backup, guarded flash-from-scatter and data wipe."""

import contextlib
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from sryatool.core.chips import normalize_platform, platforms_of
from sryatool.core.types import DeviceInfo, DeviceMode, Partition
from sryatool.scatter.parser import is_protected, validate_images
from sryatool.ui.strings import tr

ProgressCallback = Callable[[str, int], None]

# The only partitions that may ever be erased. All hold data that Android recreates
# at the next start; none holds identity, boot code or a lock (frp, persist, ...).
SAFE_WIPE_PARTITIONS = ("cache", "userdata", "metadata")
# misc on Unisoc holds only the message to the boot loader ("start recovery").
SPD_SAFE_WIPE_PARTITIONS = (*SAFE_WIPE_PARTITIONS, "misc")

_SAFE_NAME = re.compile(r"[A-Za-z0-9_-]+")
_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9_-]+")


def unsafe_to_wipe(names: list[str], platform: str = "mtk") -> list[str]:
    """The names that may not be erased; exact match only, nothing is normalized."""
    safe = SPD_SAFE_WIPE_PARTITIONS if platform == "spd" else SAFE_WIPE_PARTITIONS
    return [name for name in names if name not in safe or is_protected(name, platform)]


def wipe_problem(names: list[str], platform: str) -> str | None:
    """Why these may not be erased together, or None."""
    refused = unsafe_to_wipe(names, platform)
    if refused:
        return f"erasing is not allowed for: {', '.join(refused)}"
    # metadata holds the keys of userdata, so Android resets both or neither.
    if ("userdata" in names) != ("metadata" in names):
        return "userdata and metadata must be erased together"
    return None


class ReadCancelled(Exception):
    """The technician stopped waiting for the phone."""


class MtkBackend(Protocol):
    """Device I/O the engine needs; the real one wraps mtkclient.

    Every method must raise on failure and return only once the operation has
    completed. A ``False`` return is also treated as failure.

    A backend may also offer ``check_writes([(name, path, size), ...])``, which
    raises before anything is written if any of those writes can't be done, and
    ``cancel_read()``, which makes a ``read_info``, ``list_partitions``,
    ``read_partition`` or ``erasable`` in progress raise ReadCancelled.
    """

    def read_info(self) -> dict:
        """Return "chipset" and "storage"; other keys end up in ``extra``.

        "hwcode" ("0x766") identifies the chip; without it nothing is flashed.
        "loader_error" says why no other operation will work on this phone.
        """

    def list_partitions(self) -> dict[str, tuple[int, int]]:
        """Return name -> (start, size) in bytes of every readable partition."""

    def read_partition(self, name: str, out_path: str,
                       progress_cb: ProgressCallback) -> None:
        """Dump the whole partition to ``out_path``."""

    def write_partition(self, name: str, path: str, size: int,
                        progress_cb: ProgressCallback) -> None:
        """Write the image at ``path``; ``size`` is the partition size."""

    def erasable(self, names: list[str]) -> list[str]:
        """Return those the phone has; raise if erasing any is not allowed."""

    def erase_partition(self, name: str, progress_cb: ProgressCallback) -> None:
        """Erase the whole partition and check that it is blank."""


@dataclass
class FlashResult:
    ok: bool
    written: list[str]
    error: str | None = None
    skipped: list[str] = field(default_factory=list)  # protected, never written


@dataclass
class BackupResult:
    ok: bool
    saved: list[str]
    error: str | None = None


@dataclass
class WipeResult:
    ok: bool
    erased: list[str]
    error: str | None = None
    skipped: list[str] = field(default_factory=list)  # not on this phone


class MtkEngine:
    """Flash-mode operations over an injected backend."""

    def __init__(self, backend: MtkBackend):
        self._backend = backend

    def read_info(self) -> DeviceInfo:
        """Read chip and storage; ``extra["status"]`` is set if that fails."""
        info = DeviceInfo(mode=DeviceMode.MTK_BROM)
        try:
            details = dict(self._backend.read_info())
        except ReadCancelled:
            info.extra = {"status": "cancelled"}
            return info
        except Exception as exc:
            info.extra = {"status": "error", "error": _describe(exc)}
            return info
        info.chipset = details.pop("chipset", None)
        info.storage = details.pop("storage", None)
        info.extra = details
        return info

    def cancel_read(self) -> None:
        """Stop waiting for a phone or a backup; never a write or an erase."""
        self._backend.cancel_read()

    def restart(self) -> None:
        """Restart a phone in BROM, Preloader or DA mode; raises if that fails."""
        self._backend.restart()

    def set_model(self, model: str | None) -> None:
        """Tell the backend the model of the phone expected next, if it can use it."""
        set_model = getattr(self._backend, "set_model", None)
        if set_model is not None:
            set_model(model)

    def list_partitions(self) -> list[Partition]:
        """The phone's own partitions, to pass to ``backup``; raises on failure.

        They carry no image and are not downloadable, so ``flash`` refuses them.
        """
        return phone_partitions(self._backend)

    @property
    def writing_enabled(self) -> bool:
        return getattr(self._backend, "writing_enabled", True)

    def plan_flash(self, partitions: list[Partition],
                   selected_names: list[str]) -> list[Partition]:
        """Return the partitions that would be written, in scatter order.

        Protected ones are never among them, and there is no option to add them.
        """
        return [p for p in partitions
                if p.name in selected_names and not is_protected(p.name)]

    def backup(self, partitions: list[Partition], selected_names: list[str],
               out_dir: str, progress_cb: ProgressCallback) -> BackupResult:
        """Dump every selected partition into a new folder under ``out_dir``.

        Protected partitions are included: reading them is harmless.
        """
        saved: list[str] = []
        current = None
        try:
            plan = [p for p in partitions if p.name in selected_names]
            problem = _selection_problem(partitions, selected_names, plan)
            if problem:
                return BackupResult(False, saved, problem)
            unsafe = [p.name for p in plan if not _SAFE_NAME.fullmatch(p.name)]
            if unsafe:
                return BackupResult(
                    False, saved, f"unsafe partition name: {', '.join(unsafe)}")

            folder = self._new_backup_folder(out_dir)
            for part in plan:
                current = part.name
                path = os.path.join(folder, f"{part.name}.bin")
                partial = f"{path}.part"
                try:
                    done = self._backend.read_partition(part.name, partial, progress_cb)
                    if (done is False or not os.path.isfile(partial)
                            or not os.path.getsize(partial)):
                        raise RuntimeError("the device returned no dump")
                    os.replace(partial, path)
                finally:
                    # Gone after a successful rename; otherwise it is unusable.
                    with contextlib.suppress(FileNotFoundError):
                        os.unlink(partial)
                saved.append(path)
        except Exception as exc:
            where = f"backup of {current} failed" if current else "backup failed"
            return BackupResult(False, saved, f"{where}: {_describe(exc)}")
        return BackupResult(True, saved)

    def flash_problem(self, partitions: list[Partition], selected_names: list[str],
                      firmware_dir: str, platform: str | None) -> str | None:
        """Why ``flash`` would refuse this, or None. Asks the phone; writes nothing.

        ``platform`` is the chip named by the scatter (``parse_platform``).
        """
        plan = self.plan_flash(partitions, selected_names)
        problem = _selection_problem(partitions, selected_names, plan)
        if problem:
            return problem
        # Refused rather than skipped, so success means all was written.
        refused = [p.name for p in plan if not p.is_download]
        if refused:
            return f"not downloadable according to the scatter: {', '.join(refused)}"
        problems = validate_images(plan, firmware_dir)
        if problems:
            return "; ".join(problems)
        if normalize_platform(platform) is None:
            return tr("platform_missing")
        try:
            info = self._backend.read_info()
        except Exception as exc:
            return _describe(exc)
        problem = chip_problem(platform, info.get("hwcode")) or info.get("loader_error")
        if problem:
            return problem
        check = getattr(self._backend, "check_writes", None)
        if check is not None:
            try:
                check([(p.name, os.path.join(firmware_dir, p.file_name), p.size)
                       for p in plan])
            except Exception as exc:
                return _describe(exc)
        return None

    def flash(self, partitions: list[Partition], selected_names: list[str],
              firmware_dir: str, progress_cb: ProgressCallback,
              platform: str | None,
              may_start: Callable[[], bool] = lambda: True) -> FlashResult:
        """Write the planned partitions; nothing is written if any check fails.

        ``may_start`` is asked once, after the checks and before the first write: a
        False (the technician cancelled meanwhile) ends it with nothing written.

        The phone's chip is read again here, right before the first write, and must be
        the one the firmware was made for.
        """
        written: list[str] = []
        skipped: list[str] = []
        current = None

        def failed(error: str) -> FlashResult:
            return FlashResult(False, written, error, skipped)

        try:
            plan = self.plan_flash(partitions, selected_names)
            planned = {p.name for p in plan}
            skipped = list(dict.fromkeys(
                p.name for p in partitions
                if p.name in selected_names and p.name not in planned))
            problem = self.flash_problem(
                partitions, selected_names, firmware_dir, platform)
            if problem:
                return failed(problem)
            if not may_start():
                return failed(tr("status_cancelled"))

            for part in plan:
                current = part.name
                path = os.path.join(firmware_dir, part.file_name)
                if self._backend.write_partition(
                        part.name, path, part.size, progress_cb) is False:
                    raise RuntimeError("the device rejected the write")
                written.append(part.name)
        except Exception as exc:
            where = (f"writing {current} failed (it may be partly written)"
                     if current else "flash failed")
            return failed(f"{where}: {_describe(exc)}")
        return FlashResult(True, written, skipped=skipped)

    def wipe(self, names: list[str], progress_cb: ProgressCallback) -> WipeResult:
        """Erase data partitions, for a phone that hangs at its logo."""
        return wipe_partitions(self._backend, names, progress_cb, "mtk")

    def _new_backup_folder(self, out_dir: str) -> str:
        info = self.read_info()
        if info.extra.get("status"):
            raise RuntimeError(info.extra.get("error") or info.extra["status"])
        # Flash mode usually tells the chip only, which still tells phones apart.
        known = [info.extra.get(key) for key in ("brand", "model") if info.extra.get(key)]
        phone = "_".join(_UNSAFE_CHARS.sub("-", str(text))
                         for text in known or [info.chipset or "unknown"])
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        base = os.path.join(out_dir, f"{phone}_{stamp}")
        folder, suffix = base, 1
        while True:
            try:
                os.makedirs(folder)  # never overwrite an earlier backup
                return folder
            except FileExistsError:
                folder = f"{base}-{suffix}"  # same-timestamp collision: make it unique
                suffix += 1


def phone_partitions(backend) -> list[Partition]:
    return [Partition(name=name, start=start, size=size, index=index, region="",
                      is_download=False, file_name=None)
            for index, (name, (start, size))
            in enumerate(backend.list_partitions().items())]


def wipe_partitions(backend, names: list[str], progress_cb: ProgressCallback,
                    platform: str) -> WipeResult:
    """Erase data partitions; shared by the MediaTek and SPD engines.

    One name that ``unsafe_to_wipe`` lists refuses the whole request.
    Partitions the phone does not have are skipped (many have no cache).
    """
    erased: list[str] = []
    skipped: list[str] = []
    current = None

    def failed(error: str) -> WipeResult:
        return WipeResult(False, erased, error, skipped)

    problem = wipe_problem(names, platform)
    if problem:
        return failed(problem)
    try:
        present = backend.erasable(list(names))
        skipped = [name for name in names if name not in present]
        plan = [name for name in names if name in present]
        if not plan:
            return failed("nothing to erase: no such partition on this phone")
        for name in plan:
            current = name
            if backend.erase_partition(name, progress_cb) is False:
                raise RuntimeError("the device rejected the erase")
            erased.append(name)
    except Exception as exc:
        where = (f"erasing {current} failed (it may be partly erased)"
                 if current else "nothing was erased")
        return failed(f"{where}: {_describe(exc)}")
    return WipeResult(True, erased, skipped=skipped)


def chip_problem(platform: str | None, hw_code: str | None) -> str | None:
    """Why firmware for ``platform`` must not go on a phone with this chip, or None."""
    wanted = normalize_platform(platform)
    if wanted is None:
        return tr("platform_missing")
    names = platforms_of(int(hw_code, 16)) if hw_code else ()
    if not names:
        return f"{tr('chip_unknown')} ({hw_code or '—'})"
    if wanted not in names:
        return tr("chip_mismatch").format(
            firmware=wanted, phone=f"{'/'.join(names)} ({hw_code})")
    return None


def _selection_problem(partitions: list[Partition], selected_names: list[str],
                       plan: list[Partition]) -> str | None:
    """Why this selection can't be carried out exactly, or None if it can."""
    unknown = set(selected_names) - {p.name for p in partitions}
    if unknown:
        return f"not in the scatter file: {', '.join(sorted(unknown))}"
    names = [p.name for p in plan]
    repeated = sorted({n for n in names if names.count(n) > 1})
    if repeated:
        return f"listed more than once in the scatter: {', '.join(repeated)}"
    if not plan:
        return "nothing to do: no partition selected, or all are protected"
    return None


def _describe(exc: Exception) -> str:
    if isinstance(exc, ReadCancelled):
        return tr("status_cancelled")
    return str(exc) or type(exc).__name__
