"""Entry point: build the real objects, show the window, poll for devices."""

import os
import sys
from types import SimpleNamespace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

from sryatool.core.logbus import LogBus
from sryatool.detect.monitor import UsbMonitor
from sryatool.engines.adb_engine import AdbEngine
from sryatool.engines.mtk_backend import MtkBackend, default_command
from sryatool.engines.mtk_engine import MtkEngine
from sryatool.ui.main_window import MainWindow
from sryatool.ui.present import EventFilter, describe_event
from sryatool.ui.strings import tr

POLL_INTERVAL_MS = 1000
SESSION_DIR = os.path.join(os.path.expanduser("~"), "SryaTool", "session")
# PyInstaller unpacks data under _MEIPASS; from source it is the repository root.
BUNDLE_DIR = getattr(sys, "_MEIPASS", None) or os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _adb_path() -> str:
    bundled = os.path.join(BUNDLE_DIR, "vendor", "adb", "adb.exe")
    return bundled if os.path.isfile(bundled) else "adb"


def _mtk_engine() -> MtkEngine | None:
    """None (flashing disabled) if mtkclient is not installed or bundled."""
    command = default_command()
    if command is None:
        return None
    return MtkEngine(MtkBackend(
        command, SESSION_DIR,
        loader=os.environ.get("SRYATOOL_DA"),
        preloader=os.environ.get("SRYATOOL_PRELOADER"),
        allow_write=os.environ.get("SRYATOOL_ENABLE_WRITE") == "1"))


def _load_libusb(log):
    """pyusb backend from libusb-package, or None to leave pyusb to search."""
    try:
        import libusb_package

        # mtk runs as a child process and finds the DLL through the inherited PATH.
        library = libusb_package.get_library_path()
        if library is not None:
            os.environ["PATH"] = (
                os.path.dirname(library) + os.pathsep + os.environ.get("PATH", ""))
        backend = libusb_package.get_libusb1_backend()
        if backend is None:
            raise RuntimeError("no usable libusb-1.0 library")
        return backend
    except Exception as exc:  # the window must still open
        log(f"{tr('usb_error')}: libusb-package: {str(exc) or type(exc).__name__}")
        return None


def _enumerate_usb(backend=None) -> list[tuple]:
    # Imported here so that a missing pyusb or libusb is logged, not fatal.
    import usb.core

    devices = []
    for device in usb.core.find(find_all=True, backend=backend):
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
    engines = SimpleNamespace(adb=AdbEngine(_adb_path()), mtk=_mtk_engine())
    backend = None
    monitor = UsbMonitor(lambda: _enumerate_usb(backend))

    window = MainWindow(engines=engines, monitor=monitor, logbus=logbus)
    window.show()
    backend = _load_libusb(logbus.log)  # after the window, so a failure shows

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
