"""Entry point: build the real objects, show the window, poll for devices."""

import sys
from types import SimpleNamespace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

from sryatool.core.logbus import LogBus
from sryatool.detect.monitor import UsbMonitor
from sryatool.engines.adb_engine import AdbEngine
from sryatool.ui.main_window import MainWindow
from sryatool.ui.strings import tr

POLL_INTERVAL_MS = 1000


def _enumerate_usb() -> list[tuple[int, int, int | None]]:
    # TODO(Task 7): enumerate with pyusb/libusb. Until then nothing is detected.
    return []


def main() -> int:
    app = QApplication(sys.argv)
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)  # dialogs included

    logbus = LogBus()
    # TODO(Task 7): use the bundled adb.exe path, and set mtk once a real
    # MtkBackend exists (see engines/mtk_backend.py).
    engines = SimpleNamespace(adb=AdbEngine("adb"), mtk=None)
    monitor = UsbMonitor(_enumerate_usb)

    window = MainWindow(engines=engines, monitor=monitor, logbus=logbus)
    window.show()
    logbus.log(tr("not_wired"))

    def poll() -> None:
        for event in monitor.poll():
            logbus.log(repr(event))

    timer = QTimer(window)
    timer.timeout.connect(poll)
    timer.start(POLL_INTERVAL_MS)

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
