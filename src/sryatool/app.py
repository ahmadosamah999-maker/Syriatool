"""Entry point: build the real objects, show the window, poll for devices."""

import os
import sys
import time
from types import SimpleNamespace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

import sryatool
from sryatool.core.brand_loaders import ensure_brand_loader_dirs
from sryatool.core.job_manager import DeviceLockManager, VerificationReportStore
from sryatool.core.loaders import INDEX_NAME, ensure_folder
from sryatool.core.ota_updater import resolve_models_db_path
from sryatool.core.logbus import LogBus
from sryatool.core.support import (
    SessionLog,
    install_crash_hooks,
    log_native_crashes,
    support_report,
    write_text,
)
from sryatool.core.settings import Settings, load_settings, save_settings
from sryatool.detect.monitor import Connected, UsbMonitor
from sryatool.detect.pnp import PnpDevices
from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.engines.adb_engine import AdbEngine
from sryatool.engines.fastboot_engine import FastbootEngine
from sryatool.engines.mtk_backend import MtkBackend, default_command
from sryatool.engines.mtk_engine import MtkEngine
from sryatool.engines.mtp_engine import MtpEngine
from sryatool.engines.qcom_backend import QcomBackend, default_qcom_command
from sryatool.engines.qcom_engine import QcomEngine
from sryatool.engines.samsung_engine import SamsungDownloadBackend, SamsungEngine, default_heimdall_command
from sryatool.engines.spd_backend import SpdBackend, default_spd_command
from sryatool.engines.spd_engine import SpdEngine
from sryatool.ui.main_window import MainWindow
from sryatool.ui.present import EventFilter, describe_event, reader_for
from sryatool.ui.strings import is_rtl, set_english_commands, set_language, tr
from sryatool.ui.theme import RTL_EXTRA, stylesheet

POLL_INTERVAL_MS = 500
SETTINGS_PATH = os.path.join(os.path.expanduser("~"), "Syriatool", "settings.json")
ICON_PATH = os.path.join(os.path.dirname(os.path.abspath(sryatool.__file__)),
                         "assets", "icon.ico")
LOG_PATH = os.path.join(os.path.expanduser("~"), "Syriatool", "logs", "sryatool.log")
REPORTS_PATH = os.path.join(os.path.expanduser("~"), "Syriatool", "reports", "operations.jsonl")
USER_CONFIG_DIR = os.path.join(os.path.expanduser("~"), "Syriatool", "config")
LOADERS_DIR = os.path.join(os.path.expanduser("~"), "Syriatool", "loaders")
DRIVERS_DIR = os.path.join(os.path.expanduser("~"), "Syriatool", "drivers")
SESSION_DIR = os.path.join(os.path.expanduser("~"), "Syriatool", "session")
UPDATES_DIR = os.path.join(os.path.expanduser("~"), "Syriatool", "updates")
# PyInstaller unpacks data under _MEIPASS; from source it is the repository root.
BUNDLE_DIR = getattr(sys, "_MEIPASS", None) or os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


PROFILES_PATH = os.path.join(BUNDLE_DIR, "config", "maintenance_profiles.json")
MODELS_DB_PATH = os.path.join(BUNDLE_DIR, "config", "models_db.json")


def _tool_path(name: str) -> str:
    """Google's adb or fastboot: the bundled one, else whatever is on PATH."""
    bundled = os.path.join(BUNDLE_DIR, "vendor", "adb", f"{name}.exe")
    return bundled if os.path.isfile(bundled) else name


def _mtk_files(settings: Settings) -> tuple[str, str]:
    """DA and preloader picked by hand: in the settings, else in the environment.

    Without a DA, mtk_runner chooses the files by the phone's chip.
    """
    return (settings.da_file or os.environ.get("SRYATOOL_DA", ""),
            settings.preloader_file or os.environ.get("SRYATOOL_PRELOADER", ""))


def _write_enabled(settings: Settings) -> bool:
    """Env var SRYATOOL_ENABLE_WRITE overrides Settings if set; otherwise Settings wins."""
    env = os.environ.get("SRYATOOL_ENABLE_WRITE")
    if env is not None:
        return env == "1"
    return settings.enable_write


def _spd_files(settings: Settings) -> tuple[str, str, str, str]:
    return (
        settings.spd_fdl1_file or os.environ.get("SRYATOOL_SPD_FDL1", ""),
        settings.spd_fdl1_addr or os.environ.get("SRYATOOL_SPD_FDL1_ADDR", "0x5000"),
        settings.spd_fdl2_file or os.environ.get("SRYATOOL_SPD_FDL2", ""),
        settings.spd_fdl2_addr or os.environ.get("SRYATOOL_SPD_FDL2_ADDR", "0x9efffe00"),
    )


def _mtk_backend(settings: Settings, trace) -> MtkBackend | None:
    """None (flashing disabled) if mtkclient is not installed or bundled."""
    command = default_command()
    if command is None:
        return None
    loader, preloader = _mtk_files(settings)
    return MtkBackend(
        command, SESSION_DIR, loader=loader, preloader=preloader,
        allow_write=_write_enabled(settings),
        trace=trace, loaders=os.path.join(LOADERS_DIR, INDEX_NAME),
        transport=settings.mtk_transport)


def _qcom_backend(settings: Settings, trace) -> QcomBackend | None:
    """None if Qualcomm edl tool is neither bundled nor installed."""
    command = default_qcom_command(BUNDLE_DIR)
    if command is None:
        return None
    loader = settings.qcom_firehose_file or os.environ.get("SRYATOOL_QCOM_LOADER", "")
    return QcomBackend(
        command, os.path.join(SESSION_DIR, "qcom"),
        loader=loader, loaders_dir=LOADERS_DIR, memory=settings.qcom_memory,
        allow_write=_write_enabled(settings), trace=trace)


def _spd_backend(settings: Settings, trace) -> SpdBackend | None:
    """None if spd_dump is neither bundled nor on PATH."""
    command = default_spd_command(BUNDLE_DIR)
    if command is None:
        return None
    fdl1, addr1, fdl2, addr2 = _spd_files(settings)
    return SpdBackend(
        command, os.path.join(SESSION_DIR, "spd"),
        fdl1=fdl1, fdl1_addr=addr1, fdl2=fdl2, fdl2_addr=addr2,
        allow_write=_write_enabled(settings), trace=trace)


def _setup_facts(engines, settings: Settings) -> dict[str, str]:
    """What support asks first; file paths may name a customer, so only yes or no."""
    loader, preloader = _mtk_files(settings)
    fdl1, _a1, fdl2, _a2 = _spd_files(settings)
    checks = {
        "adb bundled": _tool_path("adb") != "adb",
        "fastboot bundled": _tool_path("fastboot") != "fastboot",
        "Flash engine": engines.mtk is not None,
        "SPD engine": getattr(engines, "spd", None) is not None,
        "Qualcomm EDL engine": getattr(engines, "qcom", None) is not None,
        "DA file picked by hand": os.path.isfile(loader),
        "Preloader file picked by hand": os.path.isfile(preloader),
        "SPD FDL files set": os.path.isfile(fdl1) and os.path.isfile(fdl2),
        "Writing enabled": _write_enabled(settings),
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
        log(f"{tr('usb_error')}: libusb-package: {str(exc) or type(exc).__name__}")
        return None


def _enumerate_usb(backend=None, devices=None) -> list[tuple]:
    # Imported here so that a missing pyusb or libusb is logged, not fatal.
    import usb.core
    from sryatool.detect.usb_merge import merge_usb_sources

    libusb_found: list[tuple] = []
    try:
        for device in usb.core.find(find_all=True, backend=backend):
            try:
                interfaces = tuple(
                    (i.bInterfaceClass, i.bInterfaceSubClass, i.bInterfaceProtocol)
                    for configuration in device for i in configuration)
            except Exception:  # one unreadable device must not hide the others
                interfaces = ()
            libusb_found.append(
                (device.idVendor, device.idProduct, device.bDeviceClass, interfaces))
    except usb.core.NoBackendError:
        libusb_found = []

    try:
        port_found = _enumerate_ports()
    except Exception:
        port_found = []

    wpd_found = []
    if devices is not None and getattr(devices, "_use_native", False):
        try:
            wpd_found = devices.portable()
        except Exception:
            wpd_found = []

    return merge_usb_sources(libusb_found, port_found, wpd_found)


def _enumerate_ports() -> list[tuple]:
    from serial.tools import list_ports

    return [(port.vid, port.pid, None, ()) for port in list_ports.comports()
            if port.vid is not None and port.pid is not None]


def _self_check(app, window, folder: str, workspace=None) -> int:
    """Picture every page, so a build can be checked where nobody can look at it."""
    os.makedirs(folder, exist_ok=True)
    saved = []
    for name in window.page_names():
        window.goto(name)
        app.processEvents()
        saved.append(window.grab().save(os.path.join(folder, f"{name}.png")))
    # The look at work, with nothing connected: sample lines and an open question.
    window.goto("device_info")
    window.handle_event(Connected(DeviceMode.ADB, 0x04E8, 0x6860))
    window.connection.work.append("Read Info (ADB)\nBrand: samsung\nModel: SM-A145F\n"
                                  "Android version: 14\nBattery: 84%")
    window.connection.progress.setValue(100)
    window.console.ask(tr("ask_reboot"), lambda: None)
    app.processEvents()
    saved.append(window.grab().save(os.path.join(folder, "sample.png")))
    if workspace is not None:
        workspace._auto.enabled = False
        app.processEvents()
        saved.append(workspace.grab().save(os.path.join(folder, "ws_connect.png")))
        # The whole path of a read, with the real adb: button, thread, answer, console.
        workspace._adb_button.click()
        deadline = time.monotonic() + 60
        while workspace.operation_busy() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.02)
        saved.append(not workspace.operation_busy()
                     and workspace.grab().save(os.path.join(folder, "ws_adb_scan.png")))
        workspace.handle_event(Connected(DeviceMode.ADB, 0x04E8, 0x6860))
        workspace.set_device_info(DeviceInfo(
            mode=DeviceMode.ADB, brand="samsung", model="SM-A145F", android_version="14",
            battery=84, extra={"soc_platform": "mt6769", "bootloader_state": "locked"}))
        app.processEvents()
        saved.append(workspace.grab().save(os.path.join(folder, "ws_phone.png")))
        workspace._show_connect()
        workspace.set_device_info(DeviceInfo(
            mode=DeviceMode.MTP, brand="TECNO", model="TECNO KL4",
            extra={"usb": "0E8D:201D"}))
        app.processEvents()
        saved.append(workspace.grab().save(os.path.join(folder, "ws_mtp.png")))
        # Settings opens as its own window; the old tabbed MainWindow never shows.
        workspace.settings_requested.emit()
        app.processEvents()
        settings_page = window.page("settings")
        saved.append(settings_page.isVisible()
                     and settings_page.grab().save(os.path.join(folder, "ws_settings.png")))
        saved.append(not window.isVisible())  # the classic interface is gone for good
    write_text(os.path.join(folder, "support.txt"), window.page("logs").make_report())
    return 0 if all(saved) and not app.windowIcon().isNull() else 1


def main() -> int:
    settings = load_settings(SETTINGS_PATH)
    set_language(settings.language)
    set_english_commands(settings.english_commands)
    app = QApplication(sys.argv)
    app.setFont(QFont("Segoe UI", 10))
    app.setWindowIcon(QIcon(ICON_PATH))
    app.setStyleSheet(stylesheet(settings.theme) + (RTL_EXTRA if is_rtl() else ""))
    app.setLayoutDirection(  # dialogs included
        Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight)

    logbus = LogBus()
    session_log = SessionLog(LOG_PATH)
    session_log.write(f"=== Syriatool {sryatool.__version__} started ===")
    logbus.message.connect(session_log.write)
    install_crash_hooks(
        session_log, lambda error: logbus.log(f"{tr('unexpected_error')}: {error}"))
    log_native_crashes(session_log)
    try:
        ensure_folder(LOADERS_DIR, os.path.join(BUNDLE_DIR, "loaders"))
        ensure_brand_loader_dirs(LOADERS_DIR)
        ensure_folder(DRIVERS_DIR, os.path.join(BUNDLE_DIR, "drivers"))
    except OSError as exc:
        logbus.log(tr("loader_error") + f": {exc}")
    mtk = _mtk_backend(settings, session_log.write)
    spd = _spd_backend(settings, session_log.write)
    qcom = _qcom_backend(settings, session_log.write)
    devices = PnpDevices() if sys.platform == "win32" else None
    engines = SimpleNamespace(
        adb=AdbEngine(_tool_path("adb")), mtk=None if mtk is None else MtkEngine(mtk),
        fastboot=FastbootEngine(_tool_path("fastboot")),
        mtp=None if devices is None else MtpEngine(devices),
        spd=None if spd is None else SpdEngine(spd),
        qcom=None if qcom is None else QcomEngine(qcom),
        samsung=SamsungEngine(SamsungDownloadBackend(heimdall_cmd=default_heimdall_command(BUNDLE_DIR))),
        locks=DeviceLockManager(),
        report_store=VerificationReportStore(REPORTS_PATH))

    def apply_settings(changed: Settings) -> None:
        nonlocal settings
        settings = changed
        if mtk is not None:
            mtk.set_files(*_mtk_files(settings))
            mtk.set_writing_enabled(_write_enabled(settings))
            mtk.set_transport(settings.mtk_transport)
        if spd is not None:
            spd.set_files(*_spd_files(settings))
            spd.set_writing_enabled(_write_enabled(settings))
        if qcom is not None:
            loader = settings.qcom_firehose_file or os.environ.get("SRYATOOL_QCOM_LOADER", "")
            qcom.set_loader(loader, settings.qcom_memory)
            qcom.set_writing_enabled(_write_enabled(settings))
        engines.samsung.set_writing_enabled(_write_enabled(settings))
        window.page("readiness")._settings = settings
        window.refresh_write_state()
        try:
            save_settings(SETTINGS_PATH, settings)
        except OSError as exc:
            logbus.log(tr("save_failed") + f": {exc}")

    backend = None
    monitor = UsbMonitor(lambda: _enumerate_usb(backend, devices))

    window = MainWindow(
        engines=engines, monitor=monitor, logbus=logbus,
        make_report=lambda: support_report(session_log.tail(), _setup_facts(engines, settings)),
        settings=settings, on_settings=apply_settings, devices=devices)
    window.page("system_maintenance").load(PROFILES_PATH)
    window.page("models").load(
        resolve_models_db_path(USER_CONFIG_DIR, BUNDLE_DIR), BUNDLE_DIR
    )
    window.page("settings").user_config_dir = USER_CONFIG_DIR
    window.page("settings").bundle_dir = BUNDLE_DIR
    window.page("settings").loaders_dir = LOADERS_DIR
    window.page("settings").drivers_dir = DRIVERS_DIR
    window.page("settings").load_spd_presets(LOADERS_DIR, BUNDLE_DIR)
    window.page("device_info").set_loaders_dir(LOADERS_DIR)
    window.page("readiness").configure(LOADERS_DIR, DRIVERS_DIR, BUNDLE_DIR, settings)
    window.page("spd_hub").load_presets(LOADERS_DIR, BUNDLE_DIR)
    # The Workspace is the only interface. MainWindow is still built above as the
    # pages + USB/event + busy-state backbone the Workspace and poll loop reuse,
    # but it is never shown; Settings opens its settings page as its own window.
    workspace = None
    if True:
        from sryatool.ui.workspace import WorkspaceWindow
        from sryatool.ui.workspace_runner import WorkspaceRunner
        from sryatool.ui.workers import (
            DriverInstallWorker,
            InfoWorker,
            MaintenanceWorker,
            start_in_thread,
        )
        from sryatool.core.maintenance_service import MaintenanceService
        from sryatool.core.maintenance_profiles import load_profiles as _load_profiles
        try:
            _ws_profiles = _load_profiles(PROFILES_PATH)
        except (OSError, ValueError) as exc:
            logbus.log(tr("loader_error") + f": {exc}")
            _ws_profiles = []
        def _has_com_device_for(platform: str) -> bool:
            """Non-invasive COM port probe while libusb polling is paused."""
            try:
                from serial.tools import list_ports
                ports = list(list_ports.comports())
            except Exception:
                return False
            for port in ports:
                vid = getattr(port, "vid", None)
                pid = getattr(port, "pid", None)
                desc = f"{getattr(port, 'description', '') or ''} {getattr(port, 'manufacturer', '') or ''}".lower()
                if platform == "mtk" and (vid == 0x0E8D or any(
                        k in desc for k in ("mediatek", "preloader", "mtk usb", "da usb vcom"))):
                    return True
                if platform == "spd" and (vid == 0x1782 or any(
                        k in desc for k in ("sprd", "unisoc", "spreadtrum", "sci "))):
                    return True
                if platform == "qcom" and ((vid == 0x05C6 and pid == 0x9008) or "9008" in desc or "qdloader" in desc):
                    return True
            return False

        _ws_service = MaintenanceService(engines, port_probe=_has_com_device_for)
        # Licensing: gate paid operations behind the server when configured.
        _ws_client = None
        _ws_server = os.environ.get("SRYATOOL_LICENSE_SERVER", "")
        _ws_license = os.environ.get("SRYATOOL_LICENSE_ID", "")
        if _ws_server and _ws_license:
            from sryatool.core.licensing import LicenseClient
            _ws_client = LicenseClient(
                _ws_server, _ws_license, anon_key=os.environ.get("SRYATOOL_LICENSE_ANON", ""))
        _ws_runner = WorkspaceRunner(_ws_service, _ws_profiles, gate=_ws_client)
        workspace = WorkspaceWindow(engines=engines, logbus=logbus, runner=_ws_runner)

        def _ws_run_worker(worker, on_finish=None, stop=None) -> None:
            """Start a worker under the busy guard; hold its reference until the
            thread ends, so a second operation can't destroy a running thread.
            ``stop`` ends it early, and is only given when that can't harm the phone."""
            # worker.line -> console.say is a bound method of a main-thread QObject,
            # so Qt delivers it queued (safe). on_finish, however, is often a lambda
            # that updates widgets; connecting it straight to the cross-thread
            # finished signal would run it on the WORKER thread and crash Qt. So we
            # only capture the result on the worker thread (a dict write is safe)
            # and invoke on_finish from _done, which runs on the main thread.
            if hasattr(worker, "line"):
                worker.line.connect(workspace.console.say)
            if hasattr(worker, "progress"):
                worker.progress.connect(workspace.show_progress)
            result: dict = {}
            if hasattr(worker, "finished"):
                worker.finished.connect(
                    lambda *a: result.__setitem__("value", a[0] if a else None))
            live = getattr(workspace, "_ws_live", [])
            live.append(worker)
            workspace._ws_live = live
            workspace._ws_stop = stop
            workspace.set_operation_busy(True, stoppable=stop is not None)

            def _done() -> None:
                if not isinstance(worker, (InfoWorker, DriverInstallWorker)) and type(worker).__name__ not in (
                    "SmartDriverWorker", "AppUpdateWorker"
                ):
                    workspace.expect_restart()
                workspace.set_operation_busy(False)
                try:
                    live.remove(worker)
                except ValueError:
                    pass
                if on_finish is not None and "value" in result:
                    on_finish(result["value"])

            workspace._ws_thread = start_in_thread(worker, workspace, _done)

        def _authorize_then(op: str, on_ok) -> None:
            """Authorize a paid op OFF the UI thread (keeps the window responsive),
            then call on_ok(voucher). Policy: free ops never call this; a paid op
            with no reachable server is blocked (fail-closed)."""
            say = workspace.console.say
            device = workspace.current_device() or ""
            if _ws_client is None:
                # No license server configured yet: run the operation unlocked so
                # the tool is fully usable for on-device testing now. Real gating
                # activates automatically once SRYATOOL_LICENSE_SERVER is set.
                on_ok("dev")
                return
            from sryatool.ui.workers import AuthorizeWorker
            workspace.set_operation_busy(True)  # locked across the network call too
            auth = AuthorizeWorker(_ws_client, op, device)
            outcome: dict = {}
            auth.ok.connect(lambda v: outcome.__setitem__("voucher", v))
            auth.failed.connect(lambda r: outcome.__setitem__("reason", r))
            workspace._ws_auth = auth

            def _auth_done() -> None:
                workspace._ws_auth = None
                if "voucher" in outcome:
                    on_ok(outcome["voucher"])
                else:
                    workspace.set_operation_busy(False)
                    say(f"License refused ({outcome.get('reason', 'unauthorized')})", "WARN")

            workspace._ws_auth_thread = start_in_thread(auth, workspace, _auth_done)

        def _open_ws_page(name: str):
            from sryatool.ui.pages.mtk_flash import MtkFlashPage
            from sryatool.ui.pages.spd_hub import SpdHubPage
            from sryatool.ui.pages.backup import BackupPage
            cls = {"mtk_flash": MtkFlashPage, "spd_hub": SpdHubPage,
                   "backup": BackupPage}.get(name)
            if cls is None:
                return None
            page = cls(engines, logbus)
            platform = workspace.current_platform()
            if name == "backup" and platform in ("mtk", "spd", "qcom"):
                page.set_platform(platform)
            info = workspace.current_info()
            if name == "mtk_flash" and info is not None:
                page.set_chip((info.extra or {}).get("hwcode"))
            workspace.share_with(page)
            page.setWindowTitle(name)
            page.resize(960, 680)
            page.show()
            pages = getattr(workspace, "_ws_pages", [])
            pages.append(page)            # keep a reference so it isn't GC'd
            workspace._ws_pages = pages
            return page

        def _run_samsung_flash() -> None:
            import os as _os
            from PySide6.QtWidgets import QFileDialog
            from sryatool.ui.samsung_flash_flow import SamsungFlashFlow
            from sryatool.firmware.samsung_parser import detect_slot_type
            say = workspace.console.say
            files, _sel = QFileDialog.getOpenFileNames(
                workspace, "اختر ملفات فلاشة سامسونج (BL / AP / CP / CSC)", "",
                "Odin (*.tar *.tar.md5 *.md5);;All files (*)")
            if not files:
                say("لم تُختَر ملفات فلاشة.", "WARN")
                return
            flow = SamsungFlashFlow(
                engine=engines.samsung,
                confirmed_ownership=workspace.ownership_confirmed(),
                license_token="")  # the server voucher is requested last, off-thread
            for path in files:
                flow.set_archive(detect_slot_type(_os.path.basename(path)), path)
            try:
                plan = flow.plan(device_info=workspace.current_info())
            except Exception as exc:
                say(f"فشل تحليل الفلاشة: {exc}", "WARN")
                return
            bit = plan.bit_version if plan.bit_version is not None else "?"
            say(f"الموديل: {plan.model or '?'} · BIT: {bit}")
            if plan.writable_partitions:
                say("أقسام ستُكتب: " + ", ".join(plan.writable_partitions), "OK")
            if plan.excluded_protected:
                say("أقسام محمية مستبعدة تلقائياً: " + ", ".join(plan.excluded_protected))
            for warning in plan.warnings:
                say(warning)
            workspace._samsung_flow = flow   # keep a reference
            # Everything except the license must be ready before we confirm/authorize.
            reasons = [r for r in flow.blocking_reasons() if "الترخيص" not in r]
            if reasons:
                say("لا يمكن بدء الكتابة بعد: " + "؛ ".join(reasons), "WARN")
                return
            from sryatool.ui.confirm import confirm
            from sryatool.core.auth_advisor import requirement_for
            adv = requirement_for("odin_signed").summary("ar")
            if not confirm(workspace, "تأكيد فلاش سامسونج",
                           "سيُكتب على الهاتف: " + ", ".join(plan.writable_partitions)
                           + "\nالأقسام المحمية تبقى مقفلة.\n" + adv + "\nمتابعة؟", "فلاش"):
                say("أُلغيت الكتابة.", "WARN")
                return
            import tempfile
            from sryatool.ui.workers import SamsungFlashWorker

            def _start(voucher):
                flow.license_token = voucher
                work_dir = tempfile.mkdtemp(prefix="srya_odin_")
                worker = SamsungFlashWorker(flow, files, work_dir)
                _ws_run_worker(worker, on_finish=lambda res: say(
                    "تمّ الفلاش" if getattr(res, "ok", False) else f"فشل: {getattr(res, 'error', res)}",
                    "OK" if getattr(res, "ok", False) else "WARN"))

            say("طلب تفويض الفلاش…")
            _authorize_then("flash_firmware", _start)

        def _run_qcom_flash() -> None:
            from PySide6.QtWidgets import QFileDialog
            from sryatool.ui.qcom_flash_flow import QcomFlashFlow
            say = workspace.console.say
            xml, _sel = QFileDialog.getOpenFileName(
                workspace, "اختر ملف rawprogram XML", "", "rawprogram (*.xml);;All files (*)")
            if not xml:
                say("لم يُختَر ملف rawprogram.", "WARN")
                return
            import os as _os
            fw_dir = QFileDialog.getExistingDirectory(
                workspace, "اختر مجلد صور الفلاشة", _os.path.dirname(xml))
            if not fw_dir:
                say("لم يُختَر مجلد الصور.", "WARN")
                return
            flow = QcomFlashFlow(
                engine=engines.qcom, rawprogram_xml=xml, firmware_dir=fw_dir,
                confirmed_ownership=workspace.ownership_confirmed(), license_token="")
            reasons = [r for r in flow.blocking_reasons() if "الترخيص" not in r]
            if reasons:
                say("لا يمكن بدء الكتابة بعد: " + "؛ ".join(reasons), "WARN")
                return
            from sryatool.ui.confirm import confirm
            from sryatool.core.auth_advisor import requirement_for, auth_mode_for_soc
            _info = workspace.current_info()
            _soc = getattr(_info, "chipset", None) if _info else None
            adv = requirement_for(auth_mode_for_soc(_soc) or "firehose_no_auth").summary("ar")
            if not confirm(workspace, "تأكيد فلاش كوالكوم",
                           "سيُكتب على الهاتف من rawprogram (تُتخطّى الأقسام المحمية،\n"
                           "ويُتحقَّق بـ SHA-256).\n" + adv + "\nمتابعة؟", "فلاش"):
                say("أُلغيت الكتابة.", "WARN")
                return
            from sryatool.ui.workers import QcomFlashWorker

            def _start(voucher):
                flow.license_token = voucher
                worker = QcomFlashWorker(flow)
                worker.progress.connect(workspace.show_progress)  # queued; a lambda is not
                _ws_run_worker(worker, on_finish=lambda res: say(
                    "تمّ الفلاش" if getattr(res, "ok", False) else f"فشل: {getattr(res, 'error', res)}",
                    "OK" if getattr(res, "ok", False) else "WARN"))

            say("طلب تفويض الفلاش…")
            _authorize_then("flash_firmware", _start)

        from PySide6.QtCore import QObject as _QObject, Signal as _Signal, Slot as _Slot

        class _CallWorker(_QObject):
            line = _Signal(str)
            finished = _Signal(object)

            def __init__(self, call):
                super().__init__()
                self._call = call

            @_Slot()
            def run(self):
                try:
                    self._call(self.line.emit)
                except Exception as exc:  # the console already has the detail lines
                    self.line.emit(str(exc) or type(exc).__name__)
                self.finished.emit(None)

        def _ws_read(mode) -> None:
            """Read this phone; every way to start a read ends up here."""
            if workspace.operation_busy():
                workspace.console.say("عملية جارية — انتظر انتهاءها", "WARN")
                return
            engine = reader_for(mode, engines)
            if engine is None:
                workspace.console.say(
                    f"{mode.name if mode else '?'}: محرّك هذا الوضع غير موجود في هذه النسخة.",
                    "WARN")
                return
            # adb and fastboot answer or time out by themselves within seconds.
            _ws_run_worker(InfoWorker(engine, mode), on_finish=workspace.set_device_info,
                           stop=getattr(engine, "cancel_read", None))

        def _ws_wait_mtk() -> None:
            """Preloader mode lasts a few seconds, so mtk must already be running."""
            workspace.console.say(
                "بانتظار هاتف ميدياتك: أطفئه، ثم اضغط رفع+خفض الصوت ووصّل الكابل "
                "(أو وصّله دون أزرار لوضع Preloader). للإلغاء اضغط Stop.", "OK")
            _ws_read(DeviceMode.MTK_BROM)

        def _ws_stop() -> None:
            stop = getattr(workspace, "_ws_stop", None)
            if stop is not None and stop() is False:
                workspace.stop_refused()

        def _ws_settings() -> None:
            page = window.page("settings")
            if page.parent() is not None:  # detach once from the hidden MainWindow
                page.setParent(None)
                page.setWindowFlag(Qt.WindowType.Window, True)
                page.setWindowTitle(tr("settings"))
                page.resize(720, 760)
            page.show()
            page.raise_()
            page.activateWindow()

        def _run_ws_builtin(key: str) -> None:
            from sryatool.ui.workspace_builtins import resolve_builtin
            say = workspace.console.say
            action = resolve_builtin(key, workspace.current_platform())
            if action.kind == "info":
                _ws_read(workspace.current_mode())
            elif action.kind == "partition_map":
                from sryatool.ui.present import size_text
                engine = getattr(engines, action.engine_attr, None)
                if engine is None or not hasattr(engine, "list_partitions"):
                    say("Partition Map: محرّك هذا الوضع غير متاح.", "WARN")
                    return
                say("جارٍ قراءة جدول الأقسام…")

                def _list_parts(emit):
                    parts = engine.list_partitions()
                    if not parts:
                        emit("لم يتم العثور على أقسام.")
                        return
                    emit(f"عدد الأقسام: {len(parts)}")
                    for part in parts:
                        emit(f"  {part.name:<22} {size_text(part.size)}")

                _ws_run_worker(_CallWorker(_list_parts), stop=getattr(engine, "cancel_read", None))
            elif action.kind == "save_report":
                from datetime import datetime as _dt
                from PySide6.QtWidgets import QFileDialog
                from sryatool.ui.present import device_report, info_lines, report_file_name
                info = workspace.current_info()
                now = _dt.now()
                default_name = report_file_name(info, now) if info else f"Syriatool-report-{now:%Y%m%d-%H%M}.txt"
                dest, _flt = QFileDialog.getSaveFileName(
                    workspace, "حفظ تقرير الجهاز", default_name, "Text (*.txt);;All files (*)")
                if not dest:
                    return
                lines = info_lines(info) if info else [f"Mode: {workspace.current_mode()}"]
                try:
                    write_text(dest, device_report(lines, now))
                    say(f"تم حفظ التقرير: {dest}", "OK")
                except OSError as exc:
                    say(f"تعذّر حفظ التقرير: {exc}", "WARN")
            elif action.kind == "service_tool":
                from sryatool.engines.service_tools import (
                    mtk_meta_enable_adb,
                    mtk_meta_read_info,
                    mtk_meta_reboot_normal,
                    samsung_testmode_enable_adb,
                )
                dispatch = {
                    "samsung_enable_adb": samsung_testmode_enable_adb,
                    "mtk_meta_info": mtk_meta_read_info,
                    "mtk_meta_adb": mtk_meta_enable_adb,
                    "mtk_meta_reboot": mtk_meta_reboot_normal,
                }
                fn = dispatch.get(action.reason)
                if fn is None:
                    say(f"{key}: service tool unavailable", "WARN")
                    return
                _ws_run_worker(_CallWorker(lambda emit, _fn=fn: _fn(on_line=emit)))
            elif action.kind == "browser":
                from sryatool.engines.service_tools import (
                    CHROME_URL, YOUTUBE_URL, open_youtube_or_chrome)
                url = YOUTUBE_URL if action.reason == "open_youtube" else CHROME_URL
                worker = _CallWorker(
                    lambda emit: open_youtube_or_chrome(url, engines.adb, emit))
                _ws_run_worker(worker)
            elif action.kind == "reboot":
                engine = getattr(engines, action.engine_attr, None)
                if engine is None or not hasattr(engine, "reboot_normal"):
                    say("Reboot: engine unavailable", "WARN")
                    return
                say("جارٍ إعادة تشغيل النظام…")
                from sryatool.ui.workers import RebootWorker
                _ws_run_worker(
                    RebootWorker(engine), stop=getattr(engine, "cancel_read", None),
                    on_finish=lambda error: error and say(f"Reboot failed: {error}", "WARN"))
            elif action.kind == "adb_reboot":
                from sryatool.ui.workers import TaskWorker
                from sryatool.engines.adb_engine import AdbTask
                engine = engines.fastboot if workspace.current_platform() == "fastboot" else engines.adb
                if engine is None:
                    say("Reboot: engine unavailable", "WARN")
                    return
                say("إرسال أمر إعادة التشغيل…")
                worker = TaskWorker(engine, AdbTask(key, "", (tuple(action.args),), timeout=30))
                _ws_run_worker(worker, on_finish=lambda res: say(
                    "تم" if getattr(res, "ok", False) else f"فشل: {getattr(res, 'error', None) or getattr(res, 'status', None) or res}",
                    "OK" if getattr(res, "ok", False) else "WARN"))
            elif action.kind == "samsung_flash":
                _run_samsung_flash()
            elif action.kind == "qcom_flash":
                _run_qcom_flash()
            elif action.kind == "open_page":
                if _open_ws_page(action.page) is None:
                    say(f"{action.page}: page unavailable", "WARN")
            else:
                say(action.message or f"{key}: not available", "WARN")

        def _run_ws(key: str) -> None:
            # The Security buttons carry real profile ids. The window only lets a
            # confirm-gated operation be started after the ownership box is ticked,
            # and MaintenanceService re-checks every partition before it acts.
            if workspace.operation_busy():
                workspace.console.say("عملية جارية — انتظر انتهاءها", "WARN")
                return
            profile = _ws_runner.by_id(key)
            if profile is None:
                _run_ws_builtin(key)
                return

            def _start_profile(_voucher=None):
                worker = MaintenanceWorker(_ws_service, profile, "")
                # Bound method of a main-thread QObject -> Qt delivers it queued.
                # A lambda here would run on the worker thread and crash Qt.
                worker.phase.connect(workspace.console.say)
                _ws_run_worker(worker, stop=worker.cancel, on_finish=lambda res: workspace.console.say(
                    "done" if getattr(res, "ok", False) else "failed",
                    "OK" if getattr(res, "ok", False) else "WARN"))

            # Paid operations need a fresh, server-signed voucher bound to this
            # phone, requested off the UI thread. Free operations run directly.
            if _ws_runner.requires_license(profile):
                workspace.console.say(f"{profile.label}: طلب تفويض…")
                _authorize_then(profile.id, _start_profile)
            else:
                _start_profile()

        def _ws_adb_scan() -> None:
            """Force an ADB read. Running adb is what makes the phone show its
            'Allow USB debugging (RSA)' prompt, so this is how the technician
            triggers authorization; the result (incl. an unauthorized state) is
            reported by set_device_info."""
            workspace.console.say(
                "فحص ADB… إن ظهرت «السماح بتصحيح USB / RSA» على الهاتف فاقبلها.", "OK")
            _ws_read(DeviceMode.ADB)

        def _ws_mtp_scan() -> None:
            workspace.console.say(
                "فحص MTP (نقل الملفات)… افتح قفل الشاشة واختر «نقل الملفات» من إشعار USB "
                "إن لم يظهر الهاتف.", "OK")
            _ws_read(DeviceMode.MTP)

        def _ws_com_scan() -> None:
            try:
                from serial.tools import list_ports
                ports = list(list_ports.comports())
            except Exception as exc:
                workspace.console.say(f"تعذّر فحص المنافذ: {exc}", "WARN")
                return
            if not ports:
                workspace.console.say(
                    "لا توجد منافذ COM. وصّل الهاتف وثبّت تعريف VCOM/Preloader.", "WARN")
                return
            for port in ports:
                workspace.console.say(f"COM: {port.device} — {port.description}", "OK")

        def _install_ws_drivers() -> None:
            """Install the bundled USB drivers (UsbDk for MTK BROM, any .inf) and
            report to the workspace console."""
            if workspace.operation_busy():
                workspace.console.say("عملية جارية — انتظر انتهاءها", "WARN")
                return
            workspace.console.say("تثبيت تعريفات USB… وافق على نافذة ويندوز إن ظهرت.")
            worker = DriverInstallWorker(DRIVERS_DIR)
            worker.report.connect(workspace.console.say)
            _ws_run_worker(worker)

        workspace.adb_scan.connect(_ws_adb_scan)
        workspace.com_scan.connect(_ws_com_scan)
        workspace.mtp_scan.connect(_ws_mtp_scan)
        workspace.install_drivers.connect(_install_ws_drivers)
        workspace.run_operation.connect(_run_ws)
        workspace.read_requested.connect(_ws_read)
        workspace.wait_mtk.connect(_ws_wait_mtk)
        workspace.stop_requested.connect(_ws_stop)
        def _run_ws_update() -> None:
            """Fast multi-connection in-app update with resume & SHA-256 verification."""
            if workspace.operation_busy():
                workspace.console.say("عملية جارية — انتظر انتهاءها قبل التحديث", "WARN")
                return
            from sryatool.ui.workers import AppUpdateWorker
            worker = AppUpdateWorker(sryatool.__version__, UPDATES_DIR)
            worker.report.connect(workspace.console.say)

            def _on_update_done(res) -> None:
                if getattr(res, "status", "") != "downloaded":
                    return
                from sryatool.ui.confirm import confirm
                from sryatool.core.app_updater import launch_installer
                if not confirm(
                    workspace, "تثبيت التحديث الجديد",
                    f"تم تنزيل الإصدار v{res.latest_version} بنجاح.\n"
                    "سيُغلق البرنامج الآن لتثبيت التحديث ثم يُعاد تشغيله تلقائياً.\nمتابعة؟",
                    "تثبيت الآن",
                ):
                    workspace.console.say("تم حفظ المثبّت ويمكنك تثبيته لاحقاً من مجلد updates.", "INFO")
                    return
                try:
                    launch_installer(res.installer_path)
                    QApplication.quit()
                except Exception as exc:
                    workspace.console.say(f"تعذّر تشغيل المثبّت: {exc}", "WARN")

            _ws_run_worker(worker, on_finish=_on_update_done, stop=worker.cancel)

        def _install_smart_drivers(spec_ids) -> None:
            if workspace.operation_busy():
                workspace.console.say('عملية جارية — انتظر انتهاءها', 'WARN')
                return
            ids = [str(x) for x in (spec_ids or []) if x]
            if not ids:
                _install_ws_drivers()
                return
            from sryatool.ui.workers import SmartDriverWorker
            worker = SmartDriverWorker(ids, DRIVERS_DIR)
            worker.report.connect(workspace.console.say)

            def _on_smart_done(results) -> None:
                import webbrowser
                items = list(results or [])
                for r in items:
                    if getattr(r, 'status', '') == 'manual_url' and getattr(r, 'open_url', ''):
                        try:
                            webbrowser.open(r.open_url)
                        except Exception:
                            pass
                if items and all(getattr(r, 'status', '') in ('installed', 'already') for r in items):
                    workspace.set_driver_diagnosis(None)

            _ws_run_worker(worker, on_finish=_on_smart_done, stop=worker.cancel)

        workspace.smart_driver_requested.connect(_install_smart_drivers)
        workspace.settings_requested.connect(_ws_settings)
        workspace.update_requested.connect(_run_ws_update)
        workspace.set_auto_read(settings.auto_read)
        workspace.auto_read_changed.connect(
            lambda on: window.page("settings").change(auto_read=on))
        workspace.closed.connect(window.close)
        window.follow_workspace(workspace)
        workspace.show()
    def report_usb_error(text: str) -> None:
        logbus.log(text)
        if workspace is not None:
            workspace.console.say(text, "WARN")

    backend = _load_libusb(report_usb_error)  # after the window, so a failure shows

    visible = EventFilter()
    last_error = None

    def poll() -> None:
        nonlocal last_error
        # Pause libusb descriptor polling while an active phone job owns USB/UsbDk.
        if window._busy() or (workspace is not None and workspace.operation_busy()):
            return
        try:
            events = monitor.poll()
        except Exception as exc:
            error = f"{tr('usb_error')}: {str(exc) or type(exc).__name__}"
            if error != last_error:  # once, not every second
                report_usb_error(error)
            last_error = error
            return
        last_error = None
        shown = visible(events)
        for event in shown:
            logbus.log(describe_event(event))
            window.handle_event(event)
            if workspace is not None:
                _ws_service.on_event(event)  # SPD and Qualcomm tasks wait for this
            if not isinstance(event, Connected) and event.vid == 0x0E8D and engines.mtk is not None:
                clear = getattr(engines.mtk, "clear_session", None)
                if clear is not None:
                    clear()
        if workspace is not None and shown:
            workspace.handle_events(shown)
            try:
                from sryatool.core.driver_matcher import diagnose_connected_drivers
                target = workspace.presence.target
                if target is None:
                    workspace.set_driver_diagnosis(None)
                else:
                    t_mode, t_vid, t_pid = target
                    if any(isinstance(ev, Connected) and (ev.vid, ev.pid) == (t_vid, t_pid) for ev in shown):
                        pnp_list = []
                        if devices is not None and getattr(devices, '_use_native', False):
                            try:
                                pnp_list = devices.drivers(t_vid, t_pid)
                            except Exception:
                                pnp_list = []
                        diag = diagnose_connected_drivers(t_vid, t_pid, t_mode, pnp_list, DRIVERS_DIR)
                        workspace.set_driver_diagnosis(diag)
                        if diag.actionable and diag.summary_ar:
                            workspace.console.say(diag.summary_ar, 'WARN')
            except Exception:
                pass

    poll()
    timer = QTimer(window)
    timer.timeout.connect(poll)
    timer.start(POLL_INTERVAL_MS)

    if "--self-check" in sys.argv:
        return _self_check(app, window, sys.argv[-1], workspace)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
