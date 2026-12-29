"""Run a worker QObject on its own thread."""

import time
from collections.abc import Callable

from PySide6.QtCore import QObject, QThread, Signal, Slot

from sryatool.core.loaders import LoaderError, import_da_folder
from sryatool.core.maintenance_service import CancelToken
from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.engines.adb_engine import TaskResult
from sryatool.engines.mtk_engine import ReadCancelled
from sryatool.ui.problems import note
from sryatool.ui.strings import tr


class _Ending(QObject):
    """Tidies up after a worker's thread, on the thread of the page that owns it."""

    def __init__(self, owner: QObject, thread: QThread, on_done: Callable[[], None]):
        super().__init__(owner)
        self._thread = thread
        self._on_done = on_done

    @Slot()
    def run(self) -> None:
        # ``finished`` is emitted by a thread that is still shutting down; freeing
        # it or its worker now would abort the whole program.
        self._thread.wait()
        try:
            self._on_done()
        finally:
            self._thread.deleteLater()
            self.deleteLater()


def start_in_thread(worker: QObject, owner: QObject,
                    on_done: Callable[[], None]) -> QThread:
    """Start ``worker.run`` on a new thread that ends when the worker finishes.

    ``on_done`` runs on the owner's thread once the new thread has ended. The
    caller must connect to the worker's signals first, and keep a reference to the
    worker until ``on_done``: dropping that reference is what deletes the worker.
    """
    thread = QThread(owner)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.finished.connect(thread.quit)
    thread.finished.connect(_Ending(owner, thread, on_done).run)
    thread.start()
    return thread


class TaskWorker(QObject):
    """Run one adb task, reporting each step as it goes.

    ``allow`` is passed to ``run_task`` only when given, so an engine whose
    ``run_task`` does not take it (the fakes in tests) still works. It names the
    list of commands the task may run, e.g. ``whatsapp.is_allowed`` for the
    WhatsApp page; left out, the engine's own read-only list applies.
    """

    line = Signal(str)
    progress = Signal(int)
    finished = Signal(object)  # TaskResult

    def __init__(self, engine, task, allow=None):
        super().__init__()
        self._engine = engine
        self._task = task
        self._allow = allow

    @Slot()
    def run(self) -> None:
        extra = {} if self._allow is None else {"allow": self._allow}
        try:
            result = self._engine.run_task(
                self._task, self.line.emit, self.progress.emit, **extra)
        except Exception as exc:  # the page stays locked unless this finishes
            result = TaskResult(False, 0, str(exc) or type(exc).__name__)
        self.finished.emit(result)


class UpdateWorker(QObject):
    """Ask ``check(current)`` on its own thread whether a newer release exists."""

    finished = Signal(object)  # UpdateInfo

    def __init__(self, current: str, check: Callable):
        super().__init__()
        self._current = current
        self._check = check

    @Slot()
    def run(self) -> None:
        try:
            result = self._check(self._current)
        except Exception:  # check_latest shouldn't raise, but the page must unlock
            from sryatool.core.updates import UpdateInfo
            result = UpdateInfo("error", self._current)
        self.finished.emit(result)


class JobWorker(QObject):
    """Call ``job(on_line)``, which returns a TaskResult, or None if it just worked."""

    line = Signal(str)
    finished = Signal(object)  # TaskResult

    def __init__(self, job: Callable):
        super().__init__()
        self._job = job

    @Slot()
    def run(self) -> None:
        try:
            result = self._job(self.line.emit) or TaskResult(True, 1)
        except ReadCancelled:
            result = TaskResult(False, 0, status="cancelled")
        except Exception as exc:  # the page stays locked unless this finishes
            result = TaskResult(False, 0, str(exc) or type(exc).__name__)
        self.finished.emit(result)


class MaintenanceWorker(QObject):
    """Run one maintenance task; the service itself never raises."""

    line = Signal(str)
    progress = Signal(int)
    phase = Signal(str)
    finished = Signal(object)  # MaintenanceResult

    def __init__(self, service, profile, value: str):
        super().__init__()
        self._service = service
        self._profile = profile
        self._value = value
        self._token = CancelToken()

    def cancel(self) -> bool:
        """Called from the UI thread, while ``run`` blocks its own."""
        return self._service.cancel(self._profile.platform, self._token)

    @Slot()
    def run(self) -> None:
        self.finished.emit(self._service.run(
            self._profile, self._value, self._token,
            self.line.emit, self.progress.emit, self.phase.emit))


class ImportWorker(QObject):
    """Copy DA files into the loaders folder; the source may be a whole drive."""

    finished = Signal(object)  # ImportResult, or the error's text

    def __init__(self, source: str, loaders_dir: str):
        super().__init__()
        self._folders = source, loaders_dir

    @Slot()
    def run(self) -> None:
        try:
            result = import_da_folder(*self._folders)
        except LoaderError as exc:
            note(str(exc))
            result = tr(f"loader_{exc.code}")
        except OSError as exc:
            result = str(exc)
        except Exception as exc:  # the button stays locked unless this finishes
            result = f"{type(exc).__name__}: {exc}"
        self.finished.emit(result)


class InfoWorker(QObject):
    """Call ``engine.read_info()``; adb can take many seconds to answer."""

    finished = Signal(object)  # DeviceInfo

    def __init__(self, engine, mode: DeviceMode):
        super().__init__()
        self._engine = engine
        self._mode = mode

    @Slot()
    def run(self) -> None:
        started = time.monotonic()
        try:
            info = self._engine.read_info()
        except Exception as exc:  # e.g. adb.exe is missing
            info = DeviceInfo(mode=self._mode, extra={
                "status": "error", "error": str(exc) or type(exc).__name__})
        info.extra["seconds"] = time.monotonic() - started
        self.finished.emit(info)
