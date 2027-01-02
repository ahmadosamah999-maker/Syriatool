"""mtkclient adapter for ``MtkEngine`` (see ``mtk_engine.MtkBackend``).

!!! UNTESTED AGAINST HARDWARE. IT HAS NEVER RUN AGAINST mtkclient ITSELF. !!!
Validate on a non-critical device first, read-only operations (``read_info``,
backup) before any write. Writing stays disabled unless ``allow_write`` is set.

It drives the ``mtk`` command line in a subprocess instead of importing
mtkclient: the internal API is undocumented and changes between versions, parts
of the library call ``sys.exit``, and its write calls report failure only by
return value. Neither the exit code nor the log text is trusted as proof:

* the layout comes from the GPT bytes saved by ``mtk gpt`` (CRC checked);
* a dump must be exactly the partition's size;
* a write is read back and its first ``len(image)`` bytes compared by SHA-256;
* an erased partition is sampled at its start, middle and end, and must be blank.

Erasing is limited to ``SAFE_WIPE_PARTITIONS`` here as well as in the engine.
"""

import contextlib
import hashlib
import importlib.util
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import zlib
from dataclasses import dataclass

from sryatool.core.chips import platforms_of
from sryatool.core.security_inspector import parse_mtk_security_flags
from sryatool.core.sparse_image import (
    SparseImageError,
    is_sparse_file,
    parse_sparse_image,
    verify_sparse_against_raw,
    verify_sparse_with_slice_reader,
)
from sryatool.engines.mtk_engine import ReadCancelled, unsafe_to_wipe
from sryatool.scatter.parser import is_protected
from sryatool.ui.strings import tr

READ_TIMEOUT = 2 * 60 * 60  # seconds; large partitions are slow
INFO_TIMEOUT = 3 * 60  # mtkclient waits for a device for as long as we let it
# Killing a write part-way corrupts the partition, so this is only a last resort.
WRITE_TIMEOUT = 6 * 60 * 60

_SPARSE_MAGIC = b"\x3a\xff\x26\xed"
_SPARSE_FULL_READBACK_LIMIT = 64 * 1024 * 1024  # full dump <= 64 MiB; slice verify above
_SAFE_NAME = re.compile(r"[A-Za-z0-9_-]+")
_CPU = re.compile(r"CPU:\s*(MT\d+[^\s(]*)")
_HWCODE = re.compile(r"HW code:\s*(0x[0-9A-Fa-f]+)")
# Printed by sryatool.mtk_runner.
_FILES = re.compile(r"^SryaTool files: (.+)$", re.MULTILINE)
_LOADER_ERROR = re.compile(r"^SryaTool error: (\w+)\|(.*)$", re.MULTILINE)
_CHUNK = 1024 * 1024
_SAMPLE = 1024 * 1024  # a multiple of any sector size
_ACCESS_VIOLATION_CODES = frozenset({3221225477, -1073741819})
_USB_DRIVER_HINTS = (
    "usbdk", "libusb", "no backend", "access denied", "entity not found",
    "not supported", "could not claim", "could not open", "pipe error",
    "permission denied", "winerror", "usb error",
)
_SOURCE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class MtkError(RuntimeError):
    pass


class LoaderProblem(MtkError):
    """The phone answered, but there is no usable DA for it."""

    def __init__(self, message: str, log: str):
        super().__init__(message)
        self.log = log


@dataclass(frozen=True)
class GptLayout:
    sector_size: int
    disk_size: int
    partitions: dict[str, int]  # lower-case name -> size in bytes
    starts: dict[str, int]  # lower-case name -> byte offset on the storage


def parse_gpt(data: bytes) -> GptLayout:
    """Parse a primary GPT read from sector 0; raise MtkError unless it is intact."""
    for sector_size in (512, 4096):
        if data[sector_size:sector_size + 8] == b"EFI PART":
            break
    else:
        raise MtkError("no GPT header found")
    header = bytearray(data[sector_size:sector_size + 92])
    if len(header) < 92:
        raise MtkError("truncated GPT header")
    header_size, header_crc = struct.unpack_from("<II", header, 12)
    header = bytearray(data[sector_size:sector_size + header_size])
    header[16:20] = bytes(4)
    if header_size < 92 or zlib.crc32(header) != header_crc:
        raise MtkError("GPT header checksum mismatch")
    backup_lba = struct.unpack_from("<Q", header, 32)[0]
    entries_lba, count, entry_size, entries_crc = struct.unpack_from("<QIII", header, 72)
    start = entries_lba * sector_size
    entries = data[start:start + count * entry_size]
    missing = count * entry_size - len(entries)
    if entry_size >= 128 and 0 < missing <= sector_size and missing % sector_size == 0:
        # mtk saves 33 sectors, one short of the usual 128 entries on eMMC. They are
        # normally unused; if they were not, the checksum below fails.
        entries += bytes(missing)
    if entry_size < 128 or len(entries) != count * entry_size:
        raise MtkError("truncated GPT entry table")
    if zlib.crc32(entries) != entries_crc:
        raise MtkError("GPT entry table checksum mismatch")

    partitions: dict[str, int] = {}
    starts: dict[str, int] = {}
    for offset in range(0, len(entries), entry_size):
        entry = entries[offset:offset + entry_size]
        if entry[:16] == bytes(16):
            continue
        first, last = struct.unpack_from("<QQ", entry, 32)
        name = entry[56:128].decode("utf-16-le", "replace").split("\0")[0].lower()
        if name in partitions or last < first:
            raise MtkError(f"ambiguous or invalid GPT entry: {name!r}")
        partitions[name] = (last - first + 1) * sector_size
        starts[name] = first * sector_size
    if not partitions:
        raise MtkError("the GPT lists no partitions")
    return GptLayout(sector_size, (backup_lba + 1) * sector_size, partitions,
                     starts)


def default_command() -> list[str] | None:
    """How to start the mtk CLI here, or None if it is not available."""
    if getattr(sys, "frozen", False):
        # Built by packaging/sryatool.spec next to Syriatool.exe.
        exe = os.path.join(os.path.dirname(sys.executable), "mtk.exe")
        return [exe] if os.path.isfile(exe) else None
    if importlib.util.find_spec("mtkclient") is None:
        return None
    return [sys.executable, "-m", "sryatool.mtk_runner"]


class MtkBackend:
    """``MtkBackend`` over the mtk CLI; every method raises on any failure."""

    def __init__(self, command: list[str], work_dir: str, loader: str | None = None,
                 preloader: str | None = None, allow_write: bool = False,
                 run=None, trace=lambda text: None, loaders: str | None = None,
                 transport: str = "auto"):
        self._command = list(command)
        # mtkclient keeps its session state relative to where it runs.
        self._work_dir = os.path.abspath(work_dir)
        self.set_files(loader, preloader)
        self._loaders = loaders  # the index mtk_runner chooses from, if no loader is set
        self._model: str | None = None
        self._brand: str | None = None
        self._allow_write = allow_write
        self._transport = transport if transport in ("auto", "serial", "usb") else "auto"
        self._run = run or self._run_process
        self._lock = threading.Lock()  # guards the three below
        self._process = None  # only inside _cancellable
        self._reading = False
        self._cancelled = False
        self._trace = trace  # gets every command and its full output

    def read_info(self) -> dict:
        """Read-only. ``chipset`` may be None, and ``hwcode`` absent.

        A phone with no usable DA still tells its chip: then ``loader_error`` is set.
        """
        try:
            with self._cancellable():
                layout, log = self._read_layout()
        except LoaderProblem as exc:
            return {**_chip(exc.log, {}), "storage": None, "loader_error": str(exc)}
        state = self._session_state()
        kind = {"emmc": "eMMC", "ufs": "UFS"}.get(str(state.get("flashtype")).lower())
        if kind is None:
            # A heuristic: UFS uses 4096-byte sectors, eMMC 512.
            kind = f"{'UFS' if layout.sector_size == 4096 else 'eMMC'} (inferred)"
        info = {**_chip(log, state),
                "storage": f"{kind} {layout.disk_size / 1024 ** 3:.1f} GiB"}
        files = _FILES.search(log)
        if files:
            info["loader_files"] = files.group(1).strip()
        sec_flags = parse_mtk_security_flags(log)
        if sec_flags:
            info["security_flags"] = sec_flags
        return info

    def _session_state(self) -> dict:
        """What mtk keeps about the phone between commands; {} if unreadable.

        A continued session does not log the chip again, but it is in here. After a
        successful command this is always about the phone that answered.
        """
        try:
            with open(os.path.join(self._work_dir, ".state"), encoding="utf-8") as handle:
                state = json.load(handle)
        except (OSError, ValueError):
            return {}
        return state if isinstance(state, dict) else {}

    def list_partitions(self) -> dict[str, tuple[int, int]]:
        """Read-only: name -> (start, size) of what ``read_partition`` accepts."""
        with self._cancellable():
            layout, _log = self._read_layout()
        readable, refused = {}, []
        for name in layout.partitions:
            try:
                readable[name] = (layout.starts[name], _size_of(layout, name))
            except MtkError:
                refused.append(name)
        if refused:
            self._trace(f"(partitions not offered for backup: {', '.join(refused)})")
        return readable

    @contextlib.contextmanager
    def _cancellable(self):
        """Let ``cancel_read`` stop the commands run inside, as ReadCancelled."""
        with self._lock:
            self._reading, self._cancelled = True, False
        try:
            yield
        except MtkError as exc:
            if self._cancelled:
                raise ReadCancelled("cancelled") from exc
            raise
        finally:
            with self._lock:
                self._reading = False

    def read_partition(self, name: str, out_path: str, progress_cb) -> bool:
        layout, _log = self._read_layout()
        size = _size_of(layout, name)
        progress_cb(name, 0)
        self._dump(name, out_path, size)
        progress_cb(name, 100)
        return True

    def check_writes(self, items: list[tuple[str, str, int]]) -> None:
        """Raise unless every ``(name, path, size)`` can be written and verified.

        Writes nothing. The engine calls it before the first write, so that a
        later partition can't stop a flash half-way for a predictable reason.
        """
        self._checked_layout(items)

    @property
    def writing_enabled(self) -> bool:
        return self._allow_write

    def set_writing_enabled(self, enabled: bool) -> None:
        """Toggle write/erase operations at runtime from Settings."""
        self._allow_write = bool(enabled)

    def run_service_command(self, args: list[str]) -> str:
        """Execute a whitelisted MTK DA service command (e.g. da seccfg unlock)."""
        from sryatool.engines.mtk_engine import is_mtk_command_allowed

        if not is_mtk_command_allowed(tuple(args)):
            raise MtkError("MTK command not allowed: " + " ".join(args))
        if tuple(args) != ("reset",):
            self._require_writing()
        with self._cancellable():
            return self._mtk(args, INFO_TIMEOUT)

    def _require_writing(self) -> None:
        if not self._allow_write:
            raise MtkError(
                "writing is disabled: validate reading on this device first, "
                "then set SRYATOOL_ENABLE_WRITE=1")

    def _checked_layout(self, items: list[tuple[str, str, int]]) -> GptLayout:
        self._require_writing()
        refused = [name for name, _path, _size in items if is_protected(name)]
        if refused:
            raise MtkError(f"writing a protected partition: {', '.join(refused)}")
        layout, _log = self._read_layout()
        for name, path, size in items:
            _check_image(layout, name, path, size)
        return layout

    def write_partition(self, name: str, path: str, size: int, progress_cb) -> bool:
        """Write raw or Android sparse image and verify by read-back."""
        layout = self._checked_layout([(name, path, size)])
        partition_size = _size_of(layout, name)
        sparse = is_sparse_file(path)
        length = 0 if sparse else os.path.getsize(path)
        expected = "" if sparse else _sha256(path, length)

        progress_cb(name, 0)
        self._mtk(["w", name, _cli_path(path)], WRITE_TIMEOUT)
        progress_cb(name, 50)
        try:
            os.makedirs(self._work_dir, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=self._work_dir) as folder:
                if sparse:
                    if partition_size <= _SPARSE_FULL_READBACK_LIMIT:
                        copy = os.path.join(folder, "readback.bin")
                        self._dump(name, copy, partition_size)
                        verify_sparse_against_raw(path, copy)
                    else:
                        slice_path = os.path.join(folder, "slice.bin")

                        def _read_slice(offset: int, slice_len: int) -> str:
                            self._dump(
                                name, slice_path, slice_len,
                                "--offset", hex(offset), "--length", hex(slice_len),
                            )
                            return slice_path

                        verify_sparse_with_slice_reader(path, _read_slice)
                else:
                    copy = os.path.join(folder, "readback.bin")
                    self._dump(name, copy, partition_size)
                    actual = _sha256(copy, length)
        except SparseImageError as exc:
            raise MtkError(f"verification failed: {name} ({exc})") from exc
        except Exception as exc:
            raise MtkError(f"{name} was written but could not be verified: {exc}") from exc
        if not sparse and actual != expected:
            raise MtkError(f"verification failed: {name} differs from {path}")
        progress_cb(name, 100)
        return True

    def erasable(self, names: list[str]) -> list[str]:
        """Which of ``names`` the phone has; raises if any may not be erased.

        Erases nothing. The engine calls it before the first erase.
        """
        self._require_erasable(names)
        with self._cancellable():
            layout, _log = self._read_layout()
        return [name for name in names if name in layout.partitions]

    def erase_partition(self, name: str, progress_cb) -> bool:
        """Erase and verify; the phone makes a new file system when it starts."""
        self._require_erasable([name])
        layout, _log = self._read_layout()
        size = _size_of(layout, name)
        progress_cb(name, 0)
        self._mtk(["e", name], WRITE_TIMEOUT)
        progress_cb(name, 50)
        # mtk exits with 0 even when it prints "Failed to format".
        for offset in _sample_offsets(size):
            if not self._is_blank(name, offset, min(_SAMPLE, size)):
                raise MtkError(f"erasing {name} failed: it still holds data at {offset:#x}")
        progress_cb(name, 100)
        return True

    def _require_erasable(self, names: list[str]) -> None:
        refused = unsafe_to_wipe(names)
        if refused:
            raise MtkError(f"erasing is not allowed for: {', '.join(map(repr, refused))}")
        self._require_writing()

    def _is_blank(self, name: str, offset: int, length: int) -> bool:
        try:
            with tempfile.TemporaryDirectory(dir=self._work_dir) as folder:
                copy = os.path.join(folder, "sample.bin")
                self._dump(name, copy, length,
                           "--offset", hex(offset), "--length", hex(length))
                with open(copy, "rb") as handle:
                    data = handle.read()
        except Exception as exc:
            raise MtkError(f"{name} was erased but could not be verified: {exc}") from exc
        # Erased flash reads as all zeros or all ones, depending on the chip.
        return data in (bytes(length), b"\xff" * length)

    def _read_layout(self) -> tuple[GptLayout, str]:
        """Ask the device for its GPT; also return the command's log."""
        os.makedirs(self._work_dir, exist_ok=True)
        for path in self._saved_tables():
            os.unlink(path)  # another phone's table must not pass for this one's
        # mtk keeps its session (.state) in the folder given to "gpt" and, for the
        # other commands, in the current one. Both must be the same folder, or the
        # next command can't talk to a phone that already runs the DA.
        try:
            log = self._mtk(["gpt", _cli_path(self._work_dir)], INFO_TIMEOUT)
        except MtkError:
            # The session may be a previous phone's; the next try starts afresh.
            with contextlib.suppress(OSError):
                os.unlink(os.path.join(self._work_dir, ".state"))
            raise
        self._model = None  # it described this phone, not the next one
        problem = "mtk saved no GPT file"
        for path in self._saved_tables():
            with open(path, "rb") as handle:
                data = handle.read(4 * _CHUNK)
            try:
                return parse_gpt(data), log
            except MtkError as exc:
                problem = str(exc)
        raise MtkError(f"could not read the partition table: {problem}\n{_tail(log)}")

    def _saved_tables(self) -> list[str]:
        """mtk's GPT files; their names differ between versions."""
        return [os.path.join(self._work_dir, entry)
                for entry in sorted(os.listdir(self._work_dir))
                if "gpt" in entry.lower() and entry.lower().endswith(".bin")]

    def _dump(self, name: str, out_path: str, size: int, *options: str) -> None:
        target = _cli_path(out_path)
        if os.path.exists(target):
            os.unlink(target)  # a stale file must not pass for a new dump
        log = self._mtk(["r", name, target, *options], READ_TIMEOUT)
        got = os.path.getsize(target) if os.path.isfile(target) else 0
        if got != size:
            raise MtkError(
                f"short read of {name}: {got} of {size} bytes\n{_tail(log)}")

    def set_files(self, loader: str | None = None, preloader: str | None = None) -> None:
        """The technician's DA and preloader, used from the next command on."""
        self._files = [(option, os.path.abspath(path)) for option, path in
                       (("--loader", loader), ("--preloader", preloader)) if path]

    def set_transport(self, transport: str) -> None:
        """Choose how mtk talks to the phone: "auto", "serial", or "usb"."""
        self._transport = transport if transport in ("auto", "serial", "usb") else "auto"

    def set_model(self, model: str | None) -> None:
        """The model of the phone expected next, to choose between files for one chip."""
        self._model = model

    def set_brand(self, brand: str | None) -> None:
        """The manufacturer expected next, to isolate per-brand DA V5/V6 files."""
        self._brand = (brand or "").strip() or None

    def clear_session(self) -> None:
        """Drop stale mtkclient .state / GPT dumps when a phone disconnects."""
        with contextlib.suppress(OSError):
            os.unlink(os.path.join(self._work_dir, ".state"))
        if os.path.isdir(self._work_dir):
            for path in self._saved_tables():
                with contextlib.suppress(OSError):
                    os.unlink(path)

    def cancel_read(self) -> None:
        """Stop waiting for a phone. Backups, writes and erases are never stopped."""
        with self._lock:
            if self._reading:
                self._cancelled = True
                if self._process is not None:
                    self._process.kill()

    def _run_process(self, argv, timeout, **kwargs) -> subprocess.CompletedProcess:
        """Like ``subprocess.run``, but ``cancel_read`` can stop it."""
        with subprocess.Popen(argv, **kwargs) as process:
            with self._lock:
                if self._reading:
                    self._process = process
                    if self._cancelled:
                        process.kill()
            try:
                output, _ = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                process.kill()
                exc.output, _ = process.communicate()
                raise
            except BaseException:
                process.kill()
                raise
            finally:
                with self._lock:
                    self._process = None
        return subprocess.CompletedProcess(argv, process.returncode, output)

    def _environment(self) -> dict[str, str]:
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
        for name, value in (("SRYATOOL_LOADERS", self._loaders),
                            ("SRYATOOL_MODEL", self._model),
                            ("SRYATOOL_BRAND", self._brand)):
            env.pop(name, None)
            if value:
                env[name] = value
        if not getattr(sys, "frozen", False):
            # mtk runs in another folder, where a relative PYTHONPATH finds nothing.
            env["PYTHONPATH"] = os.pathsep.join(
                [_SOURCE_DIR, *filter(None, [os.environ.get("PYTHONPATH")])])
        return env

    def _invoke(self, args: list[str], extra: list[str], timeout: float) -> subprocess.CompletedProcess:
        argv = [*self._command, *args, *extra, *(part for pair in self._files for part in pair)]
        self._trace(f"$ mtk {' '.join([*args, *extra])}")
        try:
            result = self._run(
                argv,
                cwd=self._work_dir,
                stdin=subprocess.DEVNULL,  # never sit at a prompt
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding="utf-8",
                errors="replace",
                env=self._environment(),
                timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            output = exc.output or ""
            if isinstance(output, bytes):  # even in text mode
                output = output.decode("utf-8", errors="replace")
            self._trace(f"{output}\n(timed out)")
            raise MtkError(
                f"mtk {args[0]} did not finish in {timeout} s; "
                "reconnect the phone in BROM/Preloader mode") from exc
        self._trace(f"{result.stdout or ''}\n(exit code {result.returncode})")
        return result

    def _serial_extra(self) -> list[str]:
        port = detect_mtk_com_port()
        return ["--serialport", port or "DETECT"]

    def _mtk(self, args: list[str], timeout: float) -> str:
        for _option, path in self._files:
            if not os.path.isfile(path):
                raise MtkError(f"file not found, pick it again in the settings: {path}")
        os.makedirs(self._work_dir, exist_ok=True)
        prefer_serial = (
            self._transport == "serial"
            or (self._transport == "auto"
                and sys.platform == "win32"
                and self._run == self._run_process
                and detect_mtk_com_port() is not None
                and not _usbdk_ready())
        )
        if prefer_serial:
            if self._transport == "auto":
                self._trace("(UsbDk not installed; using active MediaTek VCOM COM port directly)")
            result = self._invoke(args, self._serial_extra(), timeout)
        else:
            result = self._invoke(args, [], timeout)
            out_lower = (result.stdout or "").lower()
            usb_crash = (
                result.returncode in _ACCESS_VIOLATION_CODES
                or any(hint in out_lower for hint in _USB_DRIVER_HINTS)
            )
            if self._transport == "auto" and result.returncode != 0 and usb_crash:
                self._trace("(USB/UsbDk error detected; retrying via MediaTek VCOM serial port...)")
                retry = self._invoke(args, self._serial_extra(), timeout)
                if retry.returncode == 0 or retry.returncode not in _ACCESS_VIOLATION_CODES:
                    result = retry
        if result.returncode != 0:
            problem = _LOADER_ERROR.search(result.stdout or "")
            if problem:
                raise LoaderProblem(
                    f"{tr('loader_' + problem.group(1))}: {problem.group(2).strip()}",
                    result.stdout)
            if result.returncode in _ACCESS_VIOLATION_CODES:
                raise MtkError(
                    f"mtk {args[0]} crashed (0xC0000005 / {result.returncode}): "
                    "USB/UsbDk driver conflict. Install UsbDk x64 and reboot, or switch "
                    "MTK connection mode to Serial COM in Settings.")
            hint = classify_mtk_error(result.stdout or "")
            extra_hint = f"\n{hint}" if hint else ""
            raise MtkError(
                f"mtk {args[0]} exited with {result.returncode}{extra_hint}\n{_tail(result.stdout)}")
        return result.stdout or ""


def _chip(log: str, state: dict) -> dict:
    """"chipset" and, if known, "hwcode", from the log or else the session state."""
    cpu, logged = _CPU.search(log), _HWCODE.search(log)
    code = int(logged.group(1), 16) if logged else state.get("hwcode")
    if type(code) is not int:
        return {"chipset": cpu.group(1) if cpu else None}
    names = "/".join(platforms_of(code)) or None
    return {"chipset": cpu.group(1) if cpu else names, "hwcode": f"{code:#x}"}


def _cli_path(path: str) -> str:
    path = os.path.abspath(path)
    if "," in path:  # mtk reads a comma as a list of several files
        raise MtkError(f"path must not contain a comma: {path}")
    return path


def _size_of(layout: GptLayout, name: str) -> int:
    if not _SAFE_NAME.fullmatch(name):
        raise MtkError(f"unsafe partition name: {name!r}")
    if name.lower().startswith("preloader"):
        # It lives in a boot region; addressing it has not been verified.
        raise MtkError("reading or writing the preloader is not supported")
    try:
        return layout.partitions[name.lower()]
    except KeyError:
        raise MtkError(f"the device has no partition named {name}") from None


def _sample_offsets(size: int) -> list[int]:
    """Where to look for leftovers: the start, the middle and the end."""
    last = max(0, size - _SAMPLE)
    middle = last // 2 // _SAMPLE * _SAMPLE
    return sorted({0, middle, last})


def _check_image(layout: GptLayout, name: str, path: str, size: int) -> None:
    actual = _size_of(layout, name)
    _cli_path(path)
    if size != actual:
        raise MtkError(
            f"{name}: the scatter says {size} bytes but the device has {actual}; "
            "is this firmware for this device?")
    if not os.path.isfile(path) or not os.path.getsize(path):
        raise MtkError(f"{name}: image is missing or empty")
    if is_sparse_file(path):
        try:
            info = parse_sparse_image(path)
        except SparseImageError as exc:
            raise MtkError(f"{name}: invalid Android sparse image ({exc})") from exc
        if info.unpacked_size > actual:
            raise MtkError(
                f"{name}: Android sparse image unpacked size ({info.unpacked_size} bytes) "
                f"is larger than the partition ({actual} bytes)")
        return
    # mtk silently truncates an image to the partition size.
    if os.path.getsize(path) > actual:
        raise MtkError(f"{name}: image is larger than the partition")


def _sha256(path: str, length: int) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        remaining = length
        while remaining:
            chunk = handle.read(min(_CHUNK, remaining))
            if not chunk:
                raise MtkError(f"{path} is shorter than expected")
            digest.update(chunk)
            remaining -= len(chunk)
    return digest.hexdigest()


def detect_mtk_com_port() -> str | None:
    """Return the active MediaTek COM port (e.g. COM18) via pyserial, or None."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return None
    try:
        for port in list_ports.comports():
            desc = f"{port.description or ''} {port.manufacturer or ''}".lower()
            if port.vid == 0x0E8D or any(
                k in desc for k in ("mediatek", "preloader", "mtk usb", "da usb vcom", "brom")
            ):
                return port.device
    except Exception:
        return None
    return None


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _tail(log: str | None) -> str:
    clean = _ANSI_RE.sub("", log or "")
    return "\n".join(clean.strip().splitlines()[-5:])


def classify_mtk_error(log: str) -> str:
    """Turn common MediaTek handshake failures into an actionable Arabic hint."""
    low = (log or "").lower()
    if not low:
        return ""
    if any(k in low for k in ("error on sending payload", "kamakiri", "payload.bin")):
        return (
            "التشخيص: فشل إرسال حمولة BROM (Kamakiri) — افصل الكابل وأعد التوصيل مطفأً؛ "
            "ثبّت UsbDk وأعد تشغيل ويندوز، أو أضف ملف DA + Preloader مطابقين واستخدم وضع Serial COM."
        )
    if any(k in low for k in ("0x1d18", "sla_challenge", "status_sla", "sla required", "daa_sig_verify")):
        return "التشخيص: الهاتف يطلب مصادقة SLA/DAA — استخدم ملف DA V6 الموقّع للشركة أو Auth معتمد."
    if any(k in low for k in ("emi_cfg", "dram init", "status_emi", "ext_ram", "c0050003")):
        return "التشخيص: فشل تهيئة الذاكرة (EMI/DRAM) — أرفق ملف Preloader مطابقاً للموديل والحماية."
    if any(k in low for k in ("sec_img_type_mismatch", "da signature", "pk_hash", "0xc0020029")):
        return "التشخيص: توقيع ملف DA لا يطابق الشركة (PK_HASH) — اختر DA الصحيح من Settings."
    if "brom" in low and any(k in low for k in ("disabled", "locked", "not allowed", "0x7024")):
        return "التشخيص: BROM مغلق — بدّل وضع الاتصال في Settings إلى Serial COM (Preloader)."
    return ""


def _usbdk_ready() -> bool:
    """True if Windows has the UsbDk driver service installed."""
    try:
        from sryatool.core.drivers import usbdk_installed
        return bool(usbdk_installed())
    except Exception:
        return False
