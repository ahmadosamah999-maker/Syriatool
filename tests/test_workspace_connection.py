"""The Workspace follows the right phone, and never mixes two of them up."""

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")  # skip, rather than break collection, without Qt

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.detect.monitor import Connected, Disconnected
from sryatool.ui import workspace_catalog as cat
from sryatool.ui.workspace import WorkspaceWindow

BROM = Connected(DeviceMode.MTK_BROM, 0x0E8D, 0x0003)
DA = Connected(DeviceMode.MTK_PRELOADER, 0x0E8D, 0x2001)
ADB = Connected(DeviceMode.ADB, 0x04E8, 0x6860)
STICK = Connected(DeviceMode.UNKNOWN, 0x0781, 0x5581, 0, ((0x08, 0x06, 0x50),))


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def w(qapp):
    window = WorkspaceWindow()
    window.asked = []
    window.read_requested.connect(window.asked.append)
    return window


def mtk_info(**extra):
    return DeviceInfo(mode=DeviceMode.MTK_BROM, chipset="MT6769", storage="eMMC 64.0 GiB",
                      extra=extra)


def log(window):
    return window.console.view.toPlainText()


def test_another_usb_device_does_not_close_the_phone(w):
    w.handle_event(BROM)
    w.handle_event(STICK)
    assert w._pages.currentIndex() == 1
    w.handle_event(Disconnected(0x0781, 0x5581))
    assert w._pages.currentIndex() == 1 and w.current_platform() == cat.MTK
    w.handle_event(Disconnected(0x0E8D, 0x0003))
    assert w._pages.currentIndex() == 0 and w.current_platform() is None


def test_nothing_of_the_last_phone_survives_the_next_one(w):
    w.handle_event(BROM)
    w.set_device_info(mtk_info())
    bound = w.current_device()
    w.handle_event(Disconnected(0x0E8D, 0x0003))
    assert w.current_info() is None and w.current_device() == ""
    w.handle_event(BROM)
    assert w.current_info() is None and w.current_device() != bound


def test_the_das_ids_after_a_read_are_the_same_phone(w):
    w.handle_event(BROM)
    info = mtk_info()
    w.set_device_info(info)
    w.handle_events([Disconnected(0x0E8D, 0x0003), DA])
    assert w.current_info() is info and w.asked == [DeviceMode.MTK_BROM]
    w._same_phone_until = 0.0  # much later it may be another phone
    w.handle_events([Disconnected(0x0E8D, 0x2001), BROM])
    assert w.current_info() is None


def test_a_phone_is_read_when_it_connects_unless_switched_off(w):
    w.handle_event(ADB)
    assert w.asked == [DeviceMode.ADB]
    w.handle_event(Disconnected(0x04E8, 0x6860))
    w._auto_box.setChecked(False)
    w.handle_event(ADB)
    assert w.asked == [DeviceMode.ADB]


@pytest.mark.parametrize("mode", [
    DeviceMode.SPD_DOWNLOAD, DeviceMode.QUALCOMM_EDL, DeviceMode.SAMSUNG_DOWNLOAD])
def test_one_shot_download_sessions_are_left_to_the_button(w, mode):
    w.handle_event(Connected(mode, 1, 2))
    assert w._pages.currentIndex() == 1 and w.asked == []


def test_a_read_shows_a_phone_that_usb_did_not_identify(w):
    w.set_device_info(DeviceInfo(mode=DeviceMode.ADB, brand="samsung", model="SM-A145F"))
    assert w._pages.currentIndex() == 1 and w.current_platform() == cat.ADB
    assert w.current_info().model == "SM-A145F"


def test_a_failed_read_says_why_and_a_retry_does_not_repeat_it(w):
    w.handle_event(BROM)
    failed = DeviceInfo(mode=DeviceMode.MTK_BROM,
                        extra={"status": "error", "error": "mtk gpt exited with 1"})
    w.set_device_info(failed)  # the automatic read of a new phone
    w._auto_reading = True
    w.set_device_info(failed)
    assert log(w).count("mtk gpt exited with 1") == 1
    w.set_device_info(failed)  # asked for by hand: always answered
    assert log(w).count("mtk gpt exited with 1") == 2
    assert "ADB" not in log(w) and w.current_info() is None


def test_a_cancelled_wait_is_not_a_read(w):
    w.handle_event(BROM)
    w.set_device_info(DeviceInfo(mode=DeviceMode.MTK_BROM, extra={"status": "cancelled"}))
    assert w.current_info() is None and "license binding" not in log(w)


def test_a_chip_without_a_da_is_shown_with_a_warning(w):
    w.handle_event(BROM)
    w.set_device_info(mtk_info(loader_error="no DA for 0x707"))
    assert w._chip_value.text() == "MT6769"
    assert "DA" in log(w) and "license binding" not in log(w)


def test_start_stays_locked_after_another_operation(w):
    w.handle_event(BROM)
    w._choose_category(cat.SECURITY)
    w._select("factory_reset")
    w.set_operation_busy(True)
    w._confirm_box.setChecked(True)
    assert not w._start_button.isEnabled()
    w._confirm_box.setChecked(False)
    w.set_operation_busy(False)
    assert not w._start_button.isEnabled()  # the ownership is not confirmed


def test_a_change_during_an_operation_is_followed_afterwards(w, qapp):
    w.handle_event(BROM)
    w.set_operation_busy(True)
    w.handle_event(Disconnected(0x0E8D, 0x0003))
    assert w._pages.currentIndex() == 1
    w.set_operation_busy(False)
    qapp.processEvents()
    assert w._pages.currentIndex() == 0


def test_closing_stops_a_wait_but_never_a_running_operation(w, qapp):
    stops = []
    w.stop_requested.connect(lambda: stops.append(True))
    w.show()
    w.set_operation_busy(True)
    assert w.close() is False and stops == []
    w.set_operation_busy(False)
    qapp.processEvents()
    assert w.isVisible()  # refusing once must not close it later
    w.set_operation_busy(True, stoppable=True)
    assert w.close() is False and stops == [True]
    w.set_operation_busy(False)
    qapp.processEvents()
    assert not w.isVisible()


def test_a_device_page_and_the_workspace_take_turns(w):
    class Page(QObject):
        busy_changed = Signal(bool)
        busy = False

        def __init__(self):
            super().__init__()
            self.held = []

        def set_device_busy(self, busy):
            self.held.append(busy)

    page = Page()
    w.share_with(page)
    w.set_operation_busy(True)
    w.set_operation_busy(False)
    assert page.held == [True, False]
    page.busy = True
    page.busy_changed.emit(True)
    assert w.operation_busy() and page.held == [True, False]
    page.busy = False
    page.busy_changed.emit(False)
    assert not w.operation_busy()


def test_a_phone_we_restarted_is_not_caught_in_its_preloader(w):
    w.handle_event(BROM)
    w.expect_restart()
    w.asked.clear()
    w.handle_event(Disconnected(0x0E8D, 0x0003))
    w.handle_event(Connected(DeviceMode.MTK_PRELOADER, 0x0E8D, 0x2000))
    assert w.asked == [] and "Press Read Info" in log(w)


def test_unknown_phone_gets_a_hint_on_the_connect_screen(w):
    w.handle_event(Connected(DeviceMode.UNKNOWN, 0x04E8, 0x6860, 0, ((0x06, 0x01, 0x01),)))
    assert w._pages.currentIndex() == 0 and "04E8:6860" in w._found_label.text()


def test_reboot_worker_reports_an_error(qapp):
    from sryatool.ui.workers import RebootWorker

    def broken(_say):
        raise RuntimeError("boom")

    seen = []
    worker = RebootWorker(SimpleNamespace(reboot_normal=broken))
    worker.finished.connect(seen.append)
    worker.run()
    assert seen == ["boom"]


MTP_EV = Connected(DeviceMode.MTP, 0x0E8D, 0x201D)


def test_a_ptp_phone_connects_and_is_read_once(w):
    w.handle_event(MTP_EV)
    assert w._pages.currentIndex() == 1 and w.current_platform() == cat.MTP
    assert w.asked == [DeviceMode.MTP]  # one read, not a repeat loop
    w.handle_event(MTP_EV)  # same phone, unchanged
    assert w.asked == [DeviceMode.MTP]


def test_mtp_scan_reads_a_phone_usb_never_identified(w):
    scanned = []
    w.mtp_scan.connect(lambda: scanned.append(True))
    w._mtp_button.click()
    assert scanned == [True]
    # The read result alone (no USB event) still opens the work screen.
    w.set_device_info(DeviceInfo(mode=DeviceMode.MTP, brand="TECNO", model="TECNO KL4",
                                 extra={"usb": "0E8D:201D"}))
    assert w._pages.currentIndex() == 1 and w.current_platform() == cat.MTP
    assert w.current_info().model == "TECNO KL4"
    rows = w._rows_box
    texts = [rows.itemAt(i).widget().findChild(type(w._chip_value)) for i in range(rows.count())]
    assert w._model_known is True  # the WPD name is the model; ops are not locked


def test_no_phone_in_mtp_says_how_to_fix_it(w):
    from sryatool.ui.strings import tr
    w.set_device_info(DeviceInfo(mode=DeviceMode.MTP, extra={"status": "mtp_none"}))
    assert w._pages.currentIndex() == 0  # nothing to work on
    assert tr("status_mtp_none").split(".")[0] in log(w)
