import subprocess

import pytest

from sryatool.core.types import DeviceMode
from sryatool.engines import fastboot_engine
from sryatool.engines.adb_engine import (
    READ_BATTERY,
    REBOOT_RECOVERY,
    REBOOT_SYSTEM,
    AdbEngine,
    AdbTask,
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


KNOWN = {("shell", "getprop"), ("shell", "dumpsys", "battery")}


def make_run(responses):
    """Fake subprocess.run: map adb arguments to (returncode, stdout, stderr)."""

    def run(cmd, **kwargs):
        assert cmd[0] == "adb"
        args = tuple(cmd[1:])
        if args[:1] == ("shell",) and args not in KNOWN:
            return subprocess.CompletedProcess(cmd, 1, "", "not available")  # a detail
        code, out, err = responses[args]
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
    ((1, "", "error: more than one device/emulator\n"), "several"),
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
    assert seen[:3] == [expected] * 3
    assert all(timeout <= 5 for timeout in seen[3:])  # details must not hold it up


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
def test_commands_off_the_list_are_refused(command):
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


@pytest.mark.parametrize("command", [READ_BATTERY, REBOOT_SYSTEM, REBOOT_RECOVERY])
def test_the_buttons_commands_reach_the_phone(command):
    adb = Adb()
    result, _events = run(AdbTask("x", "", (command,)), adb)
    assert result.ok and adb.calls == [("-s", "R58N", *command)]


@pytest.mark.parametrize("command", [REBOOT_SYSTEM, REBOOT_RECOVERY])
def test_fastboot_accepts_the_same_restarts(command):
    assert fastboot_engine.is_allowed(command)


def test_two_phones_are_named_as_the_problem():
    response = (1, "", "error: more than one device/emulator")
    info = AdbEngine("adb", run=make_run({("get-state",): response})).read_info()
    assert info.extra["status"] == "several"


# --- the list of phones, the chosen one, and the details ---------------------

LIST = ("* daemon started successfully\nList of devices attached\n"
        "RZ8X            device product:a12nnxx model:SM_A125F device:a12 transport_id:1\n"
        "0123            device product:KL4-GL model:TECNO_KL4 device:TECNO-KL4 transport_id:2\n"
        "R9XX            unauthorized transport_id:3\n\n")


def test_every_phone_is_listed_with_its_model():
    calls = []

    def fake(cmd, **kwargs):
        calls.append(cmd[1:])
        return subprocess.CompletedProcess(cmd, 0, LIST, "")

    phones = AdbEngine("adb", run=fake).devices()
    assert calls == [["devices", "-l"]]
    assert [(p.serial, p.model, p.product, p.ready) for p in phones] == [
        ("RZ8X", "SM-A125F", "a12nnxx", True), ("0123", "TECNO KL4", "KL4-GL", True),
        ("R9XX", "", "", False)]


TWO = "List of devices attached\nA1\tdevice\nB2\tdevice\n"


def test_only_the_chosen_phone_is_used():
    adb = Adb(TWO)
    engine = AdbEngine("adb", run=adb)
    assert engine.run_task(TWO_STEPS, lambda line: None).status == "several"
    engine.select("B2")
    assert engine.run_task(TWO_STEPS, lambda line: None).ok
    assert {call[:2] for call in adb.calls} == {("-s", "B2")}
    engine.select("GONE")  # never another phone in its place
    adb.calls.clear()
    assert engine.run_task(TWO_STEPS, lambda line: None).status == "none"
    assert adb.calls == []


PARCEL = """Result: Parcel(
  0x00000000: 00000000 0000000f 00390034 00310030 '........4.9.0.1.'
  0x00000010: 00340035 00300032 00320033 00370033 '5.4.2.0.3.2.3.7.'
  0x00000020: 00310035 00000038                   '5.1.8...        ')
"""


def test_details_come_from_the_chosen_phone_and_change_nothing():
    props = GETPROP + ("[ro.product.device]: [a12]\n[ro.serialno]: [RZ8X]\n"
                       "[ro.boot.flash.locked]: [0]\n[ro.hardware]: [mt6765]\n")
    answers = {
        ("get-state",): (0, "device\n", ""), ("shell", "getprop"): (0, props, ""),
        ("shell", "getenforce"): (0, "Enforcing\n", ""),
        ("shell", "cat", "/proc/uptime"): (0, "93720.55 1.0\n", ""),
        ("shell", "which", "su"): (1, "", ""),
        ("shell", "ip", "link", "show", "wlan0"): (0, "link/ether aa:bb:cc:dd:ee:0f brd", ""),
        ("shell", "service", "call", "iphonesubinfo", "1", "s16", "com.android.shell"):
            (0, PARCEL, "")}
    adb = Adb(answers=answers)
    engine = AdbEngine("adb", run=adb)
    engine.select("RZ8X")
    info = engine.read_info()
    details = info.extra["details"]
    assert info.imei == "490154203237518" and "imei2" not in details
    assert (details["product"], details["serial"], details["bootloader"]) == (
        "a12", "RZ8X", "unlocked")
    assert (details["uptime"], details["root"], details["wifi_mac"]) == (
        "93720", "no", "AA:BB:CC:DD:EE:0F")
    assert all(call[:2] == ("-s", "RZ8X") for call in adb.calls)
    assert not any(word in ("setprop", "put", "su", "reboot")
                   for call in adb.calls for word in call[3:] if call[3] != "which")


def test_a_detail_that_hangs_leaves_the_rest_readable():
    hang = subprocess.TimeoutExpired("adb", 5)
    adb = Adb(answers={("shell", "getprop"): (0, GETPROP, ""), ("shell", "getenforce"): hang})
    engine = AdbEngine("adb", run=adb)
    adb.answers[("get-state",)] = (0, "device\n", "")
    engine.select("S")
    info = engine.read_info()
    assert info.model == "SM-A145F" and "status" not in info.extra


@pytest.mark.parametrize("text, valid", [
    ("490154203237518", True), ("490154203237519", False), ("0" * 15, False), ("49015", False)])
def test_only_a_real_imei_is_shown(text, valid):
    from sryatool.engines.adb_engine import is_imei
    assert is_imei(text) is valid
