"""Unisoc / Spreadtrum (SPD) backend over the ``spd_dump`` CLI.

Drives ``spd_dump`` in single-session mode using raw FDL1 and FDL2 binaries
supplied by the technician. Enforces strict safety guards:
* rejects encrypted Pandora ``PND_SPRD`` / ``ustar`` archives before touching USB;
* executes full wipe flows (partition_list -> filter present -> erase_part ->
  read_part blank verify -> reset) inside ONE interactive ``spd_dump`` session
  so FDL2 is never lost between commands on real Unisoc hardware (e.g. Itel A70);
* protected boot & NV identity partitions (splloader, uboot, fixnv1/2,
  runtimenv1/2, prodnv) can be backed up (read) but are NEVER erased;
* only partitions in ``SPD_SAFE_WIPE_PARTITIONS`` may be erased;
* every erase is followed by read-back sampling to verify the partition is blank;
* writing/erasing is gated by ``allow_write``.
"""

import contextlib
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable

from sryatool.engines.mtk_engine import ReadCancelled, unsafe_to_wipe
from sryatool.scatter.parser import is_protected

INFO_TIMEOUT = 3 * 60
READ_TIMEOUT = 2 * 60 * 60
WRITE_TIMEOUT = 30 * 60

_SAFE_NAME = re.compile(r"[A-Za-z0-9_-]+")
_HEX_ADDR = re.compile(r"^(?:0x)?[0-9A-Fa-f]{1,16}$")
_SIZE_UNIT = {"b": 1, "k": 1024, "kb": 1024, "m": 1024**2, "mb": 1024**2,
              "g": 1024**3, "gb": 1024**3}
_TEXT_ROW = re.compile(
    r"^\s*\d+\s+([A-Za-z0-9_-]+)\s+([0-9]+(?:\.[0-9]+)?)\s*([KMGkmg][Bb]?|[Bb])?\b"
)
_CHIP_LINE = re.compile(r"(?:chip|soc|id)\s*[:=]\s*([A-Za-z0-9_ -]+)", re.IGNORECASE)
_SAMPLE = 64 * 1024  # 64 KiB blank check sample (fits even small frp/misc partitions)


class SpdError(RuntimeError):
    pass


def default_spd_command(bundle_dir: str | None = None) -> list[str] | None:
    """Return [path_to_spd_dump] if bundled or on PATH, else None."""
    if bundle_dir:
        for name in ("spd_dump.exe", "spd_dump"):
            bundled = os.path.join(bundle_dir, "vendor", "spd", name)
            if os.path.isfile(bundled):
                return [bundled]
    found = shutil.which("spd_dump")
    return [found] if found else None


def normalize_hex_addr(value: str) -> str:
    text = (value or "").strip()
    if not _HEX_ADDR.fullmatch(text):
        raise SpdError(f"invalid FDL load address: {value!r} (expected hex like 0x5000)")
    return hex(int(text, 16))


def is_encrypted_fdl(path: str) -> bool:
    """Detect proprietary Pandora PND_SPRD files or ustar tar archives incompatible with spd_dump."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(540)
    except OSError:
        return False
    return b"PND_SPRD" in head or (len(head) > 262 and head[257:262] == b"ustar")


def validate_fdl_file(path: str, role: str) -> None:
    """Verify an FDL file exists, is non-empty, and is not an encrypted Pandora archive."""
    if not path or not os.path.isfile(path):
        raise SpdError(
            f"{role} file is missing; pick FDL1 and FDL2 in Settings before running SPD operations"
        )
    if os.path.getsize(path) == 0:
        raise SpdError(f"{role} file is empty: {os.path.basename(path)}")
    if is_encrypted_fdl(path):
        raise SpdError(
            f"{role} ({os.path.basename(path)}) is an encrypted Pandora archive (PND_SPRD/ustar) "
            "and cannot be used with spd_dump; extract raw fdl1.bin and fdl2.bin from an official .pac firmware"
        )


def parse_partition_xml(xml_text: str) -> dict[str, tuple[int, int]]:
    """Parse ``spd_dump`` partition_list XML into name -> (start, size_bytes)."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise SpdError(f"could not parse SPD partition XML: {exc}") from exc
    result: dict[str, tuple[int, int]] = {}
    offset = 0
    for elem in root.iter():
        if elem.tag.lower() != "partition":
            continue
        name = (elem.attrib.get("id") or elem.attrib.get("name") or "").strip()
        raw_size = (elem.attrib.get("size") or "").strip()
        if not name or not raw_size or not _SAFE_NAME.fullmatch(name):
            continue
        size = _parse_size_mb(raw_size)
        if size <= 0:
            continue
        key = name.lower()
        if key not in result:
            result[key] = (offset, size)
            offset += size
    return result


def parse_partition_text(stdout: str) -> dict[str, tuple[int, int]]:
    """Fallback parser for ``spd_dump`` stdout partition tables."""
    result: dict[str, tuple[int, int]] = {}
    offset = 0
    for line in (stdout or "").splitlines():
        match = _TEXT_ROW.match(line)
        if not match:
            continue
        name, num_str, unit = match.group(1), match.group(2), (match.group(3) or "m").lower()
        if not _SAFE_NAME.fullmatch(name):
            continue
        mult = _SIZE_UNIT.get(unit, 1024**2)
        size = int(float(num_str) * mult)
        if size <= 0:
            continue
        key = name.lower()
        if key not in result:
            result[key] = (offset, size)
            offset += size
    return result


def _parse_size_mb(raw: str) -> int:
    text = raw.strip().lower()
    if text in ("0xffffffff", "-1"):
        return 0
    if text.startswith("0x"):
        return int(text, 16)
    for suffix, mult in (("gb", 1024**3), ("mb", 1024**2), ("kb", 1024),
                         ("g", 1024**3), ("m", 1024**2), ("k", 1024), ("b", 1)):
        if text.endswith(suffix):
            return int(float(text[:-len(suffix)]) * mult)
    return int(float(text) * 1024 * 1024)


def _load_table_from_run(xml_path: str, log: str) -> dict[str, tuple[int, int]]:
    table: dict[str, tuple[int, int]] = {}
    if os.path.isfile(xml_path) and os.path.getsize(xml_path) > 0:
        with open(xml_path, encoding="utf-8", errors="replace") as handle:
            table = parse_partition_xml(handle.read())
    if not table:
        table = parse_partition_text(log)
    if not table:
        raise SpdError(f"could not read SPD partition table\n{_tail(log)}")
    return table


def _try_parse_xml_file(xml_path: str) -> dict[str, tuple[int, int]] | None:
    """Return parsed partition table once ``xml_path`` is fully written, else None."""
    try:
        if not os.path.isfile(xml_path) or os.path.getsize(xml_path) == 0:
            return None
        with open(xml_path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        if not text.strip():
            return None
        table = parse_partition_xml(text)
        return table or None
    except (OSError, SpdError):
        return None


def _verify_blank_samples(
    samples: list[tuple[str, str]],
    table: dict[str, tuple[int, int]],
    progress_cb,
) -> None:
    for name, sample_path in samples:
        key = name.lower()
        if key not in table:
            raise SpdError(f"the SPD device has no partition named {name}")
        _start, size = table[key]
        progress_cb(name, 50)
        if not os.path.isfile(sample_path):
            raise SpdError(
                f"{name} was erased but could not be verified: verification dump was not created"
            )
        with open(sample_path, "rb") as handle:
            data = handle.read()
        expected_len = min(_SAMPLE, size) if size > 0 else _SAMPLE
        if len(data) != expected_len and len(data) != _SAMPLE:
            raise SpdError(
                f"{name} verification read size mismatch: {len(data)} of {expected_len} bytes"
            )
        if not data or data not in (bytes(len(data)), b"\xff" * len(data)):
            raise SpdError(f"erasing {name} failed: partition still holds non-blank data")
        progress_cb(name, 100)


class SpdBackend:
    """Real Unisoc/SPD adapter over ``spd_dump``; every method raises on failure."""

    def __init__(
        self,
        command: list[str],
        work_dir: str,
        fdl1: str = "",
        fdl1_addr: str = "0x5000",
        fdl2: str = "",
        fdl2_addr: str = "0x9efffe00",
        allow_write: bool = False,
        wait_seconds: int = 180,
        run: Callable | None = None,
        trace: Callable[[str], None] = lambda text: None,
    ):
        self._command = list(command)
        self._work_dir = os.path.abspath(work_dir)
        self._fdl1 = ""
        self._fdl1_addr = "0x5000"
        self._fdl2 = ""
        self._fdl2_addr = "0x9efffe00"
        self.set_files(fdl1, fdl1_addr, fdl2, fdl2_addr)
        self._allow_write = bool(allow_write)
        self._wait_seconds = int(wait_seconds)
        self._custom_run = run is not None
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

    def set_files(
        self,
        fdl1: str = "",
        fdl1_addr: str = "0x5000",
        fdl2: str = "",
        fdl2_addr: str = "0x9efffe00",
    ) -> None:
        self._fdl1 = os.path.abspath(fdl1) if fdl1 else ""
        self._fdl1_addr = (fdl1_addr or "0x5000").strip()
        self._fdl2 = os.path.abspath(fdl2) if fdl2 else ""
        self._fdl2_addr = (fdl2_addr or "0x9efffe00").strip()

    def _require_writing(self) -> None:
        if not self._allow_write:
            raise SpdError(
                "SPD writing/erasing is disabled: enable write mode in Settings "
                "or set SRYATOOL_ENABLE_WRITE=1"
            )

    def _fdl_prefix(self) -> list[str]:
        validate_fdl_file(self._fdl1, "FDL1")
        validate_fdl_file(self._fdl2, "FDL2")
        addr1 = normalize_hex_addr(self._fdl1_addr)
        addr2 = normalize_hex_addr(self._fdl2_addr)
        return [
            "--wait", str(self._wait_seconds),
            "fdl", self._fdl1, addr1,
            "fdl", self._fdl2, addr2,
            "exec",
        ]

    def read_info(self) -> dict:
        """Read SPD partition summary and chip banner (read-only)."""
        with self._cancellable():
            table, log = self._read_table()
        chip_match = _CHIP_LINE.search(log)
        total_gib = sum(size for _start, size in table.values()) / (1024**3)
        return {
            "chipset": chip_match.group(1).strip() if chip_match else "Unisoc / SPD",
            "storage": f"{total_gib:.1f} GiB ({len(table)} partitions)",
            "fdl": f"{os.path.basename(self._fdl1)}, {os.path.basename(self._fdl2)}",
        }

    def list_partitions(self) -> dict[str, tuple[int, int]]:
        """Read the phone's partition table using FDL1+FDL2."""
        with self._cancellable():
            table, _log = self._read_table()
        return table

    def read_partition(self, name: str, out_path: str, progress_cb) -> bool:
        """Dump one SPD partition to ``out_path`` in ONE single spd_dump session."""
        return self.read_partitions([(name, out_path)], progress_cb)

    def read_partitions(self, items: list[tuple[str, str]], progress_cb) -> bool:
        """Dump one or more SPD partitions in ONE single chained spd_dump session."""
        if not items:
            return True
        targets: list[tuple[str, str]] = []
        for name, out_path in items:
            if not _SAFE_NAME.fullmatch(name):
                raise SpdError(f"unsafe partition name: {name!r}")
            target = os.path.abspath(out_path)
            if os.path.exists(target):
                os.unlink(target)
            targets.append((name, target))
            progress_cb(name, 0)

        os.makedirs(self._work_dir, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self._work_dir) as folder:
            xml_path = os.path.join(folder, "partitions.xml")
            actions = ["partition_list", xml_path]
            for name, target in targets:
                actions.extend(["r", name, target])
            log = self._spd(actions, READ_TIMEOUT)
            table = _load_table_from_run(xml_path, log)

        for name, target in targets:
            key = name.lower()
            if key not in table:
                raise SpdError(f"the SPD device has no partition named {name}")
            _start, expected_size = table[key]
            got = os.path.getsize(target) if os.path.isfile(target) else 0
            if got <= 0 or (expected_size > 0 and got != expected_size):
                raise SpdError(
                    f"short read of {name}: {got} of {expected_size} bytes\n{_tail(log)}"
                )
            progress_cb(name, 100)
        return True

    def erasable(self, names: list[str]) -> list[str]:
        """Return which allowed partitions exist on the connected SPD device."""
        self._require_erasable(names)
        with self._cancellable():
            table, _log = self._read_table()
        return [name for name in names if name.lower() in table]

    def erase_partition(self, name: str, progress_cb) -> bool:
        """Erase one allowed SPD partition and verify blank in ONE single spd_dump session."""
        self.erase_many([name], progress_cb)
        return True

    def erase_many(self, names: list[str], progress_cb) -> list[str]:
        """Erase and blank-verify multiple allowed SPD partitions in ONE single spd_dump session."""
        if not names:
            return []
        self._require_erasable(names)
        for name in names:
            if not _SAFE_NAME.fullmatch(name):
                raise SpdError(f"unsafe partition name: {name!r}")
            progress_cb(name, 0)

        os.makedirs(self._work_dir, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self._work_dir) as folder:
            xml_path = os.path.join(folder, "partitions.xml")
            actions = ["partition_list", xml_path]
            samples: list[tuple[str, str]] = []
            for idx, name in enumerate(names):
                sample_path = os.path.join(folder, f"sample_{idx}_{name}.bin")
                samples.append((name, sample_path))
                actions.extend([
                    "erase_part", name,
                    "read_part", name, "0", hex(_SAMPLE), sample_path,
                ])
            log = self._spd(actions, WRITE_TIMEOUT)
            table = _load_table_from_run(xml_path, log)
            _verify_blank_samples(samples, table, progress_cb)
        return list(names)

    def wipe_session(
        self,
        names: list[str],
        progress_cb,
        before_erase: Callable[[list[str]], bool] | None = None,
    ) -> tuple[list[str], list[str]]:
        """Discover present partitions, optionally confirm/commit, erase and verify in ONE session.

        Returns ``(erased, skipped)``. On real ``spd_dump`` subprocesses this runs
        inside a single interactive ``spd_dump`` process (sending ``partition_list``
        first, filtering to present partitions, then sending ``erase_part``,
        ``read_part`` and ``reset`` without ever disconnecting FDL2).
        """
        if not names:
            return [], []
        self._require_erasable(names)
        for name in names:
            if not _SAFE_NAME.fullmatch(name):
                raise SpdError(f"unsafe partition name: {name!r}")

        if not self._custom_run:
            return self._interactive_wipe_session(names, progress_cb, before_erase)

        # Injected fake runner (unit tests): read table once, commit, then one chained erase.
        with self._cancellable():
            table, _log = self._read_table()
        present = [name for name in names if name.lower() in table]
        skipped = [name for name in names if name not in present]
        if before_erase is not None and not before_erase(present):
            return [], skipped
        if not present:
            return [], skipped
        erased = self.erase_many(present, progress_cb)
        return erased, skipped

    def _interactive_wipe_session(
        self,
        names: list[str],
        progress_cb,
        before_erase: Callable[[list[str]], bool] | None,
    ) -> tuple[list[str], list[str]]:
        prefix = self._fdl_prefix()
        argv = [*self._command, *prefix]
        os.makedirs(self._work_dir, exist_ok=True)
        self._trace(f"$ spd_dump (single-session) wipe {', '.join(names)}")

        with tempfile.TemporaryDirectory(dir=self._work_dir) as folder:
            xml_path = os.path.join(folder, "partitions.xml")
            try:
                process = subprocess.Popen(
                    argv,
                    cwd=self._work_dir,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except FileNotFoundError as exc:
                raise SpdError(f"spd_dump executable not found: {exc}") from exc

            with self._lock:
                self._reading, self._cancelled = True, False
                self._process = process

            committed = False
            try:
                assert process.stdin is not None
                process.stdin.write(f"partition_list {xml_path}\n")
                process.stdin.flush()

                deadline = time.monotonic() + INFO_TIMEOUT
                table: dict[str, tuple[int, int]] | None = None
                while table is None:
                    with self._lock:
                        cancelled = self._cancelled
                    if cancelled:
                        raise ReadCancelled("cancelled")
                    table = _try_parse_xml_file(xml_path)
                    if table is not None:
                        break
                    if process.poll() is not None:
                        output, _ = process.communicate()
                        self._trace(f"{output or ''}\n(exit code {process.returncode})")
                        if process.returncode != 0:
                            raise SpdError(f"spd_dump exited with {process.returncode}\n{_tail(output)}")
                        table = _load_table_from_run(xml_path, output or "")
                        break
                    if time.monotonic() > deadline:
                        process.kill()
                        output, _ = process.communicate()
                        self._trace(f"{output or ''}\n(timed out)")
                        raise SpdError(
                            f"spd_dump did not finish in {INFO_TIMEOUT} s; "
                            "reconnect the phone in SPD Download mode"
                        )
                    time.sleep(0.05)

                present = [name for name in names if name.lower() in table]
                skipped = [name for name in names if name not in present]

                if before_erase is not None and not before_erase(present):
                    with contextlib.suppress(OSError, ValueError, subprocess.TimeoutExpired):
                        process.communicate(input="exit\n", timeout=10)
                    return [], skipped

                if not present:
                    with contextlib.suppress(OSError, ValueError, subprocess.TimeoutExpired):
                        process.communicate(input="exit\n", timeout=10)
                    return [], skipped

                # Past the point of no return: never kill a running erase.
                with self._lock:
                    if self._cancelled:
                        raise ReadCancelled("cancelled")
                    self._reading = False
                    committed = True

                cmds: list[str] = []
                samples: list[tuple[str, str]] = []
                for idx, name in enumerate(present):
                    progress_cb(name, 0)
                    sample_path = os.path.join(folder, f"sample_{idx}_{name}.bin")
                    samples.append((name, sample_path))
                    cmds.append(f"erase_part {name}\n")
                    cmds.append(f"read_part {name} 0 {hex(_SAMPLE)} {sample_path}\n")
                cmds.append("reset\nexit\n")

                try:
                    output, _ = process.communicate(input="".join(cmds), timeout=WRITE_TIMEOUT)
                except subprocess.TimeoutExpired as exc:
                    process.kill()
                    out_text = exc.output or ""
                    if isinstance(out_text, bytes):
                        out_text = out_text.decode("utf-8", errors="replace")
                    self._trace(f"{out_text}\n(timed out)")
                    raise SpdError(
                        f"spd_dump did not finish in {WRITE_TIMEOUT} s; "
                        "reconnect the phone in SPD Download mode"
                    ) from exc

                self._trace(f"{output or ''}\n(exit code {process.returncode})")
                if process.returncode != 0:
                    raise SpdError(
                        f"spd_dump exited with {process.returncode}\n{_tail(output)}"
                    )
                _verify_blank_samples(samples, table, progress_cb)
                return present, skipped
            except BaseException:
                if not committed and process.poll() is None:
                    with contextlib.suppress(OSError):
                        if process.stdin and not process.stdin.closed:
                            process.stdin.write("exit\n")
                            process.stdin.flush()
                            process.stdin.close()
                    with contextlib.suppress(Exception):
                        process.kill()
                        process.communicate(timeout=5)
                raise
            finally:
                with self._lock:
                    self._reading = False
                    self._process = None

    def _require_erasable(self, names: list[str]) -> None:
        refused = [
            name for name in names
            if name in unsafe_to_wipe(names, "spd") or is_protected(name, "spd")
        ]
        if refused:
            raise SpdError(f"erasing is not allowed for: {', '.join(map(repr, refused))}")
        self._require_writing()

    def _read_table(self) -> tuple[dict[str, tuple[int, int]], str]:
        os.makedirs(self._work_dir, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self._work_dir) as folder:
            xml_path = os.path.join(folder, "partitions.xml")
            log = self._spd(["partition_list", xml_path], INFO_TIMEOUT)
            table = _load_table_from_run(xml_path, log)
        return table, log

    @contextlib.contextmanager
    def _cancellable(self):
        with self._lock:
            self._reading, self._cancelled = True, False
        try:
            yield
        except SpdError as exc:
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

    def _spd(self, actions: list[str], timeout: float) -> str:
        prefix = self._fdl_prefix()
        argv = [*self._command, *prefix, *actions]
        os.makedirs(self._work_dir, exist_ok=True)
        self._trace(f"$ spd_dump {' '.join(actions)}")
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
            raise SpdError(
                f"spd_dump did not finish in {timeout} s; "
                "reconnect the phone in SPD Download mode"
            ) from exc
        except FileNotFoundError as exc:
            raise SpdError(f"spd_dump executable not found: {exc}") from exc
        self._trace(f"{result.stdout or ''}\n(exit code {result.returncode})")
        if result.returncode != 0:
            raise SpdError(
                f"spd_dump exited with {result.returncode}\n{_tail(result.stdout)}"
            )
        return result.stdout or ""


def _tail(log: str | None) -> str:
    return "\n".join((log or "").strip().splitlines()[-5:])
