"""Backup, information and restarts of Unisoc (SPD) phones through the technician's own spd_dump.

!!! NEVER RUN AGAINST A PHONE. The command line and the messages it looks for were
!!! taken from the source of github.com/TomKing062/spreadtrum_flash.

Nothing of it is shipped: the technician picks spd_dump and the chip's official FDL1
and FDL2 in the settings. It only ever gets the commands in ``_arguments``. It must
never get an erase command: that version answers ``erase_part userdata`` by erasing
``persist``, which holds the account lock on these phones. ``reboot-recovery`` writes
the start-up message in misc, so it stays off until ``allow_recovery`` is set.

One run is one connection, so all partitions are read in one go. The exit code proves
nothing. A partition counts as read only if spd_dump reported as many bytes as it
wanted to read and the file has that size.
"""

import contextlib
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import datetime

from sryatool.engines.mtk_engine import BackupResult, ReadCancelled
from sryatool.ui.strings import tr

WAIT = 180  # seconds that spd_dump waits for the phone
_SILENCE = 300  # a big partition can take minutes between two progress lines
_ADDRESS = re.compile(r"0[xX][0-9A-Fa-f]{1,8}")
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,35}")
_DONE = re.compile(
    r"Read Part Done: (\S+)\+0x([0-9a-f]+), target: 0x([0-9a-f]+), read: 0x([0-9a-f]+)")
_PERCENT = re.compile(r"^\[[= ]*\]\s*(\d+)\.\d+%")
_VERSION = re.compile(r'BSL_REP_VER: "((?:[^"\\]|\\.)*)"')
_ROW = re.compile(r"^\s*(\d+)\s+(\S+)\s+(\d+)MB$", re.MULTILINE)
_MAX_MB = 2 ** 21  # 2 TB; a bigger "size" stands for the rest of the storage
_CONNECTED = "CMD_CONNECT bootrom"
_NO_PHONE = ("find port failed", "libusb_open_device failed")


def readable_name(name: str) -> bool:
    """False for what spd_dump would take for something else than one partition.

    It also asks a question before reading userdata, which nobody could answer.
    """
    return bool(_NAME.fullmatch(name)) and not name.startswith(
        ("preset_", "userdata")) and name not in ("all", "all_lite")


class SpdDumpBackend:
    writing_enabled = False
    allow_recovery = False

    def __init__(self, work_dir: str, trace: Callable[[str], None] = lambda text: None,
                 command: list[str] | None = None):
        self._work_dir = os.path.abspath(work_dir)
        self._trace = trace  # gets every command and its full output
        self._command = command  # for tests: run this instead of the picked tool
        self.grace = 10  # seconds to end after the last partition
        self.set_files()

    def set_files(self, spd_dump: str = "", fdl1: str = "", fdl1_addr: str = "",
                  fdl2: str = "", fdl2_addr: str = "") -> None:
        """The technician's files, used from the next backup on."""
        self._tool = spd_dump
        self._fdl = ((fdl1, fdl1_addr.strip()), (fdl2, fdl2_addr.strip()))

    def problem(self, tool_only: bool = False) -> str:
        """What still has to be set in the settings, or ""."""
        missing = [] if os.path.isfile(self._tool) else [tr("spd_dump_file")]
        if tool_only:
            return f"{tr('spd_pick_first')}: {missing[0]}" if missing else ""
        for number, (path, address) in enumerate(self._fdl, start=1):
            if not os.path.isfile(path):
                missing.append(tr(f"fdl{number}_file"))
            if not _ADDRESS.fullmatch(address) or not int(address, 16):
                missing.append(tr(f"fdl{number}_addr"))
        return f"{tr('spd_pick_first')}: {', '.join(missing)}" if missing else ""

    def list_partitions(self) -> dict[str, tuple[int, int]]:
        raise RuntimeError("spd_dump reads the table and the partitions in one connection")

    def erasable(self, names: list[str]) -> list[str]:
        raise RuntimeError(tr("writing_locked"))

    def read_info(self, stopped: Callable[[], bool]) -> dict:
        """Storage and partition table; the phone restarts afterwards."""
        log = self._job(["partition_list", "parts.xml", "reset"], stopped)
        rows = [(name, int(size)) for number, name, size in _ROW.findall(log)
                if int(number)]  # 0 is the splloader, outside the table
        rows = list(dict(rows).items())  # it may print the table twice
        if not rows:
            raise RuntimeError("spd_dump: no partition table")
        kind = re.search(r"Storage is (\w+)", log)
        storage = {"emmc": "eMMC", "ufs": "UFS", "nand": "NAND"}.get(
            kind.group(1) if kind else "", "")
        total = sum(size for _name, size in rows)
        if all(size < _MAX_MB for _name, size in rows):
            storage = f"{storage} {total / 1024:.1f} GB".strip()
        slot = re.search(r"Device is using slot ([ab])", log)
        return {"storage": storage or None, **_boot_rom(log),
                **({"slot": slot.group(1).upper()} if slot else {}),
                "part_count": len(rows), "part_names": ", ".join(name for name, _ in rows)}

    def connect_diag(self, stopped: Callable[[], bool]) -> dict:
        """Move a phone from its diag port to download mode, without its keys.

        It needs no FDL, and leaves the phone waiting there.
        """
        problem = self.problem(tool_only=True)
        if problem:
            raise RuntimeError(problem)
        with self._folder() as folder:
            log, was_stopped = self._run([], folder, lambda line: None, lambda pct: None,
                                         stopped, ["--wait", str(WAIT), "--kick"], _CONNECTED)
        _raise_if_not_run(log, was_stopped)
        if _CONNECTED not in log:
            raise RuntimeError(_failure(log))
        return _boot_rom(log)

    def restart(self, recovery: bool, stopped: Callable[[], bool]) -> None:
        if recovery and not self.allow_recovery:
            raise RuntimeError(tr("writing_locked"))
        self._job(["reboot-recovery" if recovery else "reset"], stopped)

    def _job(self, commands: list[str], stopped: Callable[[], bool]) -> str:
        """Start both FDL, run ``commands``, whose last one ends spd_dump; return its log."""
        problem = self.problem()
        if problem:
            raise RuntimeError(problem)
        with self._folder() as folder:
            self._copy_fdl(folder)
            log, was_stopped = self._run([], folder, lambda line: None, lambda pct: None,
                                         stopped, [*self._connection(), *commands])
        _raise_if_not_run(log, was_stopped)
        # It ends by itself only once the phone has accepted the restart.
        if "EXEC FDL2" not in log or self._exit_code != 0:
            raise RuntimeError(_failure(log))
        return log

    @contextlib.contextmanager
    def _folder(self):
        os.makedirs(self._work_dir, exist_ok=True)
        folder = tempfile.mkdtemp(prefix="spd-", dir=self._work_dir)
        try:
            yield folder
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _copy_fdl(self, folder: str) -> None:
        # Plain relative names, because spd_dump can't open every path on Windows.
        for number, (path, _address) in enumerate(self._fdl, start=1):
            shutil.copyfile(path, os.path.join(folder, f"fdl{number}.bin"))

    def backup(self, names: list[str], out_dir: str, on_line: Callable[[str], None],
               on_progress: Callable[[int], None],
               stopped: Callable[[], bool]) -> BackupResult:
        """Save ``names`` in a new folder under ``out_dir``; never raises."""
        saved: list[str] = []
        try:
            refused = [name for name in names if not readable_name(name)]
            problem = self.problem() or (
                f"unsafe partition name: {', '.join(refused)}" if refused else "")
            if problem:
                return BackupResult(False, saved, problem)
            with self._folder() as folder:
                return self._backup(names, out_dir, folder, saved, on_line, on_progress,
                                    stopped)
        except Exception as exc:
            return BackupResult(False, saved, str(exc) or type(exc).__name__)

    def _backup(self, names, out_dir, folder, saved, on_line, on_progress,
                stopped) -> BackupResult:
        self._copy_fdl(folder)
        os.mkdir(os.path.join(folder, "dump"))
        log, was_stopped = self._run(names, folder, on_line, on_progress, stopped,
                                     self._arguments(names))

        good, absent, bad = [], [], []
        for name in names:
            if _is_complete(name, os.path.join(folder, "dump", name), log):
                good.append(name)
            elif any(f"Start to read partition {real}," in log for real in _real_names(name)):
                bad.append(name)
            else:
                absent.append(name)
        if good:
            target = _new_folder(out_dir)
            for name in good:
                path = os.path.join(target, f"{name}.bin")
                shutil.move(os.path.join(folder, "dump", name), path)
                saved.append(path)
        if was_stopped:
            return BackupResult(False, saved, tr("status_stopped"))
        if any(text in log for text in _NO_PHONE):
            return BackupResult(False, saved, tr("status_no_spd"))
        if bad:
            return BackupResult(False, saved, f"{tr('spd_incomplete')}: {', '.join(bad)}")
        if "part not exist" not in log and absent:  # it did not get as far as asking
            return BackupResult(False, saved, _failure(log))
        if absent:
            on_line(f"{tr('wipe_skipped')}: {', '.join(absent)}")
        if not good:
            return BackupResult(False, saved, f"{tr('wipe_skipped')}: {', '.join(absent)}")
        on_progress(100)
        return BackupResult(True, saved)

    def _connection(self) -> list[str]:
        (_, address1), (_, address2) = self._fdl
        return ["--wait", str(WAIT), "fdl", "fdl1.bin", address1, "fdl", "fdl2.bin", address2,
                "exec"]

    def _arguments(self, names: list[str]) -> list[str]:
        return [*self._connection(), "path", "dump", *(part for name in names for part in ("r", name)),
                "reset"]

    def _run(self, names, folder, on_line, on_progress, stopped, arguments,
             until: str = "") -> tuple[str, bool]:
        """Run spd_dump to its end; return its output and whether it was stopped.

        It is also closed after a line with ``until``, and after a silence once ``names``
        are read or, without any, once the phone runs FDL2.
        """
        self._trace(f"$ spd_dump {' '.join(arguments)}")
        process = subprocess.Popen(
            [*(self._command or [os.path.abspath(self._tool)]), *arguments],
            cwd=folder, stdin=subprocess.DEVNULL,  # it must never sit at its prompt
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            encoding="utf-8", errors="replace",  # also makes its "\r" end a line
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        output: queue.Queue[str | None] = queue.Queue()

        def read() -> None:
            with contextlib.suppress(ValueError, OSError):  # closed under it
                for line in process.stdout:
                    output.put(line.rstrip())
            output.put(None)

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        lines: list[str] = []
        wanted = {name: _real_names(name) for name in names}
        done, was_stopped, last = 0, False, time.monotonic()
        ready, line = False, ""
        try:
            while True:
                if stopped():
                    was_stopped = True
                    break
                try:
                    line = output.get(timeout=0.2)
                except queue.Empty:
                    # With no input left it can wait for its prompt for ever.
                    settled = done >= len(names) if names else ready
                    limit = self.grace if settled else _SILENCE
                    if time.monotonic() - last > limit:
                        self._trace("(spd_dump went silent and was closed)")
                        break
                    continue
                if line is None:
                    break
                last = time.monotonic()
                percent = _PERCENT.match(line)
                if percent:
                    on_progress(min(99, (100 * done + int(percent.group(1))) // len(names)))
                    continue
                if not line:
                    continue
                lines.append(line)
                ready = ready or line.strip() == "EXEC FDL2"
                if until and until in line:
                    break
                finished = _DONE.search(line)
                step = {"EXEC FDL1": "spd_step_connect", "EXEC FDL2": "spd_step_ready"}.get(
                    line.strip())
                if step:  # the rest of its output is for the support report
                    on_line(tr(step))
                if line == "part not exist" or finished and any(
                        finished.group(1) in real for real in wanted.values()):
                    if finished:
                        on_line(f"{tr('spd_step_read')}: {finished.group(1)}")
                    done = min(done + 1, len(names))
                    on_progress(min(99, 100 * done // len(names)))
        finally:
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(5 if line is None else 0)  # its output ended: so will it
            process.kill()
            process.wait()
            reader.join(5)
            process.stdout.close()
        log = "\n".join(lines)
        self._exit_code = process.returncode
        self._trace(f"{log}\n(exit code {process.returncode})")
        return log, was_stopped


def _boot_rom(log: str) -> dict:
    """What the boot ROM says it is, from the first answer of the phone."""
    found = _VERSION.search(log)
    text = re.sub(r"\\(?:x[0-9a-f]{2}|.)", "", found.group(1)).strip() if found else ""
    return {"boot_rom": text} if text else {}


def _failure(log: str) -> str:
    return "spd_dump: " + "\n".join(log.strip().splitlines()[-5:])


def _raise_if_not_run(log: str, was_stopped: bool) -> None:
    if was_stopped:
        raise ReadCancelled("stopped")
    if any(text in log for text in _NO_PHONE):
        raise RuntimeError(tr("status_no_spd"))


def _real_names(name: str) -> tuple[str, ...]:
    """What spd_dump may call ``name``: with a slot, and the second copy of an NV."""
    names = [name, f"{name}_a", f"{name}_b"]
    if "nv1" in name:
        names += ["2".join(n.rsplit("1", 1)) for n in names]
    return tuple(names)


def _is_complete(name: str, path: str, log: str) -> bool:
    if not os.path.isfile(path):
        return False
    size = os.path.getsize(path)
    start = 512 if "nv1" in name else 0  # it leaves out the header of the NV copy
    return size > 0 and any(
        found[0] in _real_names(name) and int(found[1], 16) == start
        and int(found[2], 16) == int(found[3], 16) == size
        for found in _DONE.findall(log))


def _new_folder(out_dir: str) -> str:
    folder = os.path.join(out_dir, f"SPD_{datetime.now():%Y%m%d-%H%M%S-%f}")
    os.makedirs(folder)
    return folder
