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
    "flash boot x.img", "erase userdata", "erase frp", "format userdata", "-w",
    "oem unlock", "oem unlock {input}", "flashing unlock", "flashing unlock_critical",
    "oem erase_frp", "oem writeimei {input}", "oem {input}", "{input}", "getvar {input}",
    "set_active a", "boot x.img", "reboot x"])
def test_commands_that_write_or_unlock_never_run(command):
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


# --- flashing one image -----------------------------------------------------

BOOT = b"ANDROID!" + bytes(64)


def flash(tool, tmp_path, partition="boot", data=BOOT, allow_write=True):
    path = tmp_path / "x.img"
    path.write_bytes(data)
    lines = []
    result = FastbootEngine("fastboot", run=tool, allow_write=allow_write).flash(
        partition, str(path), lines.append)
    return result, "\n".join(lines), str(path)


def test_an_image_is_flashed_to_the_one_phone_and_its_hash_is_logged(tmp_path):
    import hashlib
    tool = Tool(stderr="Writing 'boot' OKAY\n")
    result, log, path = flash(tool, tmp_path)
    assert result.ok
    assert tool.calls[-1] == ["-s", "ABC123", "flash", "boot", path]
    assert hashlib.sha256(BOOT).hexdigest() in log and "OKAY" in log


def test_flashing_is_locked_by_default(tmp_path):
    tool = Tool()
    assert FastbootEngine("fastboot", run=tool).writing_enabled is False
    result, _log, _path = flash(tool, tmp_path, allow_write=False)
    assert not result.ok and tool.calls == []


@pytest.mark.parametrize("partition", [
    "nvram", "preloader", "seccfg", "frp", "persist", "userdata", "lk", "BOOT", "boot x",
    "-w", "", "proinfo", "vbmeta;x"])
def test_only_listed_partitions_can_be_flashed(tmp_path, partition):
    tool = Tool()
    result, _log, _path = flash(tool, tmp_path, partition)
    assert not result.ok and tool.calls == []


@pytest.mark.parametrize("partition, data", [
    ("boot", b""), ("boot", b"PK\x03\x04zip"), ("vbmeta", BOOT), ("super", BOOT),
    ("vendor_boot", BOOT), ("dtbo", BOOT)])
def test_a_file_that_is_no_image_of_that_partition_is_refused(tmp_path, partition, data):
    tool = Tool()
    result, _log, _path = flash(tool, tmp_path, partition, data)
    assert not result.ok and "E427" in result.error and tool.calls == []


def test_a_missing_image_is_refused(tmp_path):
    tool = Tool()
    result = FastbootEngine("fastboot", run=tool, allow_write=True).flash(
        "boot", str(tmp_path / "gone.img"), lambda line: None)
    assert not result.ok and "E427" in result.error and tool.calls == []


def test_a_refused_flash_is_a_failure(tmp_path):
    result, _log, _path = flash(Tool(stderr="FAILED (remote: 'locked')", code=1), tmp_path)
    assert not result.ok and "locked" in result.error


def test_flashing_needs_exactly_one_phone(tmp_path):
    tool = Tool("A\tfastboot\nB\tfastboot\n")
    result, _log, _path = flash(tool, tmp_path)
    assert result.status == "fastboot_several" and tool.calls == []


def test_stop_never_cuts_a_flash(tmp_path):
    """The stop button ends reads and commands; half an image could brick the phone."""
    from contextlib import contextmanager

    class Stoppable(Tool):
        in_task = False

        @contextmanager
        def task(self):
            self.in_task = True
            yield

    tool = Stoppable()
    result, _log, _path = flash(tool, tmp_path)
    assert result.ok and not tool.in_task
