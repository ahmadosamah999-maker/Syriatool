import subprocess

import pytest

from sryatool.engines.adb_engine import AdbTask
from sryatool.engines.fastboot_engine import FastbootEngine, is_allowed

ONE = "ABC123\tfastboot\n"


class Tool:
    """Stands in for fastboot.exe."""

    def __init__(self, devices=ONE, stdout="", stderr="", code=0, error=None):
        self.devices, self.stdout, self.stderr = devices, stdout, stderr
        self.code, self.error = code, error
        self.calls, self.timeouts = [], []

    def __call__(self, argv, timeout, **_kwargs):
        if argv[1:] == ["devices"]:
            return subprocess.CompletedProcess(argv, 0, self.devices, "")
        self.calls.append(argv[1:])
        self.timeouts.append(timeout)
        if self.error:
            raise self.error
        return subprocess.CompletedProcess(argv, self.code, self.stdout, self.stderr)


def run(tool, *commands, value="", timeout=20):
    lines, progress = [], []
    task = AdbTask("t", "", tuple(tuple(c.split()) for c in commands), timeout)
    result = FastbootEngine("fastboot", run=tool).run_task(
        task, lines.append, progress.append, value)
    return result, "\n".join(lines), progress


def test_getvar_output_arrives_on_stderr_and_is_shown():
    tool = Tool(stderr="(bootloader) product:a70\nall:\nFinished.\n")
    result, log, progress = run(tool, "getvar all", "reboot")
    assert result.ok and result.done == 2
    assert "product:a70" in log and progress == [0, 50, 100]
    assert tool.calls == [["-s", "ABC123", "getvar", "all"], ["-s", "ABC123", "reboot"]]
    assert tool.timeouts == [20, 20]


@pytest.mark.parametrize("command", [
    "erase frp", "erase config", "erase cache", "flashing unlock", "flashing lock",
    "oem unlock", "oem unlock {input}"])
def test_frp_and_bootloader_commands_are_allowed(command):
    assert is_allowed(tuple(command.split()))


@pytest.mark.parametrize("command", [
    "flash boot x.img", "erase preloader", "erase nvram", "format userdata", "-w",
    "flashing unlock_critical", "oem erase_frp", "oem writeimei {input}",
    "oem {input}", "{input}", "getvar {input}", "set_active a", "boot x.img", "reboot x"])
def test_dangerous_commands_never_run(command):
    assert not is_allowed(tuple(command.split()))
    tool = Tool()
    result, _log, _progress = run(tool, "getvar all", command, value="abc")
    assert not result.ok and tool.calls == []


def test_the_key_is_passed_on_but_never_shown():
    tool = Tool(stdout="echo K3Y+/=\n")
    result, log, _progress = run(tool, "oem device-info {input}", value="K3Y+/=")
    assert result.ok and tool.calls[0][-1] == "K3Y+/="
    assert "K3Y" not in log and "***" in log


def test_the_key_is_not_shown_in_errors_either():
    tool = Tool(stderr="bad key K3Y", code=1)
    result, log, _progress = run(tool, "oem device-info {input}", value="K3Y")
    assert not result.ok and "K3Y" not in log + result.error


@pytest.mark.parametrize("value", ["", "two words", "a;b", "-w", "x" * 600, "a\nb"])
def test_an_unusable_key_stops_before_the_phone(value):
    tool = Tool()
    result, _log, _progress = run(tool, "oem device-info {input}", value=value)
    assert not result.ok and tool.calls == []


def test_a_failure_stops_the_sequence():
    tool = Tool(stderr="FAILED (remote: 'no')", code=1)
    result, _log, progress = run(tool, "getvar all", "reboot")
    assert not result.ok and result.done == 0 and "remote" in result.error
    assert len(tool.calls) == 1 and progress == [0]


def test_a_timeout_keeps_what_was_printed():
    tool = Tool(error=subprocess.TimeoutExpired("fastboot", 20, b"(bootloader) half"))
    result, log, _progress = run(tool, "getvar all")
    assert not result.ok and "20" in result.error and "half" in log


@pytest.mark.parametrize("devices,status", [
    ("", "none"), ("A\tfastboot\nB\tfastboot\n", "several"), (ONE, "device")])
def test_status(devices, status):
    tool = Tool(devices)
    assert FastbootEngine("fastboot", run=tool).status() == status
    if status != "device":
        result, _log, _progress = run(tool, "reboot")
        assert result.status == f"fastboot_{status}" and tool.calls == []


def test_a_missing_program_is_a_failure_not_a_crash():
    def missing(*_args, **_kwargs):
        raise FileNotFoundError("fastboot.exe")
    result, _log, _progress = run(missing, "reboot")
    assert not result.ok and "fastboot.exe" in result.error


def _reader(answers):
    import subprocess

    from sryatool.engines.fastboot_engine import FastbootEngine

    def run(cmd, **kwargs):
        code, out, err = answers[tuple(cmd[1:])]
        return subprocess.CompletedProcess(cmd, code, out, err)

    return FastbootEngine("fastboot", run=run)


def test_read_info_parses_getvar_all():
    info = _reader({
        ("devices",): (0, "ABC123\tfastboot\n", ""),
        ("-s", "ABC123", "getvar", "all"): (0, "", (
            "(bootloader) max-download-size: 0x8000000\n(bootloader) \tproduct: k65v1_64\n"
            "(bootloader) unlocked:no\nall: Done!!\nFinished. Total time: 0.01s\n")),
    }).read_info()
    assert info.model == "k65v1_64" and "status" not in info.extra
    assert info.extra == {"serial_no": "ABC123", "bootloader_state": "locked"}


def test_read_info_asks_one_by_one_when_all_is_refused():
    info = _reader({
        ("devices",): (0, "ABC123\tfastboot\n", ""),
        ("-s", "ABC123", "getvar", "all"): (1, "", "FAILED (remote: unknown)\n"),
        ("-s", "ABC123", "getvar", "product"): (0, "", "product: a14\nFinished.\n"),
        ("-s", "ABC123", "getvar", "unlocked"): (0, "", "unlocked: yes\nFinished.\n"),
    }).read_info()
    assert info.model == "a14" and info.extra["bootloader_state"] == "unlocked"


def test_read_info_without_a_phone():
    info = _reader({("devices",): (0, "", "")}).read_info()
    assert info.extra == {"status": "fastboot_none"}
