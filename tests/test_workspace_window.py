"""UI smoke tests for the additive Workspace window."""

import os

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
