import os; os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")  # skip, rather than break collection, without Qt

from PySide6.QtWidgets import QApplication

from sryatool.core.logbus import LogBus
from sryatool.ui.main_window import MainWindow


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
