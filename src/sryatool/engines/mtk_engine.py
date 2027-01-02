"""MediaTek flash-mode info, backup, guarded flash-from-scatter and data wipe."""

import contextlib
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Protocol

from sryatool.core.chips import normalize_platform, platforms_of
from sryatool.core.types import DeviceInfo, DeviceMode, Partition
from sryatool.scatter.parser import is_protected, validate_images
from sryatool.ui.strings import tr

ProgressCallback = Callable[[str, int], None]

# Partitions allowed to be erased: cache/userdata/metadata and FRP lock partitions
# (frp / persistent). Bootloader and identity partitions (preloader, nvram, etc.)
# remain strictly protected.
SAFE_WIPE_PARTITIONS = ("cache", "userdata", "metadata", "frp", "persistent")
# Unisoc/SPD uses persist/frp for FRP and misc for boot recovery messages.
SPD_SAFE_WIPE_PARTITIONS = (*SAFE_WIPE_PARTITIONS, "misc", "persist")
# Qualcomm uses frp/config for FRP; persist holds WiFi/BT/sensor calibration and is PROTECTED!
QCOM_SAFE_WIPE_PARTITIONS = ("cache", "userdata", "metadata", "frp", "config", "misc")

# Whitelisted MediaTek DA service commands (bootloader unlock / relock).
MTK_ALLOWED_COMMANDS: tuple[tuple[str, ...], ...] = (
    ("da", "seccfg", "unlock"),
    ("da", "seccfg", "lock"),
    ("reset",),
)


def is_mtk_command_allowed(command: tuple[str, ...]) -> bool:
    """True only for explicitly whitelisted MTK DA service commands."""
    return command in MTK_ALLOWED_COMMANDS

_SAFE_NAME = re.compile(r"[A-Za-z0-9_-]+")
_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9_-]+")


def unsafe_to_wipe(names: list[str], platform: str = "mtk") -> list[str]:
    """The names that may not be erased; exact match only, nothing is normalized."""
    safe = (
        SPD_SAFE_WIPE_PARTITIONS if platform == "spd"
        else QCOM_SAFE_WIPE_PARTITIONS if platform == "qcom"
        else SAFE_WIPE_PARTITIONS
    )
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
    ``cancel_read()``, which makes a ``read_info``, ``list_partitions`` or
    ``erasable`` in progress raise ReadCancelled.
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
        """Stop waiting for a phone; never a backup, a write or an erase."""
        self._backend.cancel_read()

    def set_model(self, model: str | None) -> None:
        """Tell the backend the model of the phone expected next, if it can use it."""
        set_model = getattr(self._backend, "set_model", None)
        if set_model is not None:
            set_model(model)

    def set_brand(self, brand: str | None) -> None:
        """Tell the backend the brand expected next, for per-brand DA isolation."""
        setter = getattr(self._backend, "set_brand", None)
        if setter is not None:
            setter(brand)

    def clear_session(self) -> None:
        """Reset stale DA session state when a phone disconnects."""
        clear = getattr(self._backend, "clear_session", None)
        if clear is not None:
            clear()

    def set_transport(self, transport: str) -> None:
        """Switch MTK transport mode (auto / serial / usb) for BROM vs Preloader sections."""
        setter = getattr(self._backend, "set_transport", None)
        if setter is not None:
            setter(transport)

    def reboot_normal(self, on_line: Callable[[str], None] = lambda _s: None):
        """Exit BROM/Preloader/DA and reboot the phone into normal Android OS."""
        from sryatool.engines.service_tools import ServiceToolResult
        run_cmd = getattr(self._backend, "run_service_command", None)
        if run_cmd is None:
            msg = "محرك MTK لا يدعم أمر إعادة التشغيل."
            on_line(msg)
            return ServiceToolResult(False, msg)
        try:
            on_line("جارٍ إرسال أمر الخروج وإعادة التشغيل (mtk reset)…")
            out = run_cmd(["reset"])
            for line in (out or "").splitlines():
                if line.strip():
                    on_line(line.rstrip())
            msg = "✔ تم إرسال أمر إعادة التشغيل العادي بنجاح."
            on_line(msg)
            return ServiceToolResult(True, msg)
        except ReadCancelled:
            return ServiceToolResult(False, tr("status_cancelled"))
        except Exception as exc:
            msg = f"✖ فشل إعادة التشغيل: {_describe(exc)}"
            on_line(msg)
            return ServiceToolResult(False, msg)

    def list_partitions(self) -> list[Partition]:
        """The phone's own partitions, to pass to ``backup``; raises on failure.

        They carry no image and are not downloadable, so ``flash`` refuses them.
        """
        return phone_partitions(self._backend)

    @property
    def writing_enabled(self) -> bool:
        return bool(getattr(self._backend, "writing_enabled", False))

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
              platform: str | None) -> FlashResult:
        """Write the planned partitions; nothing is written if any check fails.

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
        """Erase allowed data or FRP partitions with post-erase verification."""
        return wipe_partitions(self._backend, names, progress_cb, "mtk")

    def run_task(self, task, on_line, on_progress=lambda pct: None):
        """Run whitelisted MTK DA service commands (e.g. bootloader unlock/lock)."""
        from sryatool.engines.adb_engine import TaskResult

        refused = [" ".join(c) for c in task.commands if not is_mtk_command_allowed(c)]
        if refused:
            return TaskResult(False, 0, "command not allowed: " + "; ".join(refused))
        if not self.writing_enabled:
            return TaskResult(False, 0, tr("writing_locked"))
        run_cmd = getattr(self._backend, "run_service_command", None)
        if run_cmd is None:
            return TaskResult(False, 0, "this backend does not support MTK service commands")
        done = 0
        total = len(task.commands)
        try:
            on_progress(0)
            for number, command in enumerate(task.commands, start=1):
                on_line(f"[{number}/{total}] mtk " + " ".join(command))
                output = run_cmd(list(command))
                for line in (output or "").splitlines():
                    if line.strip():
                        on_line(line.rstrip())
                done = number
                on_progress(100 * done // total)
        except ReadCancelled:
            return TaskResult(False, done, tr("status_cancelled"))
        except Exception as exc:
            return TaskResult(False, done, _describe(exc))
        return TaskResult(True, done)

    def _new_backup_folder(self, out_dir: str) -> str:
        info = self.read_info()
        if info.extra.get("status"):
            raise RuntimeError(info.extra.get("error") or info.extra["status"])
        brand, model = (
            _UNSAFE_CHARS.sub("-", str(info.extra.get(key) or "unknown"))
            for key in ("brand", "model")
        )
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        base = os.path.join(out_dir, f"{brand}_{model}_{stamp}")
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
