"""Run a worker QObject on its own thread."""

from collections.abc import Callable

from PySide6.QtCore import QObject, QThread, Signal, Slot

from sryatool.core.types import DeviceInfo, DeviceMode


def start_in_thread(worker: QObject, owner: QObject,
                    on_done: Callable[[], None]) -> QThread:
    """Start ``worker.run`` on a new thread that ends when the worker finishes.

    ``on_done`` runs once the thread has ended. The caller must connect to the
    worker's signals first, and keep a reference to both the worker and the
    returned thread until ``on_done``.
    """
    thread = QThread(owner)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.finished.connect(thread.quit)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)
    thread.finished.connect(on_done)
    thread.start()
    return thread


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
