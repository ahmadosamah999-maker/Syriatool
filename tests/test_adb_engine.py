import json
import subprocess

import pytest

from sryatool.core.types import DeviceMode
from sryatool.engines.adb_engine import (
    AdbEngine,
    AdbTask,
    ensure_tasks_file,
    load_tasks,
)

GETPROP = """\
[ro.build.display.id]: [TP1A.220624.014.A145FXXU1AWA1]
[ro.build.version.release]: [13]
[ro.build.version.security_patch]: [2023-01-01]
[ro.product.brand]: [samsung]
[ro.product.model]: [SM-A145F]
"""

BATTERY = """\
Current Battery Service state:
  AC powered: false
  USB powered: true
  level: 84
  scale: 100
"""


def make_run(responses):
    """Fake subprocess.run: map adb arguments to (returncode, stdout, stderr)."""

    def run(cmd, **kwargs):
        assert cmd[0] == "adb"
        code, out, err = responses[tuple(cmd[1:])]
        return subprocess.CompletedProcess(cmd, code, out, err)

    return run


def device_responses(**overrides):
    responses = {
        ("get-state",): (0, "device\n", ""),
        ("shell", "getprop"): (0, GETPROP, ""),
        ("shell", "dumpsys", "battery"): (0, BATTERY, ""),
    }
    for key, value in overrides.items():
        responses[{"getprop": ("shell", "getprop"),
                   "battery": ("shell", "dumpsys", "battery")}[key]] = value
    return responses


@pytest.fixture
def fake_run_device():
    return make_run(device_responses())


@pytest.fixture
def fake_run_unauthorized():
    # Only get-state is listed: any shell call would fail the test.
    return make_run({("get-state",): (
        1, "", "error: device unauthorized.\nThis adb server's $ADB_VENDOR_KEYS is not set\n")})


def test_read_info_parses_getprop(fake_run_device):
    eng = AdbEngine("adb", run=fake_run_device)
    info = eng.read_info()
    assert info.mode == DeviceMode.ADB
    assert info.model == "SM-A145F" and info.android_version == "13"
    assert info.battery == 84
    assert info.brand == "samsung"
    assert info.build == "TP1A.220624.014.A145FXXU1AWA1"
    assert info.security_patch == "2023-01-01"
    assert info.imei is None
    assert "status" not in info.extra


def test_unauthorized_device_reported(fake_run_unauthorized):
    eng = AdbEngine("adb", run=fake_run_unauthorized)
    assert eng.state() == "unauthorized"
    info = eng.read_info()
    assert info.extra.get("status") == "unauthorized"  # not blanks, not a crash
    assert info.mode == DeviceMode.ADB
    assert info.model is None and info.battery is None


@pytest.mark.parametrize("response,expected", [
    ((0, "device\n", ""), "device"),
    ((1, "", "error: device offline\n"), "offline"),
    ((0, "offline\n", ""), "offline"),
    ((1, "", "error: no devices/emulators found\n"), "none"),
    ((1, "", "error: more than one device/emulator\n"), "none"),
])
def test_state_values(response, expected):
    eng = AdbEngine("adb", run=make_run({("get-state",): response}))
    assert eng.state() == expected


@pytest.mark.parametrize("stderr,status", [
    ("error: device offline\n", "offline"),
    ("error: no devices/emulators found\n", "none"),
])
def test_read_info_reports_unavailable_device(stderr, status):
    eng = AdbEngine("adb", run=make_run({("get-state",): (1, "", stderr)}))
    info = eng.read_info()
    assert info.extra["status"] == status
    assert info.model is None


def test_missing_or_empty_values_stay_none():
    run = make_run(device_responses(
        getprop=(0, "[ro.product.brand]: []\n[ro.product.model]: [X1]\n", ""),
        battery=(0, "Current Battery Service state:\n", ""),
    ))
    info = AdbEngine("adb", run=run).read_info()
    assert info.model == "X1"
    assert info.brand is None and info.android_version is None
    assert info.battery is None


def test_failed_getprop_is_reported_not_blank():
    run = make_run(device_responses(getprop=(1, "", "error: closed\n")))
    info = AdbEngine("adb", run=run).read_info()
    assert info.extra["status"] == "error"
    assert info.model is None


def make_timeout_run(hang_on):
    """Like the healthy fake, but the ``hang_on`` command times out."""
    healthy = make_run(device_responses())

    def run(cmd, **kwargs):
        if tuple(cmd[1:]) == hang_on:
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
        return healthy(cmd, **kwargs)

    return run


def test_get_state_timeout_does_not_raise():
    eng = AdbEngine("adb", run=make_timeout_run(("get-state",)))
    assert eng.state() == "none"
    info = eng.read_info()
    assert info.mode == DeviceMode.ADB
    assert info.extra["status"] == "timeout"
    assert info.model is None


@pytest.mark.parametrize("hang_on", [
    ("shell", "getprop"),
    ("shell", "dumpsys", "battery"),
])
def test_mid_read_timeout_is_reported(hang_on):
    info = AdbEngine("adb", run=make_timeout_run(hang_on)).read_info()
    assert info.extra["status"] == "timeout"
    assert info.model is None and info.battery is None


@pytest.mark.parametrize("kwargs,expected", [({}, 15), ({"timeout": 3}, 3)])
def test_timeout_is_passed_to_run(kwargs, expected):
    seen = []
    healthy = make_run(device_responses())

    def run(cmd, **run_kwargs):
        seen.append(run_kwargs.get("timeout"))
        return healthy(cmd, **run_kwargs)

    AdbEngine("adb", run=run, **kwargs).read_info()
    assert seen == [expected] * 3


def test_adb_opens_no_console_window():
    seen = []

    def run(argv, **kwargs):
        seen.append(kwargs)
        return subprocess.CompletedProcess(argv, 0, "device\n", "")

    AdbEngine("adb", run=run).state()
    assert seen[0]["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)


# --- tasks -----------------------------------------------------------------

ONE = "List of devices attached\nR58N\tdevice\n\n"
BATTERY_TASK = AdbTask("battery", "", (("shell", "dumpsys", "battery"),))
TWO_STEPS = AdbTask("two", "", (("shell", "dumpsys", "battery"), ("reboot",)))


class Adb:
    """Fake adb: answers ``devices`` and records everything else."""

    def __init__(self, devices=ONE, answers=None):
        self.devices, self.answers, self.calls, self.timeouts = devices, answers or {}, [], []

    def __call__(self, cmd, **kwargs):
        args = tuple(cmd[1:])
        if args == ("devices",):
            return subprocess.CompletedProcess(cmd, 0, self.devices, "")
        self.calls.append(args)
        self.timeouts.append(kwargs["timeout"])
        answer = self.answers.get(args[2:], (0, "", ""))
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(cmd, *answer)


def run(task, adb):
    events = []
    result = AdbEngine("adb", run=adb).run_task(
        task, events.append, lambda pct: events.append(pct))
    return result, events


def tasks_file(tmp_path, tasks):
    path = tmp_path / "adb_tasks.json"
    path.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
    return str(path)


def test_default_file_holds_the_two_trial_tasks(tmp_path):
    path = str(tmp_path / "new" / "adb_tasks.json")
    ensure_tasks_file(path)
    assert [task.commands for task in load_tasks(path)] == [
        (("shell", "dumpsys", "battery"),), (("reboot",),)]
    assert all(task.name and task.description for task in load_tasks(path))


def test_an_edited_file_is_never_overwritten(tmp_path):
    path = tasks_file(tmp_path, [])
    ensure_tasks_file(path)
    assert load_tasks(path) == []


def test_tasks_are_read_in_order(tmp_path):
    path = tasks_file(tmp_path, [
        {"name": "فحص", "description": "وصف",
         "commands": ["adb shell getprop ro.product.model", "shell df -h"], "timeout": 40},
        {"name": "b", "commands": ["reboot recovery"]}])
    first, second = load_tasks(path)
    assert first == AdbTask("فحص", "وصف", (
        ("shell", "getprop", "ro.product.model"), ("shell", "df", "-h")), 40)
    assert second.description == "" and second.commands == (("reboot", "recovery"),)


def test_a_file_saved_by_notepad_is_read(tmp_path):
    path = tmp_path / "t.json"
    path.write_text('{"tasks": []}', encoding="utf-8-sig")
    assert load_tasks(str(path)) == []


GOOD = {"name": "x", "commands": ["reboot"]}


@pytest.mark.parametrize("task", [
    "reboot", {**GOOD, "name": " "}, {**GOOD, "name": 5}, {**GOOD, "description": 5},
    {**GOOD, "commands": []}, {**GOOD, "commands": "reboot"}, {**GOOD, "commands": [["reboot"]]},
    {**GOOD, "timeout": 0}, {**GOOD, "timeout": 601}, {**GOOD, "timeout": True},
    {**GOOD, "timeout": "9"}, {**GOOD, "comands": []}])
def test_a_wrong_task_rejects_the_file(tmp_path, task):
    with pytest.raises(ValueError, match="1"):  # says which task
        load_tasks(tasks_file(tmp_path, [task]))


@pytest.mark.parametrize("text", ["", "{", "[]", "{}", '{"tasks": {}}'])
def test_a_damaged_file_is_an_error(tmp_path, text):
    path = tmp_path / "t.json"
    path.write_text(text)
    with pytest.raises(ValueError):
        load_tasks(str(path))


REFUSED = [
    "", "shell", "shell sh", "root", "push a /sdcard/a", "install a.apk", "remount",
    # setup, account and screen locks
    "shell settings put global device_provisioned 1",
    "shell settings put secure user_setup_complete 1",
    "shell content insert --uri content://settings/secure --bind name:s:user_setup_complete",
    "shell am start -n com.google.android.gsf.login/.LoginActivity",
    "shell pm disable-user com.google.android.setupwizard",
    "shell pm uninstall --user 0 com.google.android.gms",
    "shell rm /data/system/locksettings.db", "shell locksettings clear",
    # identity
    "shell service call iphonesubinfo 1", "shell setprop ro.ril.imei 123",
    "shell echo AT+EGMR=1,7 > /dev/radio/pttycmd1",
    "shell dd if=/dev/zero of=/dev/block/by-name/nvram",
    # hidden behind an allowed command
    "shell getprop;settings put global device_provisioned 1", "shell getprop $(reboot)",
    "shell dumpsys battery set level 5", "shell dumpsys battery | sh",
    "shell dumpsys account", "shell cat /proc/version /data/system/users/0.xml",
    "shell wm size 100x100", "shell pm list packages && id", "reboot; id",
    "-s other reboot", "shell getprop `id`",
]


@pytest.mark.parametrize("command", REFUSED)
def test_commands_off_the_list_are_refused_from_the_file_and_when_run(tmp_path, command):
    with pytest.raises(ValueError):
        load_tasks(tasks_file(tmp_path, [{"name": "x", "commands": ["reboot", command]}]))
    adb = Adb()
    result, _events = run(AdbTask("x", "", (("reboot",), tuple(command.split()))), adb)
    assert not result.ok and adb.calls == []  # not even the allowed first step


def test_steps_run_in_order_on_the_phone_that_was_checked():
    adb = Adb(answers={("shell", "dumpsys", "battery"): (0, BATTERY, "")})
    result, events = run(TWO_STEPS, adb)
    assert result.ok and result.done == 2
    assert adb.calls == [("-s", "R58N", "shell", "dumpsys", "battery"),
                         ("-s", "R58N", "reboot")]
    # The first step's output is shown before the second one starts.
    text = [e for e in events if isinstance(e, str)]
    assert text.index("  level: 84") < text.index("[2/2] adb reboot")
    assert [e for e in events if isinstance(e, int)] == [0, 50, 100]


@pytest.mark.parametrize("devices, status", [
    ("List of devices attached\n\n", "none"),
    ("List of devices attached\nR58N\tunauthorized\n", "unauthorized"),
    ("List of devices attached\nR58N\toffline\n", "offline"),
    ("* daemon started successfully\nList of devices attached\nR58N\trecovery\n", "none"),
    (ONE + "R59\tdevice\n", "several"),
    (ONE + "R59\tunauthorized\n", "several"),
])
def test_nothing_runs_unless_one_authorized_phone_is_connected(devices, status):
    adb = Adb(devices)
    result, _events = run(BATTERY_TASK, adb)
    assert not result.ok and result.status == status and adb.calls == []


@pytest.mark.parametrize("answer, expected", [
    ((1, "", "error: closed"), "error: closed"),
    ((1, "", ""), "1"),
    (subprocess.TimeoutExpired("adb", 15), "15"),
    (FileNotFoundError("adb is missing"), "adb is missing"),
])
def test_a_failed_step_stops_the_task(answer, expected):
    adb = Adb(answers={("shell", "dumpsys", "battery"): answer})
    result, events = run(TWO_STEPS, adb)
    assert not result.ok and result.done == 0 and expected in result.error
    assert len(adb.calls) == 1 and 100 not in events


def test_output_before_a_timeout_is_shown():
    adb = Adb(answers={("shell", "dumpsys", "battery"):
                       subprocess.TimeoutExpired("adb", 15, output=b"partial\n")})
    assert "partial" in run(BATTERY_TASK, adb)[1]


def test_a_task_uses_its_own_timeout():
    adb = Adb()
    run(AdbTask("x", "", (("reboot",),), 40), adb)
    assert adb.timeouts == [40]


def test_adb_that_cannot_start_is_reported():
    def missing(cmd, **kwargs):
        raise FileNotFoundError("no adb")

    result, _events = run(BATTERY_TASK, missing)
    assert not result.ok and "no adb" in result.error


@pytest.mark.parametrize("listing,status", [
    ("", "none"), ("A\tdevice\n", "device"), ("A\tunauthorized\n", "unauthorized"),
    ("A\tdevice\nB\tdevice\n", "several")])
def test_status_says_whether_one_phone_is_ready(listing, status):
    def run(argv, **_kwargs):
        return subprocess.CompletedProcess(
            argv, 0, f"List of devices attached\n{listing}", "")
    assert AdbEngine("adb", run=run).status() == status


def test_status_of_a_silent_adb_is_none():
    def run(argv, timeout, **_kwargs):
        raise subprocess.TimeoutExpired(argv, timeout)
    assert AdbEngine("adb", run=run).status() == "none"
