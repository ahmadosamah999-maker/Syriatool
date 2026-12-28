import subprocess

import pytest

from sryatool.core.types import DeviceMode
from sryatool.engines.adb_engine import AdbEngine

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
