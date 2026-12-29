"""Entry point: build the real objects, show the window, poll for devices."""

import contextlib
import os
import sys
from types import SimpleNamespace

from PySide6.QtCore import QLockFile, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

import sryatool
from sryatool.core.loaders import INDEX_NAME, ensure_folder
from sryatool.core.logbus import LogBus
from sryatool.core.quick_tools import FILE_NAME, find_tools_file
from sryatool.core.settings import Settings, load_settings, save_settings
from sryatool.core.support import (
    SessionLog,
    install_crash_hooks,
    log_native_crashes,
    support_report,
    write_text,
)
from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.detect.monitor import Connected, UsbMonitor
from sryatool.detect.pnp import PnpDevices, UsbDevice
from sryatool.engines.adb_engine import AdbDevice, AdbEngine
from sryatool.engines.fastboot_engine import FastbootEngine
from sryatool.engines.mtk_backend import MtkBackend, default_command
from sryatool.engines.mtk_engine import MtkEngine
from sryatool.engines.mtp_engine import MtpEngine
from sryatool.engines.spd_backend import SpdDumpBackend
from sryatool.engines.spd_engine import SpdEngine
from sryatool.ui.main_window import MainWindow
from sryatool.ui.present import EventFilter, describe_event, info_lines
from sryatool.ui.problems import explain, note, set_trace
from sryatool.ui.strings import is_rtl, set_language, tr
from sryatool.ui.theme import RTL_EXTRA, STYLESHEET

POLL_INTERVAL_MS = 1000
# Faster than the USB poll: a MediaTek preloader COM port shows for a few seconds,
# so watch Device Manager often to catch and announce it, like the pro tools do.
PORT_POLL_INTERVAL_MS = 600
SETTINGS_PATH = os.path.join(os.path.expanduser("~"), "Syriatool", "settings.json")
ICON_PATH = os.path.join(os.path.dirname(os.path.abspath(sryatool.__file__)),
                         "assets", "icon.ico")
LOG_PATH = os.path.join(os.path.expanduser("~"), "Syriatool", "logs", "sryatool.log")
LOADERS_DIR = os.path.join(os.path.expanduser("~"), "Syriatool", "loaders")
SESSION_DIR = os.path.join(os.path.expanduser("~"), "Syriatool", "session")
LOCK_PATH = os.path.join(os.path.expanduser("~"), "Syriatool", "running.lock")
# PyInstaller unpacks data under _MEIPASS; from source it is the repository root.
BUNDLE_DIR = getattr(sys, "_MEIPASS", None) or os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))




QUICK_TOOLS_PATH = os.path.join(BUNDLE_DIR, "config", FILE_NAME)
# Where the technician edits the buttons; from source, that is the built-in file itself.
PROGRAM_DIR = (os.path.dirname(sys.executable) if getattr(sys, "frozen", False)
               else os.path.join(BUNDLE_DIR, "config"))


def _tool_path(name: str, picked: str = "") -> str:
    """adb or fastboot: the one picked in the settings, the bundled one, or on PATH."""
    if os.path.isfile(picked):
        return picked
    bundled = os.path.join(BUNDLE_DIR, "vendor", "adb", f"{name}.exe")
    return bundled if os.path.isfile(bundled) else name


def _mtk_files(settings: Settings) -> tuple[str, str]:
    """DA and preloader picked by hand: in the settings, else in the environment.

    Without a DA, mtk_runner chooses the files by the phone's chip.
    """
    return (settings.da_file or os.environ.get("SRYATOOL_DA", ""),
            settings.preloader_file or os.environ.get("SRYATOOL_PRELOADER", ""))


def _writing_enabled() -> bool:
    """Off until the hardware tests in packaging/README-drivers.md have passed."""
    return os.environ.get("SRYATOOL_ENABLE_WRITE") == "1"


def _spd_files(settings: Settings) -> tuple[str, ...]:
    return (settings.spd_dump_file, settings.fdl1_file, settings.fdl1_addr,
            settings.fdl2_file, settings.fdl2_addr)


def _mtk_backend(settings: Settings, trace) -> MtkBackend | None:
    """None (flashing disabled) if mtkclient is not installed or bundled."""
    command = default_command()
    if command is None:
        return None
    loader, preloader = _mtk_files(settings)
    return MtkBackend(
        command, SESSION_DIR, loader=loader, preloader=preloader,
        allow_write=_writing_enabled(),
        trace=trace, loaders=os.path.join(LOADERS_DIR, INDEX_NAME))


def _setup_facts(engines, settings: Settings) -> dict[str, str]:
    """What support asks first; file paths may name a customer, so only yes or no."""
    loader, preloader = _mtk_files(settings)
    checks = {
        "adb bundled": _tool_path("adb") != "adb",
        "fastboot bundled": _tool_path("fastboot") != "fastboot",
        "Flash engine": engines.mtk is not None,
        "DA file picked by hand": os.path.isfile(loader),
        "Preloader file picked by hand": os.path.isfile(preloader),
        "SPD backup files ready": engines.spd.backup_problem() == "",
        "Writing enabled": _writing_enabled(),
    }
    return {name: "yes" if value else "no" for name, value in checks.items()}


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
        note(f"libusb-package: {str(exc) or type(exc).__name__}")
        log(tr("usb_error"))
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


def _self_check(app, window, folder: str) -> int:
    """Picture every page, so a build can be checked where nobody can look at it."""
    os.makedirs(folder, exist_ok=True)
    saved = []
    for name in window.page_names():
        window.goto(name)
        app.processEvents()
        saved.append(window.grab().save(os.path.join(folder, f"{name}.png")))
    for section, branch in window.places():
        window.open_section(section, branch)
        app.processEvents()
        name = f"section_{section}_{branch}" if branch else f"section_{section}"
        saved.append(window.grab().save(os.path.join(folder, f"{name}.png")))
    window.goto("settings")
    bar = window.page("settings").scroll.verticalScrollBar()
    for part in (1, 2):
        bar.setValue(bar.maximum() * part // 2)
        app.processEvents()
        saved.append(window.grab().save(os.path.join(folder, f"settings_{part}.png")))
    # The look at work, with nothing connected: sample lines and an open question.
    window.open_section("samsung", "adb")
    window._phones = None  # it would start adb, which outlives this check
    window.handle_event(Connected(DeviceMode.ADB, 0x04E8, 0x6860))
    window.connection.show_phones(
        [AdbDevice("R58N00EXAMPLE", "device", "SM-A145F", "a14nnxx")])
    window.connection.show_ports([UsbDevice(
        "MediaTek USB Port (COM5)", "MediaTek", "Ports", "MediaTek", "3.0", True, "0E8D:2000")])
    window.connection.work.append("\n".join(info_lines(DeviceInfo(
        DeviceMode.ADB, brand="samsung", model="SM-A145F", android_version="14", battery=84,
        security_patch="2024-05-01", extra={"seconds": 2, "details": {
            "product": "a14", "hardware": "mt6769", "soc_model": "MT6769V/CB",
            "cpu": "arm64-v8a", "serial": "R58N00EXAMPLE", "sdk": "34",
            "firmware": "A145FXXU4BXE1", "uptime": "93720", "selinux": "Enforcing",
            "bootloader": "locked", "root": "no"}}))))
    window.connection.progress.setValue(100)
    window.logbus.log(tr("status_adb_off"))
    window.console.ask(tr("ask_reboot"), lambda: None)
    app.processEvents()
    saved.append(window.grab().save(os.path.join(folder, "sample.png")))
    write_text(os.path.join(folder, "support.txt"), window.page("logs").make_report())
    return 0 if all(saved) and not app.windowIcon().isNull() else 1


def main() -> int:
    settings = load_settings(SETTINGS_PATH)
    set_language(settings.language)
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(ICON_PATH))
    app.setStyleSheet(STYLESHEET + (RTL_EXTRA if is_rtl() else ""))
    app.setLayoutDirection(  # dialogs included
        Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight)

    with contextlib.suppress(OSError):  # without the folder there is just no lock
        os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    lock = QLockFile(LOCK_PATH)  # held until this function returns
    lock.setStaleLockTime(0)  # only a program that is gone makes it stale, not time
    if not lock.tryLock(100) and lock.error() == QLockFile.LockError.LockFailedError:
        QMessageBox.warning(None, "Syriatool", tr("already_running"))
        return 1

    logbus = LogBus()
    session_log = SessionLog(LOG_PATH)
    session_log.write(f"=== Syriatool {sryatool.__version__} started ===")
    logbus.message.connect(session_log.write)
    install_crash_hooks(
        session_log, lambda _error: logbus.log(tr("unexpected_error")))
    set_trace(session_log.write)
    log_native_crashes(session_log)
    try:
        ensure_folder(LOADERS_DIR, os.path.join(BUNDLE_DIR, "loaders"))
    except OSError as exc:
        logbus.log(f"{tr('loader_error')}: {explain(str(exc))}")
    mtk = _mtk_backend(settings, session_log.write)
    devices = PnpDevices() if sys.platform == "win32" else None
    spd = SpdDumpBackend(SESSION_DIR, session_log.write)
    spd.set_files(*_spd_files(settings))
    spd.allow_recovery = _writing_enabled()  # it writes the start-up message in misc
    engines = SimpleNamespace(
        adb=AdbEngine(_tool_path("adb", settings.adb_file)), mtk=None if mtk is None else MtkEngine(mtk),
        fastboot=FastbootEngine(_tool_path("fastboot", settings.fastboot_file),
                                allow_write=_writing_enabled()),
        mtp=None if devices is None else MtpEngine(devices),
        spd=SpdEngine(spd))  # never erases; see spd_backend

    def apply_settings(changed: Settings) -> None:
        nonlocal settings
        settings = changed
        if mtk is not None:
            mtk.set_files(*_mtk_files(settings))
        spd.set_files(*_spd_files(settings))
        engines.adb.set_path(_tool_path("adb", settings.adb_file))
        engines.fastboot.set_path(_tool_path("fastboot", settings.fastboot_file))
        try:
            save_settings(SETTINGS_PATH, settings)
        except OSError as exc:
            logbus.log(f"{tr('save_failed')}: {explain(str(exc))}")

    backend = None
    monitor = UsbMonitor(lambda: _enumerate_usb(backend))

    window = MainWindow(
        engines=engines, monitor=monitor, logbus=logbus,
        make_report=lambda: support_report(session_log.tail(), _setup_facts(engines, settings)),
        settings=settings, on_settings=apply_settings, devices=devices)
    window.page("quick_service").load(find_tools_file(PROGRAM_DIR, QUICK_TOOLS_PATH))
    window.page("settings").loaders_dir = LOADERS_DIR
    window.page("services").loaders_dir = LOADERS_DIR
    window.page("services").refresh()
    window.show()
    backend = _load_libusb(logbus.log)  # after the window, so a failure shows

    visible = EventFilter()
    last_error = None

    def poll() -> None:
        nonlocal last_error
        try:
            events = monitor.poll()
        except Exception as exc:
            error = str(exc) or type(exc).__name__
            if error != last_error:  # once, not every second
                note(error)
                logbus.log(tr("usb_error"))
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

    # Live COM-port auto-detection (Windows only; a no-op without PnP).
    port_timer = QTimer(window)
    port_timer.timeout.connect(window.watch_com_ports)
    port_timer.start(PORT_POLL_INTERVAL_MS)

    if "--self-check" in sys.argv:
        return _self_check(app, window, sys.argv[-1])
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
