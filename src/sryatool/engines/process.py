"""subprocess.run for adb and fastboot, except that the technician can stop it."""

import contextlib
import subprocess
import threading

from sryatool.engines.mtk_engine import ReadCancelled


class StoppableRun:
    """Call it like ``subprocess.run``; ``stop`` ends the command that is running.

    ``stop`` only acts inside ``with run.task():`` and lasts until that block ends, so
    it also prevents the task's next command, but never one of another task.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._active = False
        self._stopped = False
        self._process = None

    @contextlib.contextmanager
    def task(self):
        with self._lock:
            self._active, self._stopped = True, False
        try:
            yield
        finally:
            with self._lock:
                self._active = self._stopped = False

    def stop(self) -> None:
        with self._lock:
            if self._active:
                self._stopped = True
                if self._process is not None:
                    self._process.kill()

    def __call__(self, argv, capture_output=False, timeout=None, **kwargs):
        if capture_output:
            kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        with self._lock:
            if self._stopped:
                raise ReadCancelled("stopped")
        with subprocess.Popen(argv, **kwargs) as process:
            with self._lock:
                self._process = process
                if self._stopped:
                    process.kill()
            try:
                output, errors = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                process.kill()
                exc.output, exc.stderr = process.communicate()
                raise
            except BaseException:
                process.kill()
                raise
            finally:
                with self._lock:
                    self._process = None
                    stopped = self._stopped
        if stopped:
            raise ReadCancelled("stopped")
        return subprocess.CompletedProcess(argv, process.returncode, output, errors)


def task_of(run):
    """The ``task`` block of ``run``, or an empty one for a plain function."""
    return run.task() if hasattr(run, "task") else contextlib.nullcontext()


def stop(run) -> None:
    if hasattr(run, "stop"):
        run.stop()
