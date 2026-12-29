"""Qualcomm EDL 9008 (Sahara + Firehose) backend over the ``edl`` CLI.

!!! UNTESTED AGAINST HARDWARE. IT HAS NEVER RUN AGAINST a real EDL 9008 device. !!!
Validate on a non-critical device first, read-only operations (``read_info``,
backup) before any write or erase. Writing stays disabled unless ``allow_write``
is set.

Supports:
* Sahara device identification (HWID / MSM_ID, PK_HASH, Serial, SoC name);
* Automatic Firehose programmer matching by (HWID, PK_HASH) from
  ``loaders/qualcomm/index.json`` without guessing;
* Multi-LUN UFS & eMMC GPT partition table parsing (``edl printgpt``);
* Read-only partition & EFS/NV backups (``modemst1``, ``modemst2``, ``fsg``, ``persist``);
* Guarded partition erasing (``frp``, ``config``, ``cache``, ``userdata``, ``metadata``, ``misc``)
  with mandatory post-erase read-back blank verification (``0x00`` / ``0xFF``);
* ``rawprogram*.xml`` parsing and guarded partition flashing with SHA-256 read-back;
* Strictly fail-closed (``allow_write=False`` by default) and strictly blocks any
  write/erase to Qualcomm identity/NV/boot partitions (``modemst1/2``, ``fsg``,
  ``fsc``, ``persist``, ``xbl``, ``sbl1``, ``tz``, ``rpm``, ``devinfo``, etc.).
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass

from sryatool.core.qcom_loaders import (
    INDEX_NAME as QCOM_INDEX_NAME,
    QcomLoaderError,
    find_firehose,
    load_firehose_index,
    normalize_hwid,
    normalize_pk_hash,
    soc_from_hwid,
    validate_firehose_file,
    verify_firehose_entry,
)
from sryatool.engines.mtk_engine import ReadCancelled, unsafe_to_wipe
from sryatool.scatter.parser import is_protected

INFO_TIMEOUT = 3 * 60
READ_TIMEOUT = 2 * 60 * 60
WRITE_TIMEOUT = 4 * 60 * 60

_SAFE_NAME = re.compile(r"[A-Za-z0-9_-]+")
_HWID_LOG_RE = re.compile(r"\b(?:HWID|MSM_ID)\s*[:=]\s*(0x[0-9A-Fa-f]{6,16})", re.IGNORECASE)
_PK_HASH_LOG_RE = re.compile(r"\bPK_HASH\s*[:=]\s*(?:0x)?([0-9A-Fa-f]{16,64})", re.IGNORECASE)
_SERIAL_LOG_RE = re.compile(r"\bSerial\s*[:=]\s*(0x[0-9A-Fa-f]+)", re.IGNORECASE)
_STORAGE_LOG_RE = re.compile(r"\b(?:Storage|Memory|TargetName)\s*[:=]\s*([^\r\n]+)", re.IGNORECASE)
_SECTOR_SIZE_RE = re.compile(r"\b(?:Sector\s*size|SECTOR_SIZE_IN_BYTES)\s*[:=]\s*(\d+)", re.IGNORECASE)
_LUN_HDR_RE = re.compile(r"^\s*Lun\s+(\d+)\s*:", re.IGNORECASE)
# Matches bkerler/edl printgpt lines, e.g.:
#   frp:     Offset 0x0000000000100000, Length 0x0000000000080000, Flags ...
#   boot_a:  Offset 0x0000000004000000, Length 0x0000000004000000 ...
_GPT_LINE_RE = re.compile(
    r"^\s*([A-Za-z0-9_-]+)\s*:\s*Offset\s+(0x[0-9A-Fa-f]+)\s*,\s*Length\s+(0x[0-9A-Fa-f]+)",
    re.IGNORECASE,
)
_SAMPLE = 64 * 1024  # 64 KiB read-back blank verification sample
_CHUNK = 1024 * 1024


class QcomError(RuntimeError):
    pass


@dataclass(frozen=True)
class RawProgramItem:
    label: str
    filename: str
    start_sector: int
    num_sectors: int
    sector_size: int
    lun: int = 0

    @property
    def size_bytes(self) -> int:
        return self.num_sectors * self.sector_size


def default_qcom_command(bundle_dir: str | None = None) -> list[str] | None:
    """Return command to invoke Qualcomm ``edl`` CLI if bundled, on PATH, or installed."""
    if bundle_dir:
        for name in ("edl.exe", "edl"):
            bundled = os.path.join(bundle_dir, "vendor", "qcom", name)
            if os.path.isfile(bundled):
                return [bundled]
    found = shutil.which("edl")
    if found:
        return [found]
    if not getattr(sys, "frozen", False) and importlib.util.find_spec("edlclient") is not None:
        return [sys.executable, "-m", "edlclient.edl"]
    return None


def parse_sahara_telemetry(log: str) -> dict[str, str]:
    """Extract HWID, PK_HASH, Serial, and inferred SoC from Sahara/EDL output."""
    info: dict[str, str] = {}
    text = log or ""
    m_hw = _HWID_LOG_RE.search(text)
    if m_hw:
        try:
            hw = normalize_hwid(m_hw.group(1))
            info["hwid"] = f"0x{hw}"
            soc = soc_from_hwid(hw)
            if soc:
                info["chipset"] = soc
        except QcomLoaderError:
            pass
    m_pk = _PK_HASH_LOG_RE.search(text)
    if m_pk:
        try:
            info["pk_hash"] = normalize_pk_hash(m_pk.group(1))
        except QcomLoaderError:
            pass
    m_ser = _SERIAL_LOG_RE.search(text)
    if m_ser:
        info["serial"] = m_ser.group(1).lower()
    return info


def parse_edl_gpt(stdout: str) -> tuple[dict[str, tuple[int, int]], dict[str, int]]:
    """Parse ``edl printgpt`` output into (name -> (start, size), name -> lun)."""
    partitions: dict[str, tuple[int, int]] = {}
    luns: dict[str, int] = {}
    current_lun = 0
    for line in (stdout or "").splitlines():
        m_lun = _LUN_HDR_RE.match(line)
        if m_lun:
            current_lun = int(m_lun.group(1))
            continue
        m_part = _GPT_LINE_RE.match(line)
        if not m_part:
            continue
        name = m_part.group(1).strip().lower()
        if not _SAFE_NAME.fullmatch(name):
            continue
        offset = int(m_part.group(2), 16)
        length = int(m_part.group(3), 16)
        if length <= 0:
            continue
        if name not in partitions:
            partitions[name] = (offset, length)
            luns[name] = current_lun
    return partitions, luns


def _parse_start_sector(raw: str) -> int:
    """Start sector as an int, or ``-1`` when it cannot be resolved here.

    Qualcomm ``rawprogram*.xml`` writes decimals with a trailing dot ("262144.")
    and sometimes disk-relative formulas ("NUM_DISK_SECTORS-33."). Those formulas
    need the device's disk size and cannot be evaluated at parse time, so this
    returns ``-1`` (a value a raw-sector writer must reject) rather than silently
    falling back to ``0`` -- sector 0 is the primary GPT, so a wrong ``0`` here
    would overwrite the partition table. Decimal and ``0x`` hex parse normally.
    """
    token = raw.strip().rstrip(".").strip()
    try:
        value = int(token, 0)
    except ValueError:
        return -1
    return value if value >= 0 else -1


def parse_rawprogram_xml(xml_text: str) -> list[RawProgramItem]:
    """Parse a Qualcomm ``rawprogram*.xml`` file into downloadable partition entries."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise QcomError(f"could not parse rawprogram XML: {exc}") from exc
    items: list[RawProgramItem] = []
    for elem in root.iter():
        if elem.tag.lower() != "program":
            continue
        label = (elem.attrib.get("label") or "").strip()
        filename = (elem.attrib.get("filename") or "").strip()
        if not label or not filename:
            continue
        if not _SAFE_NAME.fullmatch(label):
            continue
        try:
            sector_size = int(elem.attrib.get("SECTOR_SIZE_IN_BYTES") or "512", 0)
            num_sectors = int(elem.attrib.get("num_partition_sectors") or "0", 0)
            start_sector = _parse_start_sector(elem.attrib.get("start_sector") or "0")
            lun = int(elem.attrib.get("physical_partition_number") or "0", 0)
        except ValueError:
            continue
        if sector_size <= 0 or num_sectors <= 0:
            continue
        items.append(RawProgramItem(label, filename, start_sector, num_sectors, sector_size, lun))
    return items


def _sha256_file(path: str, length: int) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        remaining = length
        while remaining:
            chunk = handle.read(min(_CHUNK, remaining))
            if not chunk:
                raise QcomError(f"{path} is shorter than expected")
            h.update(chunk)
            remaining -= len(chunk)
    return h.hexdigest()


class QcomBackend:
    """Real Qualcomm EDL 9008 adapter over ``edl`` CLI; strictly fail-closed."""

    def __init__(
        self,
        command: list[str],
        work_dir: str,
        loader: str = "",
        loaders_dir: str = "",
        memory: str = "auto",
        allow_write: bool = False,
        run: Callable | None = None,
        trace: Callable[[str], None] = lambda text: None,
    ):
        self._command = list(command)
        self._work_dir = os.path.abspath(work_dir)
        self._loader = os.path.abspath(loader) if loader else ""
        self._loaders_dir = os.path.abspath(loaders_dir) if loaders_dir else ""
        self._memory = memory if memory in ("auto", "ufs", "emmc") else "auto"
        self._allow_write = bool(allow_write)
        self._run = run or self._run_process
        self._trace = trace
        self._lock = threading.Lock()
        self._process = None
        self._reading = False
        self._cancelled = False

    @property
    def writing_enabled(self) -> bool:
        return self._allow_write

    def set_writing_enabled(self, enabled: bool) -> None:
        self._allow_write = bool(enabled)

    def set_loader(self, loader: str = "", memory: str | None = None) -> None:
        self._loader = os.path.abspath(loader) if loader else ""
        if memory is not None and memory in ("auto", "ufs", "emmc"):
            self._memory = memory

    def _require_writing(self) -> None:
        if not self._allow_write:
            raise QcomError(
                "Qualcomm EDL writing/erasing is disabled: enable write mode in Settings "
                "or set SRYATOOL_ENABLE_WRITE=1"
            )

    def _resolve_loader(self, hwid: str | None = None, pk_hash: str | None = None,
                        soc: str | None = None) -> tuple[str, str]:
        """Return (loader_path, memory_type). Raises QcomLoaderError if none/ambiguous/invalid."""
        if self._loader:
            validate_firehose_file(self._loader)
            return self._loader, self._memory

        index_path = (
            os.path.join(self._loaders_dir, "qualcomm", QCOM_INDEX_NAME)
            if self._loaders_dir else ""
        )
        if not index_path or not os.path.isfile(index_path):
            raise QcomLoaderError(
                "none",
                f"no Firehose loader configured (HWID={hwid or '?'}, PK_HASH={(pk_hash or '?')[:16]})",
            )
        entries = load_firehose_index(index_path)
        entry = find_firehose(entries, hw_id=hwid, pk_hash=pk_hash, soc=soc)
        if entry is None:
            raise QcomLoaderError(
                "none",
                f"no matching Firehose in index for HWID={hwid or '?'} PK_HASH={(pk_hash or '?')[:16]}",
            )
        problems = verify_firehose_entry(entry)
        if problems:
            raise QcomLoaderError("damaged", "; ".join(problems))
        mem = self._memory if self._memory != "auto" else entry.memory
        return entry.path, mem

    def _memory_args(self, memory: str) -> list[str]:
        return [f"--memory={memory}"] if memory in ("ufs", "emmc") else []

    def _probe_and_resolve(self) -> tuple[dict[str, str], str, str]:
        """If manual loader is set, validate it; else probe Sahara for HWID/PK_HASH and auto-match."""
        if self._loader:
            loader_path, mem = self._resolve_loader()
            return {}, loader_path, mem
        # Probe Sahara without flashing anything to capture HWID & PK_HASH
        probe_log = self._edl(["printgpt"], INFO_TIMEOUT, allow_fail=True)
        telemetry = parse_sahara_telemetry(probe_log)
        loader_path, mem = self._resolve_loader(
            hwid=telemetry.get("hwid"),
            pk_hash=telemetry.get("pk_hash"),
            soc=telemetry.get("chipset"),
        )
        return telemetry, loader_path, mem

    def read_info(self) -> dict:
        """Read Qualcomm EDL Sahara IDs, storage type/size, and matched Firehose."""
        with self._cancellable():
            try:
                telemetry, loader_path, mem = self._probe_and_resolve()
            except QcomLoaderError as exc:
                # Surface Sahara HWID/PK_HASH even when Firehose is missing/ambiguous!
                probe_log = ""
                if not self._loader:
                    with contextlib.suppress(QcomError):
                        probe_log = self._edl(["printgpt"], INFO_TIMEOUT, allow_fail=True)
                tel = parse_sahara_telemetry(probe_log)
                out: dict = {
                    "chipset": tel.get("chipset") or "Qualcomm EDL 9008",
                    "storage": None,
                    "loader_error": str(exc),
                }
                if tel.get("hwid"):
                    out["hwid"] = tel["hwid"]
                if tel.get("pk_hash"):
                    out["pk_hash"] = tel["pk_hash"]
                return out

            log = self._edl(
                ["--loader", loader_path, *self._memory_args(mem), "printgpt"],
                INFO_TIMEOUT,
            )
            tel = {**telemetry, **parse_sahara_telemetry(log)}
            table, luns = parse_edl_gpt(log)

        total_gib = sum(sz for _off, sz in table.values()) / (1024 ** 3)
        is_ufs = (
            mem == "ufs"
            or "ufs" in log.lower()
            or any(lun > 0 for lun in luns.values())
        )
        storage_kind = "UFS" if is_ufs else "eMMC"
        result: dict = {
            "chipset": tel.get("chipset") or "Qualcomm EDL 9008",
            "storage": f"{storage_kind} {total_gib:.1f} GiB ({len(table)} partitions)",
            "loader_files": os.path.basename(loader_path),
        }
        if tel.get("hwid"):
            result["hwid"] = tel["hwid"]
        if tel.get("pk_hash"):
            result["pk_hash"] = tel["pk_hash"]
        if tel.get("serial"):
            result["serial"] = tel["serial"]
        return result

    def list_partitions(self) -> dict[str, tuple[int, int]]:
        """Read the Qualcomm GPT partition table via Firehose."""
        with self._cancellable():
            table, _luns, _loader, _mem = self._read_table()
        return table

    def _read_table(self) -> tuple[dict[str, tuple[int, int]], dict[str, int], str, str]:
        _tel, loader_path, mem = self._probe_and_resolve()
        log = self._edl(
            ["--loader", loader_path, *self._memory_args(mem), "printgpt"],
            INFO_TIMEOUT,
        )
        table, luns = parse_edl_gpt(log)
        if not table:
            raise QcomError(f"could not read Qualcomm GPT partition table\n{_tail(log)}")
        return table, luns, loader_path, mem

    def read_partition(self, name: str, out_path: str, progress_cb) -> bool:
        """Dump one Qualcomm partition (including EFS/modemst/persist) to ``out_path``."""
        if not _SAFE_NAME.fullmatch(name):
            raise QcomError(f"unsafe partition name: {name!r}")
        table, luns, loader_path, mem = self._read_table()
        key = name.lower()
        if key not in table:
            raise QcomError(f"the Qualcomm device has no partition named {name}")
        _start, expected_size = table[key]
        lun = luns.get(key, 0)
        target = os.path.abspath(out_path)
        if os.path.exists(target):
            os.unlink(target)

        progress_cb(name, 0)
        args = ["--loader", loader_path, *self._memory_args(mem)]
        if lun > 0:
            args.append(f"--lun={lun}")
        args.extend(["r", name, target])
        log = self._edl(args, READ_TIMEOUT)
        got = os.path.getsize(target) if os.path.isfile(target) else 0
        if got != expected_size:
            raise QcomError(
                f"short read of {name}: {got} of {expected_size} bytes\n{_tail(log)}"
            )
        progress_cb(name, 100)
        return True

    def erasable(self, names: list[str]) -> list[str]:
        """Return which allowed Qualcomm partitions exist on the connected device."""
        self._require_erasable(names)
        with self._cancellable():
            table, _luns, _loader, _mem = self._read_table()
        return [name for name in names if name.lower() in table]

    def erase_partition(self, name: str, progress_cb) -> bool:
        """Erase one allowed Qualcomm partition and verify blank via read-back."""
        self._require_erasable([name])
        if not _SAFE_NAME.fullmatch(name):
            raise QcomError(f"unsafe partition name: {name!r}")
        table, luns, loader_path, mem = self._read_table()
        key = name.lower()
        if key not in table:
            raise QcomError(f"the Qualcomm device has no partition named {name}")
        _start, size = table[key]
        lun = luns.get(key, 0)
        base_args = ["--loader", loader_path, *self._memory_args(mem)]
        if lun > 0:
            base_args.append(f"--lun={lun}")

        progress_cb(name, 0)
        self._edl([*base_args, "e", name], WRITE_TIMEOUT)
        progress_cb(name, 50)

        os.makedirs(self._work_dir, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self._work_dir) as folder:
            sample_path = os.path.join(folder, f"verify_{name}.bin")
            self._edl([*base_args, "r", name, sample_path], READ_TIMEOUT)
            if not os.path.isfile(sample_path):
                raise QcomError(f"{name} was erased but verification dump was not created")
            check_len = min(_SAMPLE, size) if size > 0 else _SAMPLE
            with open(sample_path, "rb") as handle:
                head = handle.read(check_len)
                blocks = [head]
                if size > check_len:
                    # Sample the middle and the end too, matching the MTK backend,
                    # so leftover data between the ends can't slip past the check.
                    middle = max(0, (size // 2) - (check_len // 2))
                    handle.seek(middle)
                    blocks.append(handle.read(check_len))
                    handle.seek(max(0, size - check_len))
                    blocks.append(handle.read(check_len))
            for block in blocks:
                if not block or block not in (bytes(len(block)), b"\xff" * len(block)):
                    raise QcomError(f"erasing {name} failed: partition still holds non-blank data")
        progress_cb(name, 100)
        return True

    def write_partition(self, name: str, path: str, progress_cb) -> bool:
        """Write one non-protected Qualcomm partition and verify by SHA-256 read-back."""
        self._require_writing()
        if not _SAFE_NAME.fullmatch(name):
            raise QcomError(f"unsafe partition name: {name!r}")
        if is_protected(name, "qcom"):
            raise QcomError(f"writing a protected Qualcomm partition is forbidden: {name}")
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            raise QcomError(f"{name}: image is missing or empty: {path}")

        table, luns, loader_path, mem = self._read_table()
        key = name.lower()
        if key not in table:
            raise QcomError(f"the Qualcomm device has no partition named {name}")
        _start, part_size = table[key]
        img_size = os.path.getsize(path)
        if img_size > part_size:
            raise QcomError(f"{name}: image ({img_size} bytes) is larger than partition ({part_size} bytes)")

        lun = luns.get(key, 0)
        base_args = ["--loader", loader_path, *self._memory_args(mem)]
        if lun > 0:
            base_args.append(f"--lun={lun}")
        expected = _sha256_file(path, img_size)

        progress_cb(name, 0)
        self._edl([*base_args, "w", name, os.path.abspath(path)], WRITE_TIMEOUT)
        progress_cb(name, 50)

        os.makedirs(self._work_dir, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self._work_dir) as folder:
            copy = os.path.join(folder, "readback.bin")
            self._edl([*base_args, "r", name, copy], READ_TIMEOUT)
            if not os.path.isfile(copy) or os.path.getsize(copy) < img_size:
                raise QcomError(f"{name} was written but read-back verification failed")
            actual = _sha256_file(copy, img_size)
        if actual != expected:
            raise QcomError(f"verification failed: {name} differs from {path}")
        progress_cb(name, 100)
        return True

    def _require_erasable(self, names: list[str]) -> None:
        refused = [
            name for name in names
            if name in unsafe_to_wipe(names, "qcom") or is_protected(name, "qcom")
        ]
        if refused:
            raise QcomError(f"erasing is not allowed for: {', '.join(map(repr, refused))}")
        self._require_writing()

    @contextlib.contextmanager
    def _cancellable(self):
        with self._lock:
            self._reading, self._cancelled = True, False
        try:
            yield
        except (QcomError, QcomLoaderError) as exc:
            if self._cancelled:
                raise ReadCancelled("cancelled") from exc
            raise
        finally:
            with self._lock:
                self._reading = False

    def cancel_read(self) -> None:
        with self._lock:
            if self._reading:
                self._cancelled = True
                if self._process is not None:
                    self._process.kill()

    def _run_process(self, argv, timeout, **kwargs) -> subprocess.CompletedProcess:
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

    def _edl(self, args: list[str], timeout: float, allow_fail: bool = False) -> str:
        argv = [*self._command, *args]
        os.makedirs(self._work_dir, exist_ok=True)
        self._trace(f"$ edl {' '.join(args)}")
        try:
            result = self._run(
                argv,
                cwd=self._work_dir,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            output = exc.output or ""
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            self._trace(f"{output}\n(timed out)")
            raise QcomError(
                f"edl did not finish in {timeout} s; reconnect the phone in Qualcomm EDL 9008 mode"
            ) from exc
        except FileNotFoundError as exc:
            raise QcomError(f"Qualcomm edl tool not found: {exc}") from exc
        self._trace(f"{result.stdout or ''}\n(exit code {result.returncode})")
        if result.returncode != 0 and not allow_fail:
            raise QcomError(f"edl exited with {result.returncode}\n{_tail(result.stdout)}")
        return result.stdout or ""


def _tail(log: str | None) -> str:
    return "\n".join((log or "").strip().splitlines()[-5:])
