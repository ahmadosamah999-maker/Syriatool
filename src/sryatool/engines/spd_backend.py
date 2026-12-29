"""Read-only backup of Unisoc (SPD) phones through the technician's own spd_dump.

!!! NEVER RUN AGAINST A PHONE. The command line and the messages it looks for were
!!! taken from the source of github.com/TomKing062/spreadtrum_flash.

Nothing of it is shipped: the technician picks spd_dump and the chip's official FDL1
and FDL2 in the settings. It only ever gets the commands in ``_arguments``. It must
never get an erase command: that version answers ``erase_part userdata`` by erasing
``persist``, which holds the account lock on these phones.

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

from sryatool.engines.mtk_engine import BackupResult
from sryatool.ui.strings import tr

WAIT = 180  # seconds that spd_dump waits for the phone
_SILENCE = 300  # a big partition can take minutes between two progress lines
_ADDRESS = re.compile(r"0[xX][0-9A-Fa-f]{1,8}")
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,35}")
_DONE = re.compile(
    r"Read Part Done: (\S+)\+0x([0-9a-f]+), target: 0x([0-9a-f]+), read: 0x([0-9a-f]+)")
_PERCENT = re.compile(r"^\[[= ]*\]\s*(\d+)\.\d+%")
_NO_PHONE = ("find port failed", "libusb_open_device failed")


def readable_name(name: str) -> bool:
    """False for what spd_dump would take for something else than one partition.

    It also asks a question before reading userdata, which nobody could answer.
    """
    return bool(_NAME.fullmatch(name)) and not name.startswith(
        ("preset_", "userdata")) and name not in ("all", "all_lite")


class SpdDumpBackend:
    writing_enabled = False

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

    def problem(self) -> str:
        """What still has to be set in the settings, or ""."""
        missing = [] if os.path.isfile(self._tool) else [tr("spd_dump_file")]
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
            os.makedirs(self._work_dir, exist_ok=True)
            folder = tempfile.mkdtemp(prefix="spd-", dir=self._work_dir)
            try:
                return self._backup(names, out_dir, folder, saved, on_line, on_progress,
                                    stopped)
            finally:
                shutil.rmtree(folder, ignore_errors=True)
        except Exception as exc:
            return BackupResult(False, saved, str(exc) or type(exc).__name__)

    def _backup(self, names, out_dir, folder, saved, on_line, on_progress,
                stopped) -> BackupResult:
        # Plain relative names, because spd_dump can't open every path on Windows.
        for number, (path, _address) in enumerate(self._fdl, start=1):
            shutil.copyfile(path, os.path.join(folder, f"fdl{number}.bin"))
        os.mkdir(os.path.join(folder, "dump"))
        log, was_stopped = self._run(names, folder, on_line, on_progress, stopped)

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
            tail = "\n".join(log.strip().splitlines()[-5:])
            return BackupResult(False, saved, f"spd_dump: {tail}")
        if absent:
            on_line(f"{tr('wipe_skipped')}: {', '.join(absent)}")
        if not good:
            return BackupResult(False, saved, f"{tr('wipe_skipped')}: {', '.join(absent)}")
        on_progress(100)
        return BackupResult(True, saved)

    def _arguments(self, names: list[str]) -> list[str]:
        (_, address1), (_, address2) = self._fdl
        return ["--wait", str(WAIT), "fdl", "fdl1.bin", address1, "fdl", "fdl2.bin", address2,
                "exec", "path", "dump", *(part for name in names for part in ("r", name)),
                "reset"]

    def _run(self, names, folder, on_line, on_progress, stopped) -> tuple[str, bool]:
        """Run spd_dump to its end; return its output and whether it was stopped."""
        arguments = self._arguments(names)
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
        try:
            while True:
                if stopped():
                    was_stopped = True
                    break
                try:
                    line = output.get(timeout=0.2)
                except queue.Empty:
                    # With no input left it can wait for its prompt for ever.
                    limit = self.grace if done >= len(names) else _SILENCE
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
            process.kill()
            process.wait()
            reader.join(5)
            process.stdout.close()
        log = "\n".join(lines)
        self._trace(f"{log}\n(exit code {process.returncode})")
        return log, was_stopped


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
