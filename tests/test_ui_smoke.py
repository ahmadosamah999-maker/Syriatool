import os; os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")  # skip, rather than break collection, without Qt

from PySide6.QtCore import QEventLoop, QObject, Qt, QThread, QTimer, Slot
from PySide6.QtWidgets import QApplication, QFileDialog

from sryatool.core.flash_worker import FlashParams, FlashWorker
from sryatool.core.logbus import LogBus
from sryatool.core.settings import Settings
from sryatool.core.types import DeviceInfo, DeviceMode, Partition
from sryatool.detect.monitor import Connected, Disconnected
from sryatool.engines.adb_engine import TaskResult
from sryatool.engines.mtk_engine import (
    BackupResult,
    FlashResult,
    ReadCancelled,
    WipeResult,
)
from sryatool.scatter.parser import is_protected
from sryatool.ui.main_window import MainWindow
from sryatool.ui.strings import tr
from sryatool.ui.workers import InfoWorker, start_in_thread


# Defined here rather than taken from pytest-qt, which the project does not use.
@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def fake_engines():
    return SimpleNamespace(adb=object(), mtk=object())


@pytest.fixture
def fake_monitor():
    return SimpleNamespace(poll=lambda: [])


@pytest.fixture
def logbus(qapp):
    return LogBus()


def test_window_builds_and_switches(qapp, fake_engines, fake_monitor, logbus):
    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus)
    for page in w.page_names():
        w.goto(page)
        assert w.current_page_name() == page
    assert w.layoutDirection().name == "RightToLeft"   # Arabic-first


def test_logged_line_reaches_logs_page_and_status_bar(
        qapp, fake_engines, fake_monitor, logbus):
    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus)
    logbus.log("سطر تجريبي")
    assert "سطر تجريبي" in w.page("logs").view.toPlainText()
    assert w.statusBar().currentMessage() == "سطر تجريبي"


def choose(monkeypatch, path):
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *args, **kwargs: (str(path), ""))


def test_support_report_is_saved_from_the_logs_page(
        qapp, fake_engines, fake_monitor, logbus, tmp_path, monkeypatch):
    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus,
                   make_report=lambda: "تقرير الدعم")
    choose(monkeypatch, tmp_path / "report.txt")
    w.page("logs").save_button.click()
    assert "تقرير الدعم" in (tmp_path / "report.txt").read_text(encoding="utf-8-sig")
    assert str(tmp_path / "report.txt") in w.page("logs").view.toPlainText()


def test_a_report_that_cannot_be_saved_says_so(
        qapp, fake_engines, fake_monitor, logbus, tmp_path, monkeypatch):
    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus)
    choose(monkeypatch, tmp_path / "missing" / "report.txt")
    w.page("logs").save_button.click()
    assert tr("save_failed") in w.page("logs").view.toPlainText()


def test_device_report_can_be_copied_and_saved(
        qapp, fake_engines, fake_monitor, logbus, tmp_path, monkeypatch):
    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus)
    page = w.page("device_info")
    assert not page.copy_button.isEnabled() and not page.save_button.isEnabled()

    page._show(DeviceInfo(mode=DeviceMode.ADB, extra={"status": "unauthorized"}))
    assert not page.save_button.isEnabled()  # nothing was read

    page._show(DeviceInfo(mode=DeviceMode.ADB, brand="samsung", model="SM-A145P"))
    page.copy_button.click()
    assert "SM-A145P" in qapp.clipboard().text()
    choose(monkeypatch, tmp_path / "device.txt")
    page.save_button.click()
    assert "SM-A145P" in (tmp_path / "device.txt").read_text(encoding="utf-8-sig")

    page.on_event(Connected(DeviceMode.ADB, 1, 1))  # another phone
    assert not page.copy_button.isEnabled() and not page.save_button.isEnabled()


def test_flash_page_never_preselects_protected(
        qapp, fake_engines, fake_monitor, logbus):
    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus)
    page = w.page("mtk_flash")
    page.load_scatter(str(Path(__file__).parent / "fixtures" / "sample_scatter.txt"))
    assert page.selected_names()
    assert not any(is_protected(name) for name in page.selected_names())
    row = next(r for r in range(page.list.count())
               if page.list.item(r).text().startswith("preloader"))
    item = page.list.item(row)
    enabled = Qt.ItemFlag.ItemIsEnabled

    # Greyed out, and even a forced tick is not flashed.
    assert not item.flags() & enabled
    item.setCheckState(Qt.CheckState.Checked)
    assert "preloader" not in page.selected_names()
    page.select_all()
    assert not any(is_protected(name) for name in page.selected_names())
    assert page.backup.isChecked()


def test_flash_worker_delivers_result_off_the_ui_thread(qapp):
    owner = QObject()
    backend_thread = []

    class Engine:
        def plan_flash(self, partitions, selected):
            return []

        def flash(self, *args, platform, may_start=None):
            backend_thread.append(QThread.currentThread())
            return FlashResult(True, ["boot"])

    worker = FlashWorker(Engine(), FlashParams([], ["boot"], ""))
    results = []
    loop = QEventLoop()
    worker.finished.connect(results.append)
    start_in_thread(worker, owner, loop.quit)
    QTimer.singleShot(5000, loop.quit)
    loop.exec()
    assert results and results[0].ok
    assert backend_thread[0] is not qapp.thread()


class WaitingMtk:
    """Like mtk with no phone yet: read_info blocks until told to go on."""

    def __init__(self):
        self.go = threading.Event()
        self.cancelled = False

    def cancel_read(self):
        self.cancelled = True
        self.go.set()

    def read_info(self):
        self.go.wait(5)
        if self.cancelled:
            return DeviceInfo(mode=DeviceMode.MTK_BROM, extra={"status": "cancelled"})
        return DeviceInfo(mode=DeviceMode.MTK_BROM, chipset="MT6769", storage="64 GiB")


def run_until(done):
    loop = QEventLoop()
    timer = QTimer()
    timer.timeout.connect(lambda: done() and loop.quit())
    timer.start(10)
    QTimer.singleShot(5000, loop.quit)
    loop.exec()
    timer.stop()
    assert done()


def test_wait_reads_a_phone_that_connects_later_and_keeps_the_result(
        qapp, fake_monitor, logbus):
    mtk = WaitingMtk()
    w = MainWindow(engines=SimpleNamespace(adb=object(), mtk=mtk),
                   monitor=fake_monitor, logbus=logbus)
    page = w.page("device_info")
    page.wait_button.click()
    assert page.busy and not page.read_button.isEnabled()
    assert page.wait_button.text() == tr("cancel")
    w.handle_event(Connected(DeviceMode.MTK_PRELOADER, 0x0E8D, 0x2000))
    mtk.go.set()
    run_until(lambda: not page.busy)
    assert "MT6769" in page.details.text() and page.save_button.isEnabled()
    assert page.wait_button.text() == tr("wait_mtk")
    w.handle_event(Disconnected(0x0E8D, 0x2000))  # the report outlives the cable
    assert "MT6769" in page.details.text() and page.save_button.isEnabled()


def test_wait_can_be_cancelled(qapp, fake_monitor, logbus):
    mtk = WaitingMtk()
    w = MainWindow(engines=SimpleNamespace(adb=object(), mtk=mtk),
                   monitor=fake_monitor, logbus=logbus)
    page = w.page("device_info")
    page.wait_button.click()
    page.wait_button.click()
    run_until(lambda: not page.busy)
    assert page.details.text() == tr("status_cancelled")
    assert page.wait_button.isEnabled() and page.read_button.isEnabled()


def test_closing_while_waiting_cancels_then_closes(qapp, fake_monitor, logbus):
    mtk = WaitingMtk()
    w = MainWindow(engines=SimpleNamespace(adb=object(), mtk=mtk),
                   monitor=fake_monitor, logbus=logbus)
    w.show()
    w.page("device_info").wait_button.click()
    w.close()
    run_until(lambda: not w.isVisible())
    assert mtk.cancelled


class ReadingMtk(WaitingMtk):
    def __init__(self, hwcode="0x766"):
        super().__init__()
        self.reads, self.models, self.hwcode = 0, [], hwcode

    def set_model(self, model):
        self.models.append(model)

    def read_info(self):
        self.reads += 1
        info = super().read_info()
        info.extra.setdefault("hwcode", self.hwcode)
        return info


class ReadingAdb:
    def __init__(self, *statuses):
        self.statuses, self.reads = list(statuses), 0

    def read_info(self):
        self.reads += 1
        status = self.statuses.pop(0) if self.statuses else None
        if status:
            return DeviceInfo(mode=DeviceMode.ADB, extra={"status": status})
        return DeviceInfo(mode=DeviceMode.ADB, brand="samsung", model="SM-A145P")


def auto_window(mtk, adb, monitor, logbus, on_settings=None, **settings):
    w = MainWindow(engines=SimpleNamespace(adb=adb, mtk=mtk), monitor=monitor,
                   logbus=logbus, settings=Settings(**settings), on_settings=on_settings)
    return w, w.page("connect")


BROM = Connected(DeviceMode.MTK_BROM, 0x0E8D, 0x0003)
ADB_PHONE = Connected(DeviceMode.ADB, 0x04E8, 0x6860)


def test_auto_connect_reads_the_chip_without_a_click(qapp, fake_monitor, logbus):
    mtk = ReadingMtk()
    w, page = auto_window(mtk, ReadingAdb(), fake_monitor, logbus, auto_connect=True)
    assert page.auto.isChecked() and page.status.text() == tr("waiting_phone")
    w.handle_event(BROM)
    assert page.busy and not w.page("backup").read_button.isEnabled()
    mtk.go.set()
    run_until(lambda: not page.busy)
    assert all(text in page.details.text() for text in ("MT6769", "0x766", "64 GiB"))
    assert "MT6769" in w.page("logs").view.toPlainText()
    w.handle_event(Disconnected(0x0E8D, 0x0003))  # the DA comes up under another id
    w.handle_event(Connected(DeviceMode.MTK_PRELOADER, 0x0E8D, 0x2001))
    assert not page.busy and mtk.reads == 1


def test_nothing_is_read_without_auto_connect(qapp, fake_monitor, logbus):
    mtk = ReadingMtk()
    w, page = auto_window(mtk, ReadingAdb(), fake_monitor, logbus)
    w.handle_event(BROM)
    assert not page.busy and mtk.reads == 0
    page.auto.setChecked(True)  # the phone is already there
    mtk.go.set()
    run_until(lambda: not page.busy)
    assert mtk.reads == 1


def test_auto_connect_waits_for_the_technician_to_allow_debugging(
        qapp, fake_monitor, logbus):
    mtk, adb = ReadingMtk(), ReadingAdb("unauthorized")
    w, page = auto_window(mtk, adb, fake_monitor, logbus, auto_connect=True)
    w.handle_event(ADB_PHONE)
    run_until(lambda: adb.reads == 2 and not page.busy)
    assert "SM-A145P" in page.details.text() and mtk.models == ["SM-A145P"]


def test_auto_connect_leaves_a_phone_that_another_page_uses(qapp, fake_monitor, logbus):
    mtk = ReadingMtk()
    w, page = auto_window(mtk, ReadingAdb(), fake_monitor, logbus, auto_connect=True)
    w.page("backup").busy_changed.emit(True)
    w.handle_event(BROM)
    assert not page.busy and mtk.reads == 0


def test_an_automatic_read_can_be_cancelled(qapp, fake_monitor, logbus):
    mtk = ReadingMtk()
    w, page = auto_window(mtk, ReadingAdb(), fake_monitor, logbus, auto_connect=True)
    w.handle_event(BROM)
    page.cancel_button.click()
    run_until(lambda: not page.busy)
    assert page.details.text() == tr("status_cancelled")


def test_auto_connect_is_remembered_with_the_other_settings(qapp, fake_monitor, logbus):
    saved = []
    w, page = auto_window(ReadingMtk(), ReadingAdb(), fake_monitor, logbus,
                          on_settings=saved.append, da_file="x.bin")
    page.auto.setChecked(True)
    assert saved[-1] == Settings(da_file="x.bin", auto_connect=True)
    w.page("settings").da.clear_button.click()
    assert saved[-1] == Settings(auto_connect=True)


SAMPLE = str(Path(__file__).parent / "fixtures" / "sample_scatter.txt")  # MT6765


@pytest.mark.parametrize("hwcode, allowed", [("0x766", True), ("0x707", False)])
def test_flashing_is_blocked_for_a_phone_with_another_chip(
        qapp, fake_monitor, logbus, hwcode, allowed):
    mtk = ReadingMtk(hwcode)
    w, page = auto_window(mtk, ReadingAdb(), fake_monitor, logbus, auto_connect=True)
    flash = w.page("mtk_flash")
    flash.load_scatter(SAMPLE)
    assert "MT6765" in flash.path_label.text() and flash.flash_button.isEnabled()
    w.handle_event(BROM)
    mtk.go.set()
    run_until(lambda: not page.busy)
    assert flash.flash_button.isEnabled() is allowed
    assert ("MT6768" in flash.banner.text()) is not allowed
    w.handle_event(Disconnected(0x0E8D, 0x0003))  # the next phone may be the right one
    assert flash.flash_button.isEnabled() and flash.banner.text() == ""


def test_a_scatter_without_a_platform_can_not_be_flashed(
        qapp, fake_engines, fake_monitor, logbus, tmp_path):
    path = tmp_path / "scatter.txt"
    text = Path(SAMPLE).read_text(encoding="utf-8")
    path.write_text(text.replace("platform: MT6765", "platform: NONE"), encoding="utf-8")
    page = MainWindow(engines=fake_engines, monitor=fake_monitor,
                      logbus=logbus).page("mtk_flash")
    page.load_scatter(str(path))
    assert page.selected_names() and not page.flash_button.isEnabled()
    assert page.banner.text() == tr("platform_missing")


def test_a_flash_started_before_the_phone_is_connected_waits_and_can_be_cancelled(
        qapp, fake_monitor, logbus):
    class Mtk(WaitingMtk):
        def plan_flash(self, partitions, selected):
            return []

        def flash_problem(self, *args):
            self.go.wait(5)
            return tr("status_cancelled")

    mtk = Mtk()
    w, _connect = auto_window(mtk, ReadingAdb(), fake_monitor, logbus)
    page = w.page("mtk_flash")
    page.load_scatter(SAMPLE)
    page.start_flash()
    assert page.waiting and page.current.text() == tr("wait_hint")
    page.cancel_button.click()
    run_until(lambda: not page.busy)
    assert mtk.cancelled and tr("status_cancelled") in page.banner.text()


def test_no_wait_button_without_a_flash_engine(qapp, fake_monitor, logbus):
    w = MainWindow(engines=SimpleNamespace(adb=object(), mtk=None),
                   monitor=fake_monitor, logbus=logbus)
    w.page("device_info").set_device_busy(False)
    assert not w.page("device_info").wait_button.isEnabled()


def test_settings_page_applies_files_and_language(
        qapp, fake_engines, fake_monitor, logbus, tmp_path, monkeypatch):
    changes = []
    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus,
                   settings=Settings(), on_settings=changes.append)
    page = w.page("settings")
    da = tmp_path / "DA.bin"
    da.write_bytes(b"x")
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        lambda *args, **kwargs: (str(da), ""))
    page.da.pick_button.click()
    assert changes[-1].da_file == str(da) and "DA.bin" in page.da.label.text()
    page.da.clear_button.click()
    assert changes[-1].da_file == ""
    page.language.setCurrentIndex(page.language.findData("en"))
    assert changes[-1].language == "en"


def test_theme_targets_exist(qapp, fake_engines, fake_monitor, logbus):
    from sryatool.ui.theme import STYLESHEET
    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus)
    assert w.findChild(object, "OperationTab") is not None
    assert w.page("mtk_flash").flash_button.objectName() == "Danger"
    assert w.page("device_info").read_button.objectName() == "Primary"
    assert "#OperationTab" in STYLESHEET and "Primary" in STYLESHEET


class BackupMtk(WaitingMtk):
    """Lists its partitions once told to go on; every backup is recorded."""

    def __init__(self):
        super().__init__()
        self.backups = []
        self.go_backup = threading.Event()

    def list_partitions(self):
        self.go.wait(5)
        if self.cancelled:
            raise ReadCancelled("cancelled")
        return [Partition(name, 0x8000 * i, 1024, i, "", False, None)
                for i, name in enumerate(("nvram", "boot", "userdata"))]

    def backup(self, partitions, names, out_dir, progress_cb):
        self.go_backup.wait(5)
        self.backups.append((names, out_dir))
        return BackupResult(True, [f"{out_dir}/{name}.bin" for name in names])


@pytest.fixture
def backup_window(qapp, fake_monitor, logbus, tmp_path):
    mtk = BackupMtk()
    w = MainWindow(engines=SimpleNamespace(adb=object(), mtk=mtk),
                   monitor=fake_monitor, logbus=logbus)
    w.page("backup").set_folder(str(tmp_path))
    return w, w.page("backup"), mtk


def test_backup_page_lists_then_saves_the_selection(backup_window, tmp_path):
    w, page, mtk = backup_window
    others = (w.page("device_info").read_button, w.page("device_info").wait_button)
    assert not page.backup_button.isEnabled()

    page.read_button.click()
    assert page.waiting and page.read_button.text() == tr("cancel")
    assert not any(button.isEnabled() for button in others)
    mtk.go.set()
    run_until(lambda: not page.busy)
    assert page.selected_names() == ["nvram", "boot"]  # user data is opt-in
    assert [page.list.item(1, column).text() for column in range(3)] == [
        "boot", "1 KB", "0x8000"]
    assert tr("protected_mark") in page.list.item(0, 0).text()  # nvram: read only
    assert all(button.isEnabled() for button in others)

    page.backup_button.click()
    assert page.busy and not page.waiting
    assert not page.read_button.isEnabled() and not page.backup_button.isEnabled()
    assert not any(button.isEnabled() for button in others)
    w.show()
    w.close()
    assert w.isVisible()  # never closed while it drives the phone
    mtk.go_backup.set()
    run_until(lambda: not page.busy)
    assert mtk.backups == [(["nvram", "boot"], str(tmp_path))]
    assert tr("backup_ok") in page.banner.text()
    assert page.backup_button.isEnabled()


def test_backup_page_wait_can_be_cancelled(backup_window):
    _w, page, _mtk = backup_window
    page.read_button.click()
    page.read_button.click()
    run_until(lambda: not page.busy)
    assert page.status.text() == tr("status_cancelled")
    assert page.list.rowCount() == 0 and page.read_button.isEnabled()


def test_closing_while_the_backup_page_waits_cancels_then_closes(backup_window):
    w, page, mtk = backup_window
    w.show()
    page.read_button.click()
    w.close()
    run_until(lambda: not w.isVisible())
    assert mtk.cancelled


def test_other_operations_lock_the_backup_page(backup_window):
    w, page, mtk = backup_window
    w.page("device_info").wait_button.click()
    assert not page.read_button.isEnabled()
    mtk.go.set()
    run_until(lambda: not w.page("device_info").busy)
    assert page.read_button.isEnabled()
    w.page("mtk_flash").busy_changed.emit(True)
    assert not page.read_button.isEnabled()


def test_backup_page_without_a_flash_engine(qapp, fake_monitor, logbus):
    w = MainWindow(engines=SimpleNamespace(adb=object(), mtk=None),
                   monitor=fake_monitor, logbus=logbus)
    page = w.page("backup")
    page.set_device_busy(False)
    assert not page.read_button.isEnabled() and page.banner.text()


class ShortJobs(QObject):
    """Runs one short worker after another, dropping each the way the pages do."""

    def __init__(self, count):
        super().__init__()
        self.left = count
        self.ended = []  # whether each thread had really ended when on_done ran

    def start(self):
        engine = SimpleNamespace(read_info=lambda: DeviceInfo(mode=DeviceMode.ADB))
        self._worker = InfoWorker(engine, DeviceMode.ADB)
        self._thread = start_in_thread(self._worker, self, self._done)

    @Slot()
    def _done(self):
        self.ended.append(self._thread.isFinished())
        self._worker = self._thread = None
        self.left -= 1
        if self.left:
            self.start()


def test_a_worker_is_dropped_only_after_its_thread_has_ended(qapp):
    jobs = ShortJobs(300)
    jobs.start()
    run_until(lambda: not jobs.left)
    assert all(jobs.ended)


def answer(monkeypatch, page, reply):
    """Replace the page's confirmation dialog; returns the texts it was shown."""
    asked = []
    monkeypatch.setattr(f"sryatool.ui.pages.{page}.confirm",
                        lambda parent, title, text, action: asked.append(text) or reply)
    return asked


@pytest.mark.parametrize("accept", [True, False])
def test_confirm_needs_a_click_on_the_action(qapp, accept):
    from PySide6.QtWidgets import QMessageBox

    from sryatool.ui.confirm import confirm

    def respond():
        box = qapp.activeModalWidget()
        assert isinstance(box, QMessageBox)
        assert box.defaultButton().text() == tr("cancel")
        if accept:
            next(b for b in box.buttons() if b.text() == "go").click()
        else:
            box.close()

    QTimer.singleShot(100, respond)
    assert confirm(None, "title", "text", "go") is accept


def test_pages_that_write_are_locked_while_writing_is(qapp, fake_monitor, logbus):
    mtk = SimpleNamespace(writing_enabled=False)
    w = MainWindow(engines=SimpleNamespace(adb=object(), mtk=mtk),
                   monitor=fake_monitor, logbus=logbus)
    flash = w.page("mtk_flash")
    flash.load_scatter(str(Path(__file__).parent / "fixtures" / "sample_scatter.txt"))
    assert flash.selected_names() and not flash.flash_button.isEnabled()
    assert flash.banner.text() == tr("writing_locked")


PROFILES = Path(__file__).parent.parent / "config" / "maintenance_profiles.json"


class ServiceMtk:
    """An engine whose phone shows up when ``go`` is set."""

    writing_enabled = True

    def __init__(self):
        self.go = threading.Event()
        self.cancelled = False
        self.wiped = []

    def cancel_read(self):
        self.cancelled = True
        self.go.set()

    def list_partitions(self):
        self.go.wait(5)
        if self.cancelled:
            raise ReadCancelled("cancelled")
        return [Partition(name, 0, 1, 0, "", False, None)
                for name in ("cache", "userdata", "metadata")]

    def wipe(self, names, progress_cb):
        self.wiped.append(names)
        progress_cb(names[-1], 100)
        return WipeResult(True, names)


class ServiceTool:
    def __init__(self):
        self.ran = []

    def status(self):
        return "device"

    def run_task(self, task, on_line, on_progress, *value):
        self.ran.append((task.commands, *value))
        on_line("level: 84")
        on_progress(100)
        return TaskResult(True, 1)


@pytest.fixture
def service_window(qapp, fake_monitor, logbus):
    engines = SimpleNamespace(
        adb=ServiceTool(), mtk=ServiceMtk(), fastboot=ServiceTool(), spd=None)
    w = MainWindow(engines=engines, monitor=fake_monitor, logbus=logbus)
    page = w.page("system_maintenance")
    page.load(str(PROFILES))
    return w, page, engines


def test_maintenance_buttons_come_from_the_file_and_follow_the_filter(
        service_window, tmp_path):
    w, page, _engines = service_window
    w.goto("system_maintenance")
    w.show()

    def shown():
        return {key for key, button in page.task_buttons.items() if button.isVisible()}

    mtk = {"mtk_clear_cache", "mtk_fix_logo_hang"}
    assert shown() == mtk | {"fastboot_getvar_all", "fastboot_reboot"}
    page.filters["mtk"].click()
    assert shown() == mtk
    page.filters["all"].click()
    # This build has no SPD engine, so its tasks are not offered.
    assert not page.filters["spd"].isVisible()
    assert not page.task_buttons["spd_clear_cache"].isEnabled()
    assert page.task_buttons["mtk_clear_cache"].isEnabled()
    page.load(str(tmp_path / "missing.json"))
    assert page.task_buttons == {}
    assert tr("profiles_error") in w.page("logs").view.toPlainText()
    w.close()


def test_maintenance_shows_the_detected_mode(service_window):
    w, page, _engines = service_window
    w.handle_event(Connected(DeviceMode.FASTBOOT, 1, 2))
    assert tr("platform_fastboot") in page.detected.text()
    w.handle_event(Disconnected(1, 2))
    assert tr("detected_none") in page.detected.text()


def test_maintenance_erases_only_after_a_yes(service_window, monkeypatch):
    w, page, engines = service_window
    asked = answer(monkeypatch, "task_page", False)
    page.task_buttons["mtk_fix_logo_hang"].click()
    assert "userdata, metadata" in asked[0] and tr("wipe_confirm_data") in asked[0]
    assert not page.busy and engines.mtk.wiped == []

    answer(monkeypatch, "task_page", True)
    page.task_buttons["mtk_fix_logo_hang"].click()
    assert page.busy and page.waiting and not page.task_buttons["fastboot_reboot"].isEnabled()
    assert not w.page("device_info").read_button.isEnabled()
    engines.mtk.go.set()
    run_until(lambda: not page.busy)
    assert engines.mtk.wiped == [["userdata", "metadata"]]
    assert tr("wipe_ok") in page.banner.text()
    assert tr("wipe_ok") in w.page("logs").view.toPlainText()
    assert page.task_buttons["fastboot_reboot"].isEnabled()


def test_maintenance_wait_can_be_cancelled(service_window, monkeypatch):
    _w, page, engines = service_window
    answer(monkeypatch, "task_page", True)
    page.task_buttons["mtk_clear_cache"].click()
    run_until(lambda: not page.cancel_button.isHidden())
    page.cancel_button.click()
    run_until(lambda: not page.busy)
    assert engines.mtk.wiped == [] and page.cancel_button.isHidden()
    assert tr("status_cancelled") in page.banner.text()


def test_maintenance_commands_run_without_a_dialog(service_window):
    w, page, engines = service_window
    page.task_buttons["fastboot_getvar_all"].click()
    run_until(lambda: not page.busy)
    assert engines.fastboot.ran == [((("getvar", "all"),),)]
    log = w.page("logs").view.toPlainText()
    assert "level: 84" in log and tr("task_ok") in log


def test_maintenance_asks_for_a_key_and_stops_without_one(
        service_window, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QInputDialog
    _w, page, engines = service_window
    path = tmp_path / "p.json"
    path.write_text(
        '{"fastboot": [{"id": "k", "label": "L", "description": "D", "platform": "fastboot",'
        ' "action_type": "commands", "commands": ["oem device-info {input}"],'
        ' "requires_input": true}]}', encoding="utf-8")
    page.load(str(path))
    replies = [("KEY", False), ("  KEY ", True)]
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: replies.pop(0))
    page.task_buttons["k"].click()
    assert not page.busy
    page.task_buttons["k"].click()
    run_until(lambda: not page.busy)
    assert engines.fastboot.ran[0][1] == "KEY"


def test_maintenance_erasing_is_locked_while_writing_is(service_window):
    _w, page, engines = service_window
    engines.mtk.writing_enabled = False
    page.load(str(PROFILES))
    assert not page.task_buttons["mtk_clear_cache"].isEnabled()
    assert page.notes["mtk"].text() == tr("writing_locked")
    assert page.task_buttons["fastboot_reboot"].isEnabled()


def test_settings_texts_are_never_squeezed(qapp, fake_engines, fake_monitor, logbus):
    from PySide6.QtWidgets import QLabel

    from sryatool.ui.theme import STYLESHEET
    before = qapp.styleSheet()
    qapp.setStyleSheet(STYLESHEET)
    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus,
                   settings=Settings())
    try:
        w.goto("settings")
        w.show()
        qapp.processEvents()
        for label in w.page("settings").findChildren(QLabel):
            needed = label.heightForWidth(label.width()) if label.wordWrap() else (
                label.sizeHint().height())
            assert label.height() >= needed, label.text()
    finally:
        w.close()
        qapp.setStyleSheet(before)


class ToolAdb(ReadingAdb):
    def __init__(self):
        super().__init__()
        self.ran = []

    def run_task(self, task, on_line, on_progress):
        self.ran.append(task.commands)
        on_line("level: 84")
        on_progress(100)
        return TaskResult(True, 1)


@pytest.fixture
def tools_window(qapp, fake_monitor, logbus):
    adb, mtp = ToolAdb(), SimpleNamespace(read_info=lambda: DeviceInfo(
        mode=DeviceMode.MTP, brand="TECNO", model="TECNO KL4", extra={"usb": "0E8D:201D"}))
    mtk = SimpleNamespace(writing_enabled=False)
    w = MainWindow(engines=SimpleNamespace(adb=adb, mtp=mtp, mtk=mtk, fastboot=ToolAdb()),
                   monitor=fake_monitor, logbus=logbus)
    return w, w.page("device_info"), w.engines


def test_a_read_fills_the_connection_box_and_picks_the_brand(tools_window):
    w, page, _engines = tools_window
    work = w.connection.work
    assert work.currentIndex() == 0  # asks for a phone
    page.read_button.click()
    run_until(lambda: not page.busy)
    assert work.currentIndex() == 1 and "SM-A145P" in work.view.toPlainText()
    page.mtp_button.click()
    run_until(lambda: not page.busy)
    shown = work.view.toPlainText()
    assert "TECNO KL4" in shown and tr("mode_mtp") in shown
    assert "SM-A145P" not in shown  # the last job is replaced, not added to
    assert w.brands["Tecno"].isChecked()
    w.console.clear_button.click()
    assert work.currentIndex() == 0


@pytest.mark.parametrize("button, command", [
    ("reboot_button", ("reboot",)), ("recovery_button", ("reboot", "recovery"))])
def test_a_restart_needs_a_yes_in_the_console(tools_window, button, command):
    w, page, engines = tools_window
    getattr(page, button).click()
    assert not w.console.bar.isHidden() and not page.busy
    w.console.no_button.click()
    assert w.console.bar.isHidden() and not page.busy and engines.adb.ran == []

    getattr(page, button).click()
    w.console.yes_button.click()
    run_until(lambda: not page.busy)
    assert engines.adb.ran == [(command,)]
    assert tr("task_ok") in w.console.view.toPlainText()


def test_a_question_is_withdrawn_when_another_phone_connects(tools_window):
    w, page, engines = tools_window
    page.reboot_button.click()
    w.handle_event(ADB_PHONE)
    assert w.console.bar.isHidden()
    w.console.yes_button.click()
    assert not page.busy and engines.adb.ran == []


def test_a_phone_in_fastboot_is_restarted_by_fastboot(tools_window):
    w, page, engines = tools_window
    w.handle_event(Connected(DeviceMode.FASTBOOT, 1, 2))
    page.reboot_button.click()
    w.console.yes_button.click()
    run_until(lambda: not page.busy)
    assert engines.fastboot.ran == [(("reboot",),)] and engines.adb.ran == []


def test_the_battery_is_read_without_a_question(tools_window):
    w, page, engines = tools_window
    page.battery_button.click()
    run_until(lambda: not page.busy)
    assert engines.adb.ran == [(("shell", "dumpsys", "battery"),)]
    assert "level" in w.connection.work.view.toPlainText()


def test_only_what_works_is_offered(tools_window):
    w, page, _engines = tools_window
    assert w._tabs["mtk_flash"].isHidden()  # writing is locked in this build
    assert not w._tabs["backup"].isHidden() and not page.wait_button.isHidden()
    w.goto("backup")
    w.chips["spd"].click()
    assert w._tabs["backup"].isHidden() and page.wait_button.isHidden()
    assert w.current_page_name() == "device_info"
    w.handle_event(BROM)
    assert w.chips["mtk"].isChecked() and not w._tabs["backup"].isHidden()


def test_the_driver_is_reported_when_a_phone_connects(qapp, fake_engines, fake_monitor, logbus):
    from sryatool.detect.pnp import UsbDevice
    asked = {"drivers": [], "ports": 0}

    def drivers(vid, pid):
        asked["drivers"].append((vid, pid))
        return [UsbDevice("SAMSUNG Mobile USB", "Samsung", "USB", "Samsung", "2.18", True, "x"),
                UsbDevice("", "", "", "", "", False, "04E8:6860")]

    def ports():
        asked["ports"] += 1
        return [UsbDevice("MediaTek USB Port (COM5)", "MTK", "Ports", "MTK", "3.0", True, "0E8D:2000")]

    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus,
                   devices=SimpleNamespace(drivers=drivers, ports=ports))
    w.handle_event(ADB_PHONE)
    run_until(lambda: tr("driver_missing") in w.console.view.toPlainText())
    assert "SAMSUNG Mobile USB" in w.console.view.toPlainText()
    assert asked["drivers"] == [(0x04E8, 0x6860)]
    w.connection.port_button.click()
    run_until(lambda: "COM5" in w.console.view.toPlainText())
    assert asked["ports"] == 1


def test_scan_adb_always_reads_adb_even_with_a_mediatek_phone(tools_window):
    w, page, engines = tools_window
    w.handle_event(BROM)  # a MediaTek phone is on the port
    w.connection.adb_button.click()
    run_until(lambda: not page.busy)
    # Scan ADB used the adb engine, not the MediaTek one.
    assert engines.adb.reads == 1


def test_scan_com_without_windows_reports_the_serial_device(tools_window):
    w, _page, _engines = tools_window  # this window has no `devices`, so no PnP
    w.handle_event(BROM)
    w.connection.port_button.click()
    assert tr("mode_mtk_brom") in w.console.view.toPlainText()


def test_stop_does_not_cut_a_job_that_drives_the_phone(backup_window):
    w, page, mtk = backup_window
    mtk.go.set()
    page.read_button.click()
    run_until(lambda: not page.busy)
    page.backup_button.click()
    w.connection.cancel_button.click()
    assert page.busy and tr("cannot_stop") in w.console.view.toPlainText()
    mtk.go_backup.set()
    run_until(lambda: not page.busy)


def test_import_da_button_registers_a_da(qapp, fake_engines, fake_monitor, logbus, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    source = tmp_path / "src" / "MT6765"
    source.mkdir(parents=True)
    (source / "da.bin").write_bytes(b"MTK_DOWNLOAD_AGENT" + b"\x00" * 16)
    loaders = tmp_path / "loaders"
    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus,
                   settings=Settings())
    page = w.page("settings")
    page.loaders_dir = str(loaders)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        lambda *a, **k: str(tmp_path / "src"))
    page.import_button.click()
    assert page.importing and not page.import_button.isEnabled()
    assert not w.close()  # its thread must end first
    run_until(lambda: not page.importing)
    entries = json.loads(
        (loaders / "compatibility.json").read_text(encoding="utf-8"))["entries"]
    assert any(entry["platform"] == "MT6765" for entry in entries)
    assert "MT6765" in page.import_result.text()


QUICK = Path(__file__).parent.parent / "config" / "quick_tools.json"


class StoppableTool(ServiceTool):
    """Runs until it is stopped, like adb with a phone that does not answer."""

    def __init__(self):
        super().__init__()
        self.stopped = threading.Event()

    def cancel_read(self):
        self.stopped.set()

    def run_task(self, task, on_line, on_progress, *value):
        on_line("started")
        ended = self.stopped.wait(5)
        return TaskResult(False, 0, status="stopped") if ended else TaskResult(True, 1)


@pytest.fixture
def quick_window(qapp, fake_monitor, logbus):
    engines = SimpleNamespace(
        adb=StoppableTool(), mtk=ServiceMtk(), fastboot=ServiceTool(), spd=None)
    w = MainWindow(engines=engines, monitor=fake_monitor, logbus=logbus)
    page = w.page("quick_service")
    page.load(str(QUICK))
    w.goto("quick_service")
    return w, page, engines


def quick_button(page, tab, label):
    page.choose(tab)
    [tool] = [t for t in page.tools if (t.platform, t.label) == (tab, label)]
    return page.tool_buttons[tool.id]


def test_quick_service_has_a_tab_per_platform_with_its_own_buttons(quick_window):
    w, page, _engines = quick_window
    w.show()
    assert list(page.tabs) == ["mtk", "spd", "adb", "fastboot"]
    for tab, button in page.tabs.items():
        button.click()
        shown = {key.split(":")[0] for key, b in page.tool_buttons.items() if b.isVisible()}
        assert shown == {tab}
    assert not quick_button(page, "spd", "Backup NV").isEnabled()  # no engine in this test
    assert page.notes["spd"].text() == tr("spd_no_engine")
    w.close()


def test_quick_service_runs_commands_into_the_live_log(quick_window):
    w, page, engines = quick_window
    quick_button(page, "fastboot", "Read Info").click()
    run_until(lambda: not page.busy)
    assert engines.fastboot.ran == [((("getvar", "all"),),)]
    log = w.page("logs").view.toPlainText()
    assert "level: 84" in log and tr("task_ok") in log


@pytest.mark.parametrize("by_window", [False, True])
def test_quick_service_stops_a_running_task_without_freezing(quick_window, by_window):
    w, page, engines = quick_window
    assert not page.cancel_button.isEnabled()
    ticks = []
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start(10)
    quick_button(page, "adb", "Battery").click()
    run_until(lambda: "started" in w.page("logs").view.toPlainText() and len(ticks) > 3)
    assert page.busy and page.cancel_button.isEnabled()
    assert not w.page("backup").read_button.isEnabled()
    assert not page.reload_button.isEnabled()
    (w.connection.cancel_button if by_window else page.cancel_button).click()
    run_until(lambda: not page.busy)
    timer.stop()
    assert engines.adb.stopped.is_set() and not page.cancel_button.isEnabled()
    assert tr("status_stopped") in page.banner.text()
    assert quick_button(page, "adb", "Battery").isEnabled()


def test_quick_service_erases_only_after_a_yes_and_not_while_locked(quick_window, monkeypatch):
    _w, page, engines = quick_window
    asked = answer(monkeypatch, "task_page", False)
    quick_button(page, "mtk", "Wipe Cache").click()
    assert "cache" in asked[0] and not page.busy

    answer(monkeypatch, "task_page", True)
    engines.mtk.go.set()
    quick_button(page, "mtk", "Wipe Cache").click()
    run_until(lambda: not page.busy)
    assert engines.mtk.wiped == [["cache"]]

    engines.mtk.writing_enabled = False
    page.refresh()
    assert not quick_button(page, "mtk", "Wipe Cache").isEnabled()
    assert quick_button(page, "mtk", "Backup NV").isEnabled()  # reading stays possible
    assert page.notes["mtk"].text() == tr("writing_locked")


def test_quick_service_names_a_bad_button_and_reloads(quick_window, tmp_path):
    w, page, _engines = quick_window
    path = tmp_path / "quick_tools.json"
    good = {"tab": "adb", "label": "A & B", "type": "cmd", "commands": ["reboot"]}
    path.write_text(json.dumps([good, {**good, "label": "Bad", "commands": ["shell sh"]}]),
                    encoding="utf-8")
    page.load(str(path))
    assert [t.label for t in page.tools] == ["A & B"]
    assert "Bad" in page.hint.text() and "Bad" in w.page("logs").view.toPlainText()
    path.write_text(json.dumps([good, {**good, "label": "Second"}]), encoding="utf-8")
    page.reload_button.click()
    assert len(page.tool_buttons) == 2 and page.hint.text() == tr("quick_service_hint")
    path.write_text("{", encoding="utf-8")
    page.reload_button.click()
    assert page.tool_buttons == {} and tr("quick_error") in page.hint.text()


def test_quick_service_input_reaches_the_command(quick_window, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    _w, page, engines = quick_window
    engines.adb = ServiceTool()
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("ro.product.model", True))
    quick_button(page, "adb", "Read Property…").click()
    run_until(lambda: not page.busy)
    assert engines.adb.ran == [((("shell", "getprop", "{input}"),), "ro.product.model")]


def test_spd_files_chosen_in_the_settings_unlock_the_backup(
        qapp, fake_monitor, logbus, tmp_path, monkeypatch):
    from sryatool.engines.spd_backend import SpdDumpBackend
    from sryatool.engines.spd_engine import SpdEngine
    backend = SpdDumpBackend(str(tmp_path / "work"))

    def apply(s):
        backend.set_files(s.spd_dump_file, s.fdl1_file, s.fdl1_addr, s.fdl2_file, s.fdl2_addr)

    engines = SimpleNamespace(adb=object(), mtk=None, fastboot=object(), spd=SpdEngine(backend))
    w = MainWindow(engines=engines, monitor=fake_monitor, logbus=logbus,
                   settings=Settings(), on_settings=apply)
    page, settings = w.page("quick_service"), w.page("settings")
    page.load(str(QUICK))
    button = quick_button(page, "spd", "Backup NV")
    assert not button.isEnabled() and tr("fdl1_file") in page.notes["spd"].text()
    page.files_button.click()
    assert w.current_page_name() == "settings"

    picked = tmp_path / "file.bin"
    picked.write_bytes(b"x")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(picked), ""))
    for row in (settings.spd_dump, settings.fdl1, settings.fdl2):
        row.pick_button.click()
    for field, text in ((settings.fdl1_addr, "0x5500"), (settings.fdl2_addr, "0x9efffe00")):
        field.setText(text)
        field.editingFinished.emit()
    assert button.isEnabled() and page.notes["spd"].text() == ""


def test_files_can_not_be_changed_while_the_phone_is_in_use(quick_window):
    w, page, _engines = quick_window
    settings = w.page("settings")
    quick_button(page, "adb", "Battery").click()
    assert not settings.da.isEnabled() and not settings.fdl1.isEnabled()
    assert settings.language.isEnabled()
    page.cancel_button.click()
    run_until(lambda: not page.busy)
    assert settings.da.isEnabled() and settings.fdl1.isEnabled()
