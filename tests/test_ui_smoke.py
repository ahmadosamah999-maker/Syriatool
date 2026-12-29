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
from sryatool.detect.pnp import UsbDevice
from sryatool.engines.adb_engine import AdbDevice, TaskResult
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
    console = w.console.view.toPlainText()  # the key fields are in the console too
    assert "SM-A145P" in console and tr("brand") in console
    page.mtp_button.click()
    run_until(lambda: not page.busy)
    shown = work.view.toPlainText()
    assert "TECNO KL4" in shown and tr("mode_mtp") in shown
    assert "SM-A145P" not in shown  # the last job is replaced, not added to
    assert w.sections["mediatek"].isChecked() and w.branches["adb"].isChecked()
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


def visible(w, page):
    return {b.text() for b in page._tools if b.isVisibleTo(w)}


def test_every_section_offers_only_its_own_operations(tools_window):
    w, page, _engines = tools_window
    assert w.branches["adb"].isChecked() and w._tabs["backup"].isHidden()
    offered = {}
    for section, branch in w.places():
        w.open_section(section, branch)
        if branch:
            assert offered.setdefault(branch, visible(w, page)) == visible(w, page)
    restarts = {tr("reboot_system"), tr("reboot_recovery")}
    assert offered["adb"] == restarts | {
        tr("read_info"), tr("read_mtp"), tr("battery_info")}
    assert offered["fastboot"] == restarts
    assert offered["mtk"] == {tr("wait_mtk"), tr("reboot_system")}
    assert offered["spd"] == {tr("spd_diag"), tr("spd_read"), tr("reboot_system"),
                              f"{tr('reboot_recovery')} 🔒"}


class ListingAdb(ToolAdb):
    def __init__(self, *answers):
        super().__init__()
        self.answers, self.chosen = list(answers), None

    def devices(self):
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def select(self, serial):
        self.chosen = serial


A12 = AdbDevice("RZ8X", "device", "SM-A125F", "a12nnxx")
A14 = AdbDevice("R58N", "device", "SM-A145F", "a14nnxx")


def listing_window(monitor, logbus, *answers):
    adb = ListingAdb(*answers)
    w = MainWindow(engines=SimpleNamespace(adb=adb, mtk=None), monitor=monitor, logbus=logbus)
    w._retry.setInterval(10)
    return w, adb, w.connection.phone_box


def test_scan_adb_lists_the_phone_in_its_box_and_chooses_it(qapp, fake_monitor, logbus):
    w, adb, box = listing_window(fake_monitor, logbus, [A12])
    assert not box.isEnabled() and box.count() == 0
    w.connection.adb_button.click()
    run_until(lambda: box.count() == 1)
    assert box.currentText() == "SM-A125F[a12nnxx]:RZ8X" and adb.chosen == "RZ8X"
    assert adb.reads == 0  # reading is another button
    w.show()
    qapp.processEvents()
    assert box.fontMetrics().horizontalAdvance(box.currentText()) < box.width() - 40
    assert "RZ8X" not in w.page("logs").view.toPlainText()


def test_the_box_fills_by_itself_once_the_phone_allows_it(qapp, fake_monitor, logbus):
    waiting = AdbDevice("RZ8X", "unauthorized")
    w, adb, box = listing_window(fake_monitor, logbus, [], [waiting], [A12])
    w.handle_event(ADB_PHONE)
    run_until(lambda: box.currentText().startswith("SM-A125F"))
    adb.answers = [[]]
    w.handle_event(Disconnected(ADB_PHONE.vid, ADB_PHONE.pid))
    assert box.count() == 0 and adb.chosen is None


def test_one_of_several_phones_is_never_chosen_by_the_program(qapp, fake_monitor, logbus):
    w, adb, box = listing_window(fake_monitor, logbus, [A12, A14])
    w.connection.adb_button.click()
    run_until(lambda: box.count() == 2)
    assert box.currentIndex() == -1 and adb.chosen is None
    box.setCurrentIndex(1)
    assert adb.chosen == "R58N"
    w.connection.adb_button.click()
    qapp.processEvents()
    run_until(lambda: not w._phones._running)
    assert adb.chosen == "R58N"  # a new scan keeps the choice


@pytest.mark.parametrize("answer, code", [
    ([], "E101"), ([AdbDevice("RZ8X", "unauthorized")], "E103"),
    (FileNotFoundError(2, "No such file or directory", "adb.exe"), "E601")])
def test_a_scan_that_finds_no_usable_phone_says_why(
        qapp, fake_monitor, logbus, answer, code):
    w, _adb, _box = listing_window(fake_monitor, logbus, answer)
    w.connection.adb_button.click()
    run_until(lambda: code in w.console.view.toPlainText())
    w._retry.stop()


def test_the_com_box_follows_the_ports_without_a_click(
        qapp, fake_engines, fake_monitor, logbus):
    here = []
    port = UsbDevice("MediaTek USB Port (COM5)", "MTK", "Ports", "MTK", "3.0", True, "0E8D:2000")
    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus,
                   devices=SimpleNamespace(drivers=lambda vid, pid: here, ports=lambda: here))
    box = w.connection.port_box
    here.append(port)
    w.handle_event(Connected(DeviceMode.MTK_PRELOADER, 0x0E8D, 0x2000))
    run_until(lambda: box.currentText() == "MediaTek USB Port (COM5)")
    here.clear()
    w.handle_event(Disconnected(0x0E8D, 0x2000))
    run_until(lambda: box.count() == 0)
    assert not box.isEnabled()


def test_no_section_has_a_gap_above_its_buttons(qapp, tools_window):
    w, page, _engines = tools_window
    w.show()
    for section, branch in w.places():
        if branch is None:
            continue
        w.open_section(section, branch)
        qapp.processEvents()
        first = next(b for b in page._tools if b.isVisible())
        assert first.y() <= 2, section
        assert page.height() <= page.sizeHint().height() + 2, section
    w.close()


def test_connecting_a_phone_opens_its_section(tools_window):
    w, _page, _engines = tools_window
    w.branches["mtk"].click()
    assert not w._tabs["backup"].isHidden()
    w.goto("backup")
    w.sections["spd"].click()
    assert w._tabs["backup"].isHidden() and w.current_page_name() == "service"
    for event, section in ((BROM, "mtk"), (ADB_PHONE, "adb"),
                           (Connected(DeviceMode.FASTBOOT, 1, 2), "fastboot"),
                           (Connected(DeviceMode.MTP, 1, 3), "adb")):
        w.handle_event(event)
        assert w.branches[section].isChecked()
    w.handle_event(Connected(DeviceMode.UNKNOWN, 5, 6))  # says nothing about the state
    assert w.branches["adb"].isChecked()


def test_logs_and_settings_open_from_the_header_and_back(tools_window):
    w, _page, _engines = tools_window
    w._tabs["settings"].click()
    assert w.current_page_name() == "settings" and w._tabs["settings"].isChecked()
    w.branches["adb"].click()
    assert w.current_page_name() == "service" and not w._tabs["settings"].isChecked()


def test_a_connected_phone_without_adb_is_told_what_to_turn_on(tools_window):
    w, page, engines = tools_window
    engines.adb.statuses = ["none"]
    w.handle_event(Connected(DeviceMode.UNKNOWN, 0x2A45, 0x0001))
    page.read_button.click()
    run_until(lambda: not page.busy)
    console = w.console.view.toPlainText()
    assert "E102" in console and "ERROR" in console
    assert "\n" not in w.statusBar().currentMessage()


def driver_window(engines, monitor, logbus, drivers, monkeypatch):
    monkeypatch.setattr("sryatool.ui.main_window.time.sleep", lambda seconds: None)
    return MainWindow(engines=engines, monitor=monitor, logbus=logbus,
                      devices=SimpleNamespace(drivers=drivers, ports=lambda: [UsbDevice(
                          "MediaTek USB Port (COM5)", "MTK", "Ports", "MTK", "3.0", True,
                          "0E8D:2000")]))


GOOD = UsbDevice("SAMSUNG Mobile USB", "Samsung", "USB", "Samsung", "2.18", True, "04E8:6860")
BAD = UsbDevice("", "", "", "", "", False, "04E8:6860")


def test_the_driver_is_reported_once_windows_has_started_it(
        qapp, fake_engines, fake_monitor, logbus, monkeypatch):
    answers = [[], [BAD], [GOOD]]
    w = driver_window(fake_engines, fake_monitor, logbus,
                      lambda vid, pid: answers.pop(0), monkeypatch)
    w.handle_event(ADB_PHONE)
    run_until(lambda: "SAMSUNG Mobile USB" in w.console.view.toPlainText())
    assert "E108" not in w.console.view.toPlainText()
    w.connection.port_button.click()
    run_until(lambda: "COM5" in w.console.view.toPlainText())


def test_a_missing_driver_is_an_error_that_names_the_one_to_install(
        qapp, fake_engines, fake_monitor, logbus, monkeypatch):
    w = driver_window(fake_engines, fake_monitor, logbus, lambda vid, pid: [BAD], monkeypatch)
    w.handle_event(ADB_PHONE)
    run_until(lambda: "E108" in w.console.view.toPlainText())
    assert tr("fix_driver_samsung") in w.console.view.toPlainText().replace("\u2068", "")\
        .replace("\u2069", "")


def test_a_failed_driver_check_never_shows_its_command(
        qapp, fake_engines, fake_monitor, logbus, monkeypatch):
    def broken(vid, pid):
        raise TimeoutError("Command '['powershell', '-NoProfile']' timed out")

    w = driver_window(fake_engines, fake_monitor, logbus, broken, monkeypatch)
    w.handle_event(ADB_PHONE)
    run_until(lambda: "E111" in w.console.view.toPlainText())
    shown = (w.console.view.toPlainText() + w.statusBar().currentMessage()
             + w.page("logs").view.toPlainText())
    assert "powershell" not in shown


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
    w.goto("service")
    return w, page, engines


def quick_button(page, tab, label):
    page.choose(tab)
    [tool] = [t for t in page.tools if (t.platform, t.label) == (tab, label)]
    return page.tool_buttons[tool.id]


def test_quick_service_has_a_tab_per_platform_with_its_own_buttons(quick_window):
    w, page, _engines = quick_window
    w.show()
    for section, tab in w.places():
        if tab is None:
            continue
        w.open_section(section, tab)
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
    quick_button(page, "adb", "Storage").click()
    run_until(lambda: "started" in w.page("logs").view.toPlainText() and len(ticks) > 3)
    assert page.busy and page.cancel_button.isEnabled()
    assert not w.page("backup").read_button.isEnabled()
    assert not page.reload_button.isEnabled()
    (w.connection.cancel_button if by_window else page.cancel_button).click()
    run_until(lambda: not page.busy)
    timer.stop()
    assert engines.adb.stopped.is_set() and not page.cancel_button.isEnabled()
    assert tr("status_stopped") in page.banner.text()
    assert quick_button(page, "adb", "Storage").isEnabled()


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
    assert quick_button(page, "mtk", "Wipe Cache").isHidden()  # only what works is offered
    assert quick_button(page, "mtk", "Backup NV").isEnabled()  # reading stays possible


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
    assert len(page.tool_buttons) == 2 and page.hint.isHidden()
    path.write_text("{", encoding="utf-8")
    page.reload_button.click()
    assert page.tool_buttons == {} and tr("quick_error") in page.hint.text()


def test_quick_service_input_reaches_the_command(quick_window, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    _w, page, engines = quick_window
    engines.adb = ServiceTool()
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("ro.product.model", True))
    quick_button(page, "adb", "Read Property").click()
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
    quick_button(page, "adb", "Storage").click()
    assert not settings.da.isEnabled() and not settings.fdl1.isEnabled()
    assert settings.language.isEnabled()
    page.cancel_button.click()
    run_until(lambda: not page.busy)
    assert settings.da.isEnabled() and settings.fdl1.isEnabled()


class WaAdb:
    """Fake adb for the WhatsApp page: records the commands and the allow-list used."""

    def __init__(self):
        self.ran = []
        self.allows = []

    def status(self):
        return "device"

    def run_task(self, task, on_line, on_progress, *, allow=None):
        self.ran.append(task.commands)
        self.allows.append(allow)
        for command in task.commands:          # the page must pass the WhatsApp list
            assert allow is not None and allow(command), command
        on_line("    versionName=2.24.6.78")
        on_progress(100)
        return TaskResult(True, 1)


def _wa_window(fake_monitor, logbus, mtk=None):
    adb = WaAdb()
    w = MainWindow(engines=SimpleNamespace(adb=adb, mtk=mtk, fastboot=object()),
                   monitor=fake_monitor, logbus=logbus)
    return w, adb


def test_whatsapp_is_a_section_of_its_own_and_a_phone_does_not_close_it(
        qapp, fake_monitor, logbus):
    w, _adb = _wa_window(fake_monitor, logbus)
    try:
        w.sections["whatsapp"].click()
        assert w.current_page_name() == "whatsapp" and w.branch_row.isHidden()
        w._phones = None
        w.handle_event(ADB_PHONE)
        assert w.current_page_name() == "whatsapp" and w.sections["whatsapp"].isChecked()
        w.handle_event(BROM)
        assert w.current_page_name() == "service" and w.branches["mtk"].isChecked()
    finally:
        w.close()


def test_whatsapp_uninstall_keep_runs_the_right_command(qapp, fake_monitor, logbus):
    w, adb = _wa_window(fake_monitor, logbus)
    try:
        w.goto("whatsapp")
        assert w.current_page_name() == "whatsapp"
        page = w.page("whatsapp")
        page.keep_button.click()            # keep-data uninstall asks no dialog
        run_until(lambda: not page.busy)
        assert adb.ran[-1] == (("shell", "pm", "uninstall", "-k", "com.whatsapp"),)
    finally:
        w.close()


def test_whatsapp_install_uses_the_chosen_apk(qapp, fake_monitor, logbus, monkeypatch):
    from sryatool.ui.pages import whatsapp as wa_page
    w, adb = _wa_window(fake_monitor, logbus)
    try:
        w.goto("whatsapp")
        page = w.page("whatsapp")
        monkeypatch.setattr(wa_page.QFileDialog, "getOpenFileName",
                            staticmethod(lambda *a, **k: ("/tmp/WhatsApp.apk", "")))
        page.install_button.click()
        run_until(lambda: not page.busy)
        assert adb.ran[-1] == (("install", "-r", "-d", "/tmp/WhatsApp.apk"),)
    finally:
        w.close()


def test_whatsapp_install_rejects_a_non_apk(qapp, fake_monitor, logbus, monkeypatch):
    from sryatool.ui.pages import whatsapp as wa_page
    w, adb = _wa_window(fake_monitor, logbus)
    try:
        w.goto("whatsapp")
        page = w.page("whatsapp")
        monkeypatch.setattr(wa_page.QFileDialog, "getOpenFileName",
                            staticmethod(lambda *a, **k: ("/tmp/notes.txt", "")))
        page.install_button.click()
        qapp.processEvents()
        assert adb.ran == []                 # nothing ran; the file was refused
    finally:
        w.close()


def test_whatsapp_read_shows_the_version(qapp, fake_monitor, logbus):
    w, _adb = _wa_window(fake_monitor, logbus)
    try:
        w.goto("whatsapp")
        page = w.page("whatsapp")
        page.read_button.click()
        run_until(lambda: not page.busy)
        assert "2.24.6.78" in page.details.text()
    finally:
        w.close()


def test_whatsapp_full_uninstall_needs_confirmation(qapp, fake_monitor, logbus, monkeypatch):
    from sryatool.ui.pages import whatsapp as wa_page
    w, adb = _wa_window(fake_monitor, logbus)
    try:
        w.goto("whatsapp")
        page = w.page("whatsapp")
        monkeypatch.setattr(wa_page, "confirm", lambda *a, **k: False)   # technician says no
        page.full_button.click()
        qapp.processEvents()
        assert adb.ran == []
        monkeypatch.setattr(wa_page, "confirm", lambda *a, **k: True)    # technician agrees
        page.full_button.click()
        run_until(lambda: not page.busy)
        assert adb.ran[-1] == (("uninstall", "com.whatsapp"),)
    finally:
        w.close()


class BlockingWaAdb(WaAdb):
    """Like WaAdb, but its command blocks until cancel_read, so Stop can cut it."""

    def __init__(self):
        super().__init__()
        self.go = threading.Event()
        self.stopped = threading.Event()

    def cancel_read(self):
        self.stopped.set()
        self.go.set()

    def run_task(self, task, on_line, on_progress, *, allow=None):
        self.ran.append(task.commands)
        self.allows.append(allow)
        self.go.wait(5)
        if self.stopped.is_set():
            return TaskResult(False, 0, status="stopped")
        on_progress(100)
        return TaskResult(True, 1)


def test_window_stop_cuts_a_running_whatsapp_command(qapp, fake_monitor, logbus):
    adb = BlockingWaAdb()
    w = MainWindow(engines=SimpleNamespace(adb=adb, mtk=None, fastboot=object()),
                   monitor=fake_monitor, logbus=logbus)
    try:
        w.goto("whatsapp")
        page = w.page("whatsapp")
        page.keep_button.click()                      # keep-data uninstall: no dialog
        run_until(lambda: page.busy and page.waiting)
        assert w.connection.cancel_button.isEnabled()  # Stop is offered while it runs
        w.connection.cancel_button.click()
        run_until(lambda: not page.busy)
        assert adb.stopped.is_set() and not page.waiting
    finally:
        w.close()


def test_the_waiting_bar_runs_only_while_an_operation_does(
        qapp, fake_engines, fake_monitor, logbus):
    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus)
    assert not w._countdown.running
    w._on_busy(True)                       # an operation started
    assert w._countdown.running and w.connection.progress.value() == 0
    w._on_busy(False)                      # it ended
    assert not w._countdown.running


def test_a_mediatek_com_port_is_announced_once_when_it_appears(
        qapp, fake_engines, fake_monitor, logbus):
    from sryatool.detect.pnp import UsbDevice
    w = MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus)
    port = UsbDevice("MediaTek USB Port (COM5)", "MediaTek", "Ports", "", "", True, "0E8D:2000")
    w._on_ports([port])
    console = w.console.view.toPlainText()
    assert tr("port_detected") in console and "COM5" in console
    w._on_ports([port])                       # the same poll again: no repeat
    assert w.console.view.toPlainText().count(tr("port_detected")) == 1


# --- sections and branches ---------------------------------------------------


def test_the_top_row_is_the_agreed_one(tools_window):
    w, _page, _engines = tools_window
    assert [b.text() for b in w.sections.values()] == [
        "Samsung", "MediaTek", "SPD", "Services", "WhatsApp"]
    for section, shown in (("samsung", True), ("mediatek", True), ("spd", False),
                           ("services", False), ("whatsapp", False)):
        w.sections[section].click()
        assert w.branch_row.isHidden() is not shown, section


def test_a_phone_opens_its_section_but_leaves_the_settings_alone(tools_window):
    w, _page, _engines = tools_window
    w.handle_event(ADB_PHONE)
    assert w.sections["samsung"].isChecked() and w.branches["adb"].isChecked()
    w.goto("settings")
    w.handle_event(Connected(DeviceMode.SPD_DOWNLOAD, 0x1782, 0x4D00))
    assert w.sections["spd"].isChecked() and w.current_page_name() == "settings"
    w.sections["spd"].click()
    assert w.current_page_name() == "service"


def test_the_brand_can_be_changed_by_hand_and_keeps_the_branch(tools_window):
    w, _page, _engines = tools_window
    w.handle_event(BROM)
    assert w.sections["samsung"].isChecked() and w.branches["mtk"].isChecked()
    w.sections["mediatek"].click()
    assert w.branches["mtk"].isChecked() and w.current_page_name() == "service"


def test_flashing_is_shown_with_a_lock_until_writing_is_enabled(tools_window):
    w, _page, engines = tools_window
    engines.fastboot.writing_enabled = False
    w.open_section("samsung", "mtk")
    assert not w._tabs["mtk_flash"].isHidden() and "🔒" in w._tabs["mtk_flash"].text()
    assert w._tabs["fastboot_flash"].isHidden()
    w.open_section("samsung", "fastboot")
    assert w._tabs["mtk_flash"].isHidden() and "🔒" in w._tabs["fastboot_flash"].text()
    engines.fastboot.writing_enabled = True
    w.open_section("samsung", "fastboot")
    assert "🔒" not in w._tabs["fastboot_flash"].text()


def test_every_page_belongs_to_its_branch(tools_window):
    w, _page, _engines = tools_window
    w.goto("fastboot_flash")
    assert w.branches["fastboot"].isChecked() and w._tabs["fastboot_flash"].isChecked()
    w.goto("backup")
    assert w.branches["mtk"].isChecked()
    w.branches["adb"].click()
    assert w.current_page_name() == "service" and w._tabs["service"].isHidden()
    w.sections["services"].click()
    assert w.current_page_name() == "services"


class SpdPhone:
    recovery_enabled = False

    def __init__(self):
        self.go, self.did, self.files = threading.Event(), [], ""

    def backup_problem(self):
        return self.files

    def diag_problem(self):
        return ""

    def _wait(self, stopped):
        while not self.go.wait(0.02):
            if stopped():
                raise ReadCancelled("stopped")

    def read_info(self, stopped):
        try:
            self._wait(stopped)
        except ReadCancelled:
            return DeviceInfo(DeviceMode.SPD_DOWNLOAD, extra={"status": "cancelled"})
        return DeviceInfo(DeviceMode.SPD_DOWNLOAD, storage="eMMC 29.1 GB",
                          extra={"boot_rom": "SPRD3", "part_count": 40, "part_names": "boot"})

    def connect_diag(self, stopped):
        self.did.append("diag")
        return DeviceInfo(DeviceMode.SPD_DOWNLOAD, extra={"boot_rom": "SPRD3"})

    def restart(self, recovery, stopped):
        self._wait(stopped)
        self.did.append(("restart", recovery))


@pytest.fixture
def spd_window(qapp, fake_monitor, logbus):
    spd = SpdPhone()
    adb = ToolAdb()
    w = MainWindow(engines=SimpleNamespace(adb=adb, mtk=None, fastboot=ToolAdb(), spd=spd),
                   monitor=fake_monitor, logbus=logbus)
    w.open_section("spd")
    return w, w.page("device_info"), spd, adb


def test_spd_information_is_read_and_can_be_saved(spd_window):
    w, page, spd, _adb = spd_window
    page.spd_button.click()
    assert page.busy and page.waiting and not page.reboot_button.isEnabled()
    # The phone it waits for shows up, which must not discard what it tells.
    w.handle_event(Connected(DeviceMode.SPD_DOWNLOAD, 0x1782, 0x4D00))
    spd.go.set()
    run_until(lambda: not page.busy)
    assert "SPRD3" in w.connection.work.view.toPlainText()
    assert "29.1" in page.details.text() and page.save_button.isEnabled()
    assert w.sections["spd"].isChecked()


def test_waiting_for_an_spd_phone_stops_with_the_stop_button(spd_window):
    w, page, _spd, _adb = spd_window
    page.spd_button.click()
    w.connection.cancel_button.click()
    run_until(lambda: not page.busy)
    assert page.details.text() == tr("status_cancelled")


def test_restarting_an_spd_phone_uses_the_spd_engine_only(spd_window):
    w, page, spd, adb = spd_window
    page.reboot_button.click()
    w.console.yes_button.click()
    assert page.busy and page.waiting
    spd.go.set()
    run_until(lambda: not page.busy)
    assert spd.did == [("restart", False)] and adb.ran == []
    assert tr("task_ok") in w.console.view.toPlainText()


def test_diag_mode_works_without_fdl_files_and_the_rest_waits_for_them(spd_window):
    w, page, spd, _adb = spd_window
    spd.files = tr("spd_pick_first")
    page.refresh()
    assert not page.spd_button.isEnabled() and not page.reboot_button.isEnabled()
    assert page.diag_button.isEnabled() and not page.recovery_button.isEnabled()
    assert page.spd_button.toolTip() == spd.files
    page.diag_button.click()
    run_until(lambda: not page.busy)
    assert spd.did == ["diag"]
    assert tr("spd_diag_done") in w.connection.work.view.toPlainText()


def test_a_question_asked_in_one_section_never_acts_in_another(spd_window):
    w, page, spd, adb = spd_window
    page.reboot_button.click()
    w.open_section("samsung", "adb")
    w.console.yes_button.click()
    assert not page.busy and spd.did == [] and adb.ran == []


def test_a_mediatek_phone_is_restarted_by_its_own_engine(qapp, fake_monitor, logbus):
    done, adb = [], ToolAdb()
    mtk = SimpleNamespace(writing_enabled=False, restart=lambda: done.append(1),
                          cancel_read=lambda: None)
    w = MainWindow(engines=SimpleNamespace(adb=adb, mtk=mtk, fastboot=ToolAdb()),
                   monitor=fake_monitor, logbus=logbus)
    w.open_section("mediatek", "mtk")
    page = w.page("device_info")
    page.reboot_button.click()
    w.console.yes_button.click()
    run_until(lambda: not page.busy)
    assert done == [1] and adb.ran == []
    assert tr("mtk_restarted") in w.connection.work.view.toPlainText()


def test_a_report_can_be_printed(tools_window, monkeypatch):
    _w, page, _engines = tools_window
    printed = []
    monkeypatch.setattr("sryatool.ui.pages.device_info.print_text",
                        lambda parent, title, text: printed.append(text))
    assert not page.print_button.isEnabled()
    page.read_button.click()
    run_until(lambda: not page.busy)
    page.print_button.click()
    assert "SM-A145P" in printed[0]


class FlashingTool(ServiceTool):
    writing_enabled = True

    def __init__(self):
        super().__init__()
        self.flashed, self.go = [], threading.Event()

    def flash(self, partition, path, on_line):
        self.go.wait(5)
        self.flashed.append((partition, path))
        return TaskResult(True, 1)


def test_a_fastboot_image_is_flashed_only_after_a_yes(
        qapp, fake_monitor, logbus, tmp_path, monkeypatch):
    tool = FlashingTool()
    w = MainWindow(engines=SimpleNamespace(adb=object(), mtk=None, fastboot=tool),
                   monitor=fake_monitor, logbus=logbus)
    w.goto("fastboot_flash")
    page = w.page("fastboot_flash")
    assert not page.flash_button.isEnabled()  # nothing chosen
    image = str(tmp_path / "boot.img")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (image, ""))
    page.pick_button.click()
    asked = answer(monkeypatch, "fastboot_flash", False)
    page.flash_button.click()
    assert "boot.img" in asked[0] and not page.busy

    answer(monkeypatch, "fastboot_flash", True)
    page.flash_button.click()
    assert page.busy and not page.waiting and not w.page("backup").read_button.isEnabled()
    w.connection.cancel_button.click()  # a write is never cut
    assert page.busy and tr("cannot_stop") in w.console.view.toPlainText()
    tool.go.set()
    run_until(lambda: not page.busy)
    assert tool.flashed == [("boot", image)] and tr("task_ok") in page.banner.text()


def test_the_fastboot_flash_page_is_locked_while_writing_is(
        qapp, fake_monitor, logbus):
    tool = FlashingTool()
    tool.writing_enabled = False
    w = MainWindow(engines=SimpleNamespace(adb=object(), mtk=None, fastboot=tool),
                   monitor=fake_monitor, logbus=logbus)
    page = w.page("fastboot_flash")
    page.set_image("/tmp/boot.img")
    assert not page.flash_button.isEnabled() and page.banner.text() == tr("writing_locked")
    page.start_flash()
    assert not page.busy


def test_the_chips_can_be_searched_and_nothing_there_drives_a_phone(tools_window):
    from PySide6.QtWidgets import QPushButton
    w, _page, _engines = tools_window
    page = w.page("services")
    assert page.findChildren(QPushButton) == []

    def shown():
        return [page.table.item(row, 1).text() for row in range(page.table.rowCount())
                if not page.table.isRowHidden(row)]

    everything = len(shown())
    page.search.setText("6765")
    assert len(shown()) == 1 and "MT6765" in shown()[0]
    page.search.setText("t606")
    assert len(shown()) == 1 and "T606" in shown()[0]
    page.search.setText("")
    assert len(shown()) == everything > 50


# --- program updates (Settings) ---------------------------------------------


def _settings_window(fake_engines, fake_monitor, logbus):
    return MainWindow(engines=fake_engines, monitor=fake_monitor, logbus=logbus,
                      settings=Settings())


def test_checking_for_updates_offers_the_download(
        qapp, fake_engines, fake_monitor, logbus, monkeypatch):
    from sryatool.core.updates import UpdateInfo
    w = _settings_window(fake_engines, fake_monitor, logbus)
    page = w.page("settings")
    assert page.download_button.isHidden()
    monkeypatch.setattr("sryatool.ui.pages.settings.check_latest",
                        lambda current: UpdateInfo("available", current, "0.2.0", "https://x/r"))
    page.check_button.click()
    assert not page.check_button.isEnabled()  # locked while it asks
    run_until(lambda: page.check_button.isEnabled())
    assert "0.2.0" in page.update_label.text() and not page.download_button.isHidden()
    opened = []
    monkeypatch.setattr("sryatool.ui.pages.settings.QDesktopServices.openUrl",
                        lambda url: opened.append(url.toString()))
    page.download_button.click()
    assert opened == ["https://x/r"]


@pytest.mark.parametrize("status, key", [
    ("current", "update_current"), ("no_release", "update_none"),
    ("offline", "update_offline"), ("error", "update_error")])
def test_an_update_check_without_a_newer_version_hides_the_download(
        qapp, fake_engines, fake_monitor, logbus, monkeypatch, status, key):
    from sryatool.core.updates import UpdateInfo
    w = _settings_window(fake_engines, fake_monitor, logbus)
    page = w.page("settings")
    monkeypatch.setattr("sryatool.ui.pages.settings.check_latest",
                        lambda current: UpdateInfo(status, current, "0.1.0"))
    page.check_button.click()
    run_until(lambda: page.check_button.isEnabled())
    assert page.download_button.isHidden()
    assert page.update_label.text() == tr(key)


# --- chip coverage (Services) -----------------------------------------------


def _loaders(tmp_path, *platforms, with_file=True):
    import json
    for platform in platforms:
        if with_file:
            (tmp_path / platform).mkdir(exist_ok=True)
            (tmp_path / platform / "DA.bin").write_bytes(b"MTK_DOWNLOAD_AGENT" + b"\0" * 8)
    (tmp_path / "compatibility.json").write_text(json.dumps({"entries": [
        {"platform": p, "da": f"{p}/DA.bin"} for p in platforms]}), encoding="utf-8")
    return str(tmp_path)


def _mark(page, chip_substring):
    """The coverage cell of the first chip whose names contain ``chip_substring``."""
    for row in range(page.table.rowCount()):
        if chip_substring in page.table.item(row, 1).text():
            return page.table.item(row, 3).text()
    raise AssertionError(f"no chip row for {chip_substring}")


def test_services_shows_which_chips_have_a_da(tools_window, tmp_path):
    w, _page, _engines = tools_window
    page = w.page("services")
    page.loaders_dir = _loaders(tmp_path, "MT6765")  # one chip covered
    page.refresh()
    assert "\u2713" in _mark(page, "MT6765")   # has a DA
    assert "\u2717" in _mark(page, "MT6768")   # another chip, no DA
    assert _mark(page, "SC9863A") == tr("chips_via_settings")  # SPD: set in the settings
    assert " 1 " in f" {page.summary.text()} "  # one MediaTek chip covered


def test_a_da_listed_but_missing_from_disk_does_not_count(tools_window, tmp_path):
    w, _page, _engines = tools_window
    page = w.page("services")
    page.loaders_dir = _loaders(tmp_path, "MT6765", with_file=False)
    page.refresh()
    assert "\u2717" in _mark(page, "MT6765")


def test_without_a_loaders_folder_coverage_is_unknown_not_a_crash(tools_window):
    w, _page, _engines = tools_window
    page = w.page("services")
    page.loaders_dir = ""
    page.refresh()
    assert page.summary.text() == tr("chips_no_dir")
    assert _mark(page, "MT6765") == "\u2014"
