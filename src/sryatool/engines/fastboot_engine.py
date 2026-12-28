"""Diagnostics and restarts over the fastboot CLI.

Like adb_engine, only commands matching ``_ALLOWED`` run: the tasks come from a file.
It must not grow anything that writes or erases a partition, unlocks the boot loader,
or touches identity data or an account lock.
"""

import re
import subprocess
from collections.abc import Callable

from sryatool.engines.adb_engine import INPUT, AdbTask, TaskResult
from sryatool.engines.mtk_engine import ReadCancelled
from sryatool.engines.process import StoppableRun, stop, task_of

_ALLOWED = tuple(re.compile(pattern) for pattern in (
    r"getvar [A-Za-z0-9_.:-]+",
    r"reboot( bootloader| recovery| fastboot)?",
    r"flashing get_unlock_ability",  # reads one flag
    r"oem (device-info|get-bootinfo)( \{input\})?",
))
_VALUE = re.compile(r"[A-Za-z0-9+/=_.:][A-Za-z0-9+/=_.:-]{0,511}")  # never an option


def is_allowed(command: tuple[str, ...]) -> bool:
    """``command`` still has INPUT in it, so a key can't turn it into another one."""
    text = " ".join(command)
    return any(pattern.fullmatch(text) for pattern in _ALLOWED)


def is_valid_input(value: str) -> bool:
    return bool(_VALUE.fullmatch(value))


class FastbootEngine:
    """Thin wrapper over the fastboot executable; ``run`` is injectable for tests."""

    def __init__(self, fastboot_path: str, run=None, timeout: float = 15):
        self._path = fastboot_path
        self._run = run or StoppableRun()
        self._timeout = timeout

    def set_path(self, path: str) -> None:
        """Use this fastboot from the next command on."""
        self._path = path

    def cancel_read(self) -> None:
        """Stop the task that is running; its other steps are skipped."""
        stop(self._run)

    def status(self) -> str:
        """Return "device" if exactly one phone is ready, else "none" or "several"."""
        try:
            return self._only_device()[1]
        except subprocess.TimeoutExpired:
            return "none"

    def _only_device(self) -> tuple[str | None, str]:
        result = self._fastboot("devices")
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "fastboot devices failed")
        serials = [line.split("\t")[0] for line in result.stdout.splitlines()
                   if "\t" in line and line.split("\t")[1].strip().startswith("fastboot")]
        if len(serials) == 1:
            return serials[0], "device"
        return None, "several" if serials else "none"

    def run_task(self, task: AdbTask, on_line: Callable[[str], None],
                 on_progress: Callable[[int], None] = lambda pct: None,
                 value: str = "") -> TaskResult:
        """Run the steps in order, stopping at the first failure; never raises.

        ``value`` replaces INPUT and is hidden in everything that is reported.
        ``cancel_read`` ends it with status "stopped".
        """
        with task_of(self._run):
            return self._run_task(task, on_line, on_progress, value)

    def _run_task(self, task: AdbTask, on_line, on_progress, value: str) -> TaskResult:
        refused = [" ".join(c) for c in task.commands if not is_allowed(c)]
        if refused:
            return TaskResult(False, 0, f"command not allowed: {'; '.join(refused)}")
        needs_input = any(INPUT in command for command in task.commands)
        if needs_input and not is_valid_input(value):
            return TaskResult(False, 0, "the key is missing or has unsupported characters")

        def hide(text: str) -> str:
            return text.replace(value, "***") if needs_input else text

        def show(text: str) -> None:
            for line in hide(text).splitlines():
                if line.strip():
                    on_line(line.rstrip())

        done = 0
        try:
            serial, status = self._only_device()
            if serial is None:
                return TaskResult(False, 0, status=f"fastboot_{status}")
            total = len(task.commands)
            on_progress(0)
            for number, command in enumerate(task.commands, start=1):
                shown = " ".join(command).replace(INPUT, "***")
                on_line(f"[{number}/{total}] fastboot {shown}")
                result = self._fastboot(
                    "-s", serial, *(value if word == INPUT else word for word in command),
                    timeout=task.timeout)
                show(result.stdout)
                show(result.stderr)  # where fastboot prints nearly everything
                if result.returncode != 0:
                    detail = hide(result.stderr.strip()) or f"exit code {result.returncode}"
                    return TaskResult(False, done, f"fastboot {shown}: {detail}")
                done = number
                on_progress(100 * done // total)
        except subprocess.TimeoutExpired as exc:
            for output in (exc.output, exc.stderr):
                if isinstance(output, bytes):  # even in text mode
                    output = output.decode("utf-8", errors="replace")
                show(output or "")
            return TaskResult(False, done, f"no answer within {exc.timeout} s")
        except ReadCancelled:
            return TaskResult(False, done, status="stopped")
        except Exception as exc:  # e.g. fastboot.exe is missing
            return TaskResult(False, done, hide(str(exc)) or type(exc).__name__)
        return TaskResult(True, done)

    def _fastboot(self, *args: str, timeout: float | None = None):
        return self._run(
            [self._path, *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=self._timeout if timeout is None else timeout,
            # The program has no console, so Windows would open one per command.
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
