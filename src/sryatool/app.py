"""Entry point: build the real objects, show the window, poll for devices."""

import sys
from types import SimpleNamespace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

from sryatool.core.logbus import LogBus
from sryatool.detect.monitor import UsbMonitor
from sryatool.engines.adb_engine import AdbEngine
from sryatool.ui.main_window import MainWindow
from sryatool.ui.present import EventFilter, describe_event
from sryatool.ui.strings import tr

POLL_INTERVAL_MS = 1000


def _enumerate_usb() -> list[tuple]:
    # Imported here so that a missing pyusb or libusb is logged, not fatal.
    import usb.core

    devices = []
    for device in usb.core.find(find_all=True):
        try:
            interfaces = tuple(
                (i.bInterfaceClass, i.bInterfaceSubClass, i.bInterfaceProtocol)
                for configuration in device for i in configuration)
        except Exception:  # one unreadable device must not hide the others
            interfaces = ()
        devices.append(
            (device.idVendor, device.idProduct, device.bDeviceClass, interfaces))
    return devices


def main() -> int:
    app = QApplication(sys.argv)
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)  # dialogs included

    logbus = LogBus()
    # TODO(Task 8): use the bundled adb.exe path. mtk stays None, which disables
    # flashing, until a real MtkBackend exists (see engines/mtk_backend.py).
    engines = SimpleNamespace(adb=AdbEngine("adb"), mtk=None)
    monitor = UsbMonitor(_enumerate_usb)

    window = MainWindow(engines=engines, monitor=monitor, logbus=logbus)
    window.show()

    visible = EventFilter()
    last_error = None

    def poll() -> None:
        nonlocal last_error
        try:
            events = monitor.poll()
        except Exception as exc:
            error = f"{tr('usb_error')}: {str(exc) or type(exc).__name__}"
            if error != last_error:  # once, not every second
                logbus.log(error)
            last_error = error
            return
        last_error = None
        for event in visible(events):
            logbus.log(describe_event(event))
            window.handle_event(event)

    poll()
    timer = QTimer(window)
    timer.timeout.connect(poll)
    timer.start(POLL_INTERVAL_MS)

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
