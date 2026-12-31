"""UI smoke tests for the additive Workspace window."""

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")  # skip, rather than break collection, without Qt

from PySide6.QtWidgets import QApplication

from sryatool.detect.monitor import Connected
from sryatool.core.types import DeviceMode
from sryatool.ui import workspace_catalog as cat
from sryatool.ui.workspace import WorkspaceWindow


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def test_starts_on_connect_screen(qapp):
    w = WorkspaceWindow()
    assert w._pages.currentIndex() == 0  # "Connect a phone"


def test_detects_and_shows_workspace(qapp):
    w = WorkspaceWindow()
    w.handle_event(Connected(DeviceMode.MTK_BROM, 0x0E8D, 0x0003))
    assert w._pages.currentIndex() == 1
    assert w._platform == cat.MTK
    assert w._model_known is False  # BROM reads the chipset, not the model
    # Every category tab the platform supports is present.
    assert set(w._tab_buttons) == set(cat.categories_for(cat.MTK))


def test_security_tab_has_frp_button(qapp):
    w = WorkspaceWindow()
    w.handle_event(Connected(DeviceMode.MTK_BROM, 0x0E8D, 0x0003))
    w._choose_category(cat.SECURITY)
    assert "remove_frp" in w._op_buttons
    assert "factory_reset" in w._op_buttons


def test_model_gating_disables_then_enables(qapp):
    w = WorkspaceWindow()
    w.handle_event(Connected(DeviceMode.MTK_BROM, 0x0E8D, 0x0003))
    w._choose_category(cat.FLASH)
    assert w._op_buttons["flash_firmware"].isEnabled() is False
    w._confirm_model()
    assert w._op_buttons["flash_firmware"].isEnabled() is True


def test_confirmation_gate_blocks_start(qapp):
    w = WorkspaceWindow()
    w.handle_event(Connected(DeviceMode.MTK_BROM, 0x0E8D, 0x0003))
    w._choose_category(cat.SECURITY)
    w._select("factory_reset")
    assert w._start_button.isEnabled() is False  # ownership not confirmed yet
    w._confirm_box.setChecked(True)
    assert w._start_button.isEnabled() is True


def test_run_signal_fires(qapp):
    w = WorkspaceWindow()
    w.handle_event(Connected(DeviceMode.ADB, 0x04E8, 0x6860))
    assert w._platform == cat.ADB
    assert w._model_known is True  # ADB exposes the exact model
    seen = []
    w.run_operation.connect(seen.append)
    w._choose_category(cat.INFO)
    w._select("read_info")
    w._start()
    assert seen == ["read_info"]


class _FakeRunner:
    """Stands in for WorkspaceRunner with a couple of profiles."""

    def __init__(self, profiles):
        self._profiles = profiles

    def profiles_for(self, platform):
        return [p for p in self._profiles if p.platform == platform]

    def needs_confirmation(self, profile):
        return profile.action_type == "erase"

    def by_id(self, pid):
        return next((p for p in self._profiles if p.id == pid), None)


def test_security_uses_real_profiles_when_runner_present(qapp):
    profiles = [
        SimpleNamespace(id="mtk_erase_frp", label="Reset FRP", description="erases frp",
                        action_type="erase", platform="mtk"),
        SimpleNamespace(id="mtk_lock_bootloader", label="Relock Bootloader",
                        description="locks", action_type="commands", platform="mtk"),
    ]
    w = WorkspaceWindow(runner=_FakeRunner(profiles))
    w.handle_event(Connected(DeviceMode.MTK_BROM, 0x0E8D, 0x0003))
    w._choose_category(cat.SECURITY)
    # The Security buttons are the real profile ids, not generic catalogue keys.
    assert "mtk_erase_frp" in w._op_buttons
    assert "remove_frp" not in w._op_buttons
    # The erase profile is confirm-gated: Start is blocked until ownership is ticked.
    w._select("mtk_erase_frp")
    assert w._start_button.isEnabled() is False
    w._confirm_box.setChecked(True)
    assert w._start_button.isEnabled() is True
    seen = []
    w.run_operation.connect(seen.append)
    w._start()
    assert seen == ["mtk_erase_frp"]  # the real profile id is dispatched


def test_device_binding_strengthens_on_read(qapp):
    from sryatool.core.licensing import device_fingerprint_for
    w = WorkspaceWindow()
    w.handle_event(Connected(DeviceMode.MTK_BROM, 0x0E8D, 0x0003))
    coarse = w.current_device()
    assert coarse and len(coarse) == 32   # coarse binding from the connection
    assert w._model_known is False
    info = SimpleNamespace(imei="350000000000009", model="Redmi 9A",
                           chipset="MT6765", storage="eMMC", extra={})
    w.set_device_info(info)
    assert w.current_device() == device_fingerprint_for(cat.MTK, info)
    assert w.current_device() != coarse   # bound to this exact phone now
    assert w._model_known is True          # a real model also unlocks model-gated ops


def test_operation_busy_blocks_a_second_start(qapp):
    w = WorkspaceWindow()
    w.handle_event(Connected(DeviceMode.MTK_BROM, 0x0E8D, 0x0003))
    w._op_key = "read_info"
    seen = []
    w.run_operation.connect(seen.append)
    w.set_operation_busy(True)
    assert w.operation_busy() is True
    w._start()                 # must be refused while an operation is running
    assert seen == []
    w.set_operation_busy(False)
    assert w.operation_busy() is False


def test_driver_install_worker_reports_and_always_finishes(qapp, monkeypatch):
    from sryatool.core.drivers import DriverInstallResult
    from sryatool.ui import workers

    lines, results = [], []

    def run_with(fake):
        monkeypatch.setattr(workers, "install_all_drivers", fake)
        worker = workers.DriverInstallWorker("folder")
        worker.report.connect(lambda text, level: lines.append((text, level)))
        worker.finished.connect(results.append)
        worker.run()

    run_with(lambda _folder: DriverInstallResult(True, installed=["UsbDk.msi"]))
    assert results[-1].ok and lines[0][1] == "OK" and "UsbDk.msi" in lines[0][0]

    def broken(_folder):
        raise RuntimeError("boom")

    run_with(broken)
    assert not results[-1].ok and results[-1].failed == ["boom"]
    assert lines[-1][1] == "WARN"


def test_connect_screen_button_asks_for_the_driver_install(qapp):
    w = WorkspaceWindow()
    asked = []
    w.install_drivers.connect(lambda: asked.append(True))
    w._install_drivers_button.click()
    assert asked == [True]
