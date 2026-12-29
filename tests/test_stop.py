"""Stopping an adb or fastboot task that is already running."""

import sys
import threading
import time
from types import SimpleNamespace

import pytest

from sryatool.core.maintenance_profiles import Profile
from sryatool.core.maintenance_service import CancelToken, MaintenanceService
from sryatool.engines.adb_engine import AdbEngine, AdbTask
from sryatool.engines.fastboot_engine import FastbootEngine
from sryatool.engines.mtk_engine import ReadCancelled
from sryatool.engines.process import StoppableRun
from sryatool.ui.strings import tr

SLEEP = [sys.executable, "-c", "import time; print('up', flush=True); time.sleep(60)"]


def test_a_running_command_is_stopped_at_once():
    run = StoppableRun()
    started = time.monotonic()
    threading.Timer(0.5, run.stop).start()
    with pytest.raises(ReadCancelled), run.task():
        run(SLEEP, capture_output=True, encoding="utf-8")
    assert time.monotonic() - started < 20


def test_a_stop_before_the_command_prevents_it(tmp_path):
    run = StoppableRun()
    mark = tmp_path / "ran"
    with pytest.raises(ReadCancelled), run.task():
        run.stop()
        run([sys.executable, "-c", f"open({str(mark)!r}, 'w')"], capture_output=True)
    assert not mark.exists()


def test_a_stop_outside_a_task_leaves_the_next_one_alone():
    run = StoppableRun()
    run.stop()
    with run.task():
        result = run([sys.executable, "-c", "print('ok')"], capture_output=True, encoding="utf-8")
    assert result.returncode == 0 and result.stdout.strip() == "ok"


class Phone:
    """Answers like adb and fastboot; the second step never ends until it is stopped."""

    def __init__(self):
        self.inner = StoppableRun()
        self.task, self.stop = self.inner.task, self.inner.stop
        self.ran, self.hanging = [], threading.Event()

    def __call__(self, argv, **kwargs):
        args = argv[1:]
        if args == ["devices"]:
            text = "List of devices attached\nS1\tdevice\n" if argv[0] == "adb" else "S1\tfastboot\n"
            return self.inner([sys.executable, "-c", f"print({text!r})"], **kwargs)
        self.ran.append(args[2:])
        if len(self.ran) == 2:
            self.hanging.set()
            return self.inner(SLEEP, **kwargs)
        return self.inner([sys.executable, "-c", "print('done')"], **kwargs)


@pytest.mark.parametrize("platform,engine_class", [
    ("adb", AdbEngine), ("fastboot", FastbootEngine)])
def test_stop_ends_the_task_and_skips_the_remaining_steps(platform, engine_class):
    phone = Phone()
    engine = engine_class(platform, run=phone)
    service = MaintenanceService(SimpleNamespace(**{platform: engine}), poll_interval=0.01)
    token, lines, results = CancelToken(), [], []
    profile = Profile("p", "L", "", platform, "commands",
                      commands=(("reboot",), ("reboot", "recovery"), ("reboot", "bootloader")),
                      timeout=50)
    thread = threading.Thread(target=lambda: results.append(service.run(
        profile, "", token, lines.append, lambda p: None, lambda p: None)))
    thread.start()
    assert phone.hanging.wait(20)
    assert service.cancel(platform, token) is True
    thread.join(20)
    assert not thread.is_alive() and len(phone.ran) == 2
    assert not results[0].ok and tr("status_stopped") in results[0].lines[0]


def test_adb_input_is_put_into_the_command_and_checked():
    ran = []

    def run(argv, **kwargs):
        ran.append(argv[1:])
        return SimpleNamespace(returncode=0, stderr="",
                               stdout="List of devices attached\nS1\tdevice\n")

    task = AdbTask("t", "", (("shell", "getprop", "{input}"),))
    engine = AdbEngine("adb", run=run)
    assert engine.run_task(task, lambda s: None, value="ro.product.model").ok
    assert ran[-1] == ["-s", "S1", "shell", "getprop", "ro.product.model"]
    ran.clear()
    for bad in ("", "a;reboot", "$(reboot)", "-x", "a b", "a|b"):
        assert not engine.run_task(task, lambda s: None, value=bad).ok
    assert ran == []


def test_the_tool_can_be_changed_while_the_program_runs():
    seen = []

    def run(argv, **kwargs):
        seen.append(argv[0])
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    for engine in (AdbEngine("adb", run=run), FastbootEngine("fastboot", run=run)):
        engine.set_path("C:/tools/x.exe")
        engine.status()
    assert seen == ["C:/tools/x.exe"] * 2
