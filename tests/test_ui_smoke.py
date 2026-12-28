import os; os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")  # skip, rather than break collection, without Qt

from PySide6.QtCore import QEventLoop, Qt, QObject, QThread, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog

from sryatool.core.flash_worker import FlashParams, FlashWorker
from sryatool.core.logbus import LogBus
from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.detect.monitor import Connected
from sryatool.engines.mtk_engine import FlashResult
from sryatool.scatter.parser import is_protected
from sryatool.ui.main_window import MainWindow
from sryatool.ui.strings import tr
from sryatool.ui.workers import start_in_thread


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
    for page in ["connect", "device_info", "mtk_flash", "logs"]:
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

    # Dead-boot off: greyed out, and even a forced tick is not flashed.
    assert not item.flags() & enabled
    item.setCheckState(Qt.CheckState.Checked)
    assert "preloader" not in page.selected_names()

    page.dead_boot.setChecked(True)
    page.select_all()
    assert not any(is_protected(name) for name in page.selected_names())
    assert item.flags() & enabled
    item.setCheckState(Qt.CheckState.Checked)
    assert "preloader" in page.selected_names()

    page.dead_boot.setChecked(False)
    assert item.checkState() == Qt.CheckState.Unchecked
    assert "preloader" not in page.selected_names()
    assert page.backup.isChecked()


def test_flash_worker_delivers_result_off_the_ui_thread(qapp):
    owner = QObject()
    backend_thread = []

    class Engine:
        def plan_flash(self, partitions, selected, allow_protected):
            return []

        def flash(self, *args):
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
