"""Run a worker QObject on its own thread."""

from collections.abc import Callable
from types import SimpleNamespace

from PySide6.QtCore import QObject, QThread, Signal, Slot

from sryatool.core.drivers import DriverInstallResult, describe_install, install_all_drivers
from sryatool.core.maintenance_service import CancelToken
from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.engines.adb_engine import TaskResult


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


class DriverInstallWorker(QObject):
    """Install the drivers in a folder; the installers can take minutes."""

    report = Signal(str, str)  # text, console level
    finished = Signal(object)  # DriverInstallResult

    def __init__(self, drivers_dir: str):
        super().__init__()
        self._drivers_dir = drivers_dir

    @Slot()
    def run(self) -> None:
        try:
            result = install_all_drivers(self._drivers_dir)
        except Exception as exc:  # ``finished`` must always come, or the page stays locked
            result = DriverInstallResult(False, failed=[str(exc) or type(exc).__name__])
        for text, level in describe_install(result):
            self.report.emit(text, level)
        self.finished.emit(result)


class TaskWorker(QObject):
    """Run one adb task, reporting each step as it goes."""

    line = Signal(str)
    progress = Signal(int)
    finished = Signal(object)  # TaskResult

    def __init__(self, engine, task, value: str = ""):
        super().__init__()
        self._engine = engine
        self._task = task
        self._value = value

    @Slot()
    def run(self) -> None:
        try:
            args = (self._value,) if self._value else ()
            result = self._engine.run_task(
                self._task, self.line.emit, self.progress.emit, *args)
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


class AuthorizeWorker(QObject):
    """Request a per-operation license voucher off the UI thread.

    The authorize call is a blocking network round-trip; running it here keeps
    the window responsive. ``ok`` carries the token; ``failed`` carries the
    refusal reason so a paid operation stays blocked (fail-closed)."""

    ok = Signal(object)      # token/voucher
    failed = Signal(str)     # reason
    finished = Signal()      # ensures start_in_thread quits cleanly

    def __init__(self, client, op: str, device: str):
        super().__init__()
        self._client = client
        self._op = op
        self._device = device

    @Slot()
    def run(self) -> None:
        try:
            voucher = self._client.authorize(self._op, self._device)
            self.ok.emit(voucher)
        except Exception as exc:
            reason = getattr(exc, "reason", None) or (str(exc) or type(exc).__name__)
            self.failed.emit(str(reason))
        finally:
            self.finished.emit()


class QcomFlashWorker(QObject):
    """Run a guarded Qualcomm rawprogram flash off the UI thread.

    The flow re-checks every gate and the engine skips protected partitions and
    verifies each write by SHA-256 read-back, so this worker only moves the work
    off the UI thread and reports the result."""

    progress = Signal(int)
    finished = Signal(object)  # FlashResult, or a (ok, error) namespace on failure

    def __init__(self, flow):
        super().__init__()
        self._flow = flow

    @Slot()
    def run(self) -> None:
        try:
            result = self._flow.run(self.progress.emit)
        except Exception as exc:
            result = SimpleNamespace(ok=False, error=str(exc) or type(exc).__name__)
        self.finished.emit(result)


class SamsungFlashWorker(QObject):
    """Run a Samsung Odin -> Heimdall flash off the UI thread.

    Orchestrates read-only ``print-pit`` then the guarded write. The flow's
    build_run only emits raw images for writable partitions, so protected
    partitions never reach Heimdall. ``runner`` is injectable for testing."""

    line = Signal(str)
    finished = Signal(object)  # namespace(ok, error)

    def __init__(self, flow, archive_paths, work_dir, runner: Callable | None = None):
        super().__init__()
        self._flow = flow
        self._archives = list(archive_paths)
        self._work_dir = work_dir
        if runner is None:
            from sryatool.ui.samsung_flash_flow import run_heimdall
            runner = run_heimdall
        self._runner = runner

    @Slot()
    def run(self) -> None:
        try:
            pit, flash, warnings = self._flow.build_run(self._archives, self._work_dir)
            for warning in warnings:
                self.line.emit(warning)
            self.line.emit("قراءة جدول الأقسام (print-pit)…")
            self._runner(pit, self.line.emit)
            self.line.emit("بدء الكتابة عبر Heimdall…")
            code = self._runner(flash, self.line.emit)
            result = SimpleNamespace(
                ok=(code == 0), error="" if code == 0 else f"heimdall exit {code}")
        except Exception as exc:
            result = SimpleNamespace(ok=False, error=str(exc) or type(exc).__name__)
        self.finished.emit(result)


class RebootWorker(QObject):
    """``engine.reboot_normal``; mtk can wait minutes for the phone."""

    line = Signal(str)
    finished = Signal(object)  # an error text, or None

    def __init__(self, engine):
        super().__init__()
        self._engine = engine

    @Slot()
    def run(self) -> None:
        error = None
        try:
            self._engine.reboot_normal(self.line.emit)
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        self.finished.emit(error)


class InfoWorker(QObject):
    """Call ``engine.read_info()``; adb can take many seconds to answer."""

    finished = Signal(object)  # DeviceInfo

    def __init__(self, engine, mode: DeviceMode):
        super().__init__()
        self._engine = engine
        self._mode = mode

    @Slot()
    def run(self) -> None:
        try:
            info = self._engine.read_info()
        except Exception as exc:  # e.g. adb.exe is missing
            info = DeviceInfo(mode=self._mode, extra={
                "status": "error", "error": str(exc) or type(exc).__name__})
        self.finished.emit(info)


class AppUpdateWorker(QObject):
    """Check and download the latest Syriatool installer off the UI thread."""

    report = Signal(str, str)  # text, console level
    finished = Signal(object)  # AppUpdateResult

    def __init__(self, current_version: str, updates_dir: str,
                 api_url: str | None = None, connections: int = 8):
        super().__init__()
        import threading
        self._current_version = current_version
        self._updates_dir = updates_dir
        self._api_url = api_url
        self._connections = connections
        self._cancel_event = threading.Event()

    def cancel(self) -> bool:
        self._cancel_event.set()
        return True

    @Slot()
    def run(self) -> None:
        from sryatool.core.app_updater import AppUpdateResult, check_and_download_update
        try:
            result = check_and_download_update(
                self._current_version,
                self._updates_dir,
                api_url=self._api_url,
                connections=self._connections,
                cancel_event=self._cancel_event,
                on_line=self.report.emit,
            )
        except Exception as exc:
            msg = str(exc) or type(exc).__name__
            self.report.emit(f"تعذّر التحديث: {msg}", "WARN")
            result = AppUpdateResult("error", self._current_version, message=msg)
        self.finished.emit(result)


class SmartDriverWorker(QObject):
    """Download (when verified) and install ONLY the missing driver(s) for the connected phone."""

    report = Signal(str, str)  # text, console level
    progress = Signal(int)
    finished = Signal(object)  # list[SmartDriverResult]

    def __init__(self, spec_ids: list[str], drivers_dir: str):
        super().__init__()
        import threading
        self._spec_ids = list(spec_ids)
        self._drivers_dir = drivers_dir
        self._cancel_event = threading.Event()

    def cancel(self) -> bool:
        self._cancel_event.set()
        return True

    @Slot()
    def run(self) -> None:
        from sryatool.core.driver_matcher import SmartDriverResult, ensure_connected_drivers
        try:
            results = ensure_connected_drivers(
                self._spec_ids,
                self._drivers_dir,
                cancel_event=self._cancel_event,
                on_line=self.report.emit,
                on_progress=self.progress.emit,
            )
        except Exception as exc:
            msg = str(exc) or type(exc).__name__
            self.report.emit(f"تعذّر تثبيت التعريف المطلوب: {msg}", "WARN")
            results = [SmartDriverResult(spec_id="?", status="error", message=msg)]
        self.finished.emit(results)
