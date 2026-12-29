"""WhatsApp operation builders, validators and the write allow-list."""

import subprocess

import pytest

from sryatool.core import whatsapp as wa
from sryatool.engines.adb_engine import AdbEngine, AdbTask


class _Adb:
    """Fake adb that answers ``devices`` with one phone and records the rest."""

    def __init__(self):
        self.calls = []

    def __call__(self, cmd, **kwargs):
        args = tuple(cmd[1:])
        if args == ("devices",):
            return subprocess.CompletedProcess(cmd, 0, "List of devices attached\nR1\tdevice\n", "")
        self.calls.append(args)
        return subprocess.CompletedProcess(cmd, 0, "Success", "")


def _run(task, allow):
    adb = _Adb()
    result = AdbEngine("adb", run=adb).run_task(task, lambda _l: None, allow=allow)
    return result, adb.calls


# --- package and path checks -------------------------------------------------

def test_is_package_only_whatsapp():
    assert wa.is_package("com.whatsapp")
    assert wa.is_package("com.whatsapp.w4b")
    assert not wa.is_package("com.facebook.katana")
    assert not wa.is_package("com.whatsapp.evil")
    assert not wa.is_package("")


@pytest.mark.parametrize("path", [
    "/sdcard/wa.apk", r"C:\Users\Tech\Desktop\WhatsApp 2.21.apk", "a.APK"])
def test_apk_paths_accepted(path):
    assert wa.is_apk_path(path)


@pytest.mark.parametrize("path", ["", "wa.ab", "wa.apk.txt", "wa", 5, None])
def test_non_apk_paths_refused(path):
    assert not wa.is_apk_path(path)


def test_archive_paths():
    assert wa.is_archive_path("/tmp/whatsapp.ab")
    assert wa.is_archive_path(r"D:\backups\wa.AB")
    assert not wa.is_archive_path("whatsapp.apk")
    assert not wa.is_archive_path("whatsapp")


def test_control_characters_refused():
    assert not wa.is_apk_path("wa\n.apk")
    assert not wa.is_archive_path("wa\x00.ab")


# --- command builders --------------------------------------------------------

def test_info_command():
    assert wa.info_command("com.whatsapp") == ("shell", "dumpsys", "package", "com.whatsapp")


def test_backup_command_has_noapk():
    assert wa.backup_command("com.whatsapp", "/tmp/wa.ab") == (
        "backup", "-f", "/tmp/wa.ab", "-noapk", "com.whatsapp")


def test_restore_command():
    assert wa.restore_command("/tmp/wa.ab") == ("restore", "/tmp/wa.ab")


def test_install_command_downgrade_toggle():
    assert wa.install_command("/x/wa.apk") == ("install", "-r", "-d", "/x/wa.apk")
    assert wa.install_command("/x/wa.apk", downgrade=False) == ("install", "-r", "/x/wa.apk")


def test_uninstall_command_keep_or_full():
    assert wa.uninstall_command("com.whatsapp", keep_data=True) == (
        "shell", "pm", "uninstall", "-k", "com.whatsapp")
    assert wa.uninstall_command("com.whatsapp", keep_data=False) == (
        "uninstall", "com.whatsapp")


# --- version parsing ---------------------------------------------------------

def test_version_name_found():
    text = "  Package [com.whatsapp]:\n    versionCode=452... \n    versionName=2.24.6.78\n"
    assert wa.version_name(text) == "2.24.6.78"


def test_version_name_absent():
    assert wa.version_name("Unable to find package: com.whatsapp") is None


# --- the write allow-list ----------------------------------------------------

def test_allowed_shapes_pass():
    assert wa.is_allowed(wa.info_command("com.whatsapp"))
    assert wa.is_allowed(wa.backup_command("com.whatsapp.w4b", "/t/wa.ab"))
    assert wa.is_allowed(wa.restore_command("/t/wa.ab"))
    assert wa.is_allowed(wa.install_command("/t/wa.apk"))
    assert wa.is_allowed(wa.install_command("/t/any.apk", downgrade=False))
    assert wa.is_allowed(wa.uninstall_command("com.whatsapp", keep_data=True))
    assert wa.is_allowed(wa.uninstall_command("com.whatsapp", keep_data=False))


def test_allow_list_refuses_other_packages():
    assert not wa.is_allowed(("uninstall", "com.bank.app"))
    assert not wa.is_allowed(("shell", "pm", "uninstall", "-k", "com.bank.app"))
    assert not wa.is_allowed(("backup", "-f", "/t/x.ab", "-noapk", "com.bank.app"))


def test_allow_list_refuses_arbitrary_commands():
    # The kinds of thing the project forbids, and plain shells, must never pass.
    for command in (
        ("shell", "pm", "clear", "com.whatsapp"),          # wipe, not uninstall
        ("shell", "settings", "put", "secure", "x", "1"),  # writes a setting
        ("shell", "rm", "-rf", "/sdcard"),
        ("reboot", "bootloader"),
        ("shell", "su"),
        ("install",),
        ("backup", "-f", "/t/x.ab", "com.whatsapp"),       # missing -noapk shape
        ("restore", "/t/x.apk"),                           # wrong extension
        ("install", "-r", "/t/x.ab"),                      # not an apk
    ):
        assert not wa.is_allowed(command), command


def test_backup_archive_extension_enforced():
    assert not wa.is_allowed(("backup", "-f", "/t/wa.txt", "-noapk", "com.whatsapp"))


# --- the engine gates WhatsApp commands behind the injected allow-list --------

def test_engine_runs_whatsapp_command_with_its_own_allow_list():
    task = AdbTask("backup", "", (wa.backup_command("com.whatsapp", "/t/wa.ab"),))
    result, calls = _run(task, wa.is_allowed)
    assert result.ok
    assert calls == [("-s", "R1", "backup", "-f", "/t/wa.ab", "-noapk", "com.whatsapp")]


def test_engine_refuses_whatsapp_command_under_the_default_read_only_list():
    task = AdbTask("backup", "", (wa.backup_command("com.whatsapp", "/t/wa.ab"),))
    result, calls = _run(task, None)  # None -> adb_engine.is_allowed (read-only)
    assert not result.ok and calls == []


def test_injected_allow_list_still_cannot_smuggle_other_commands():
    # Even with the WhatsApp list, a non-WhatsApp step in the same task is refused.
    task = AdbTask("x", "", (wa.info_command("com.whatsapp"), ("uninstall", "com.bank.app")))
    result, calls = _run(task, wa.is_allowed)
    assert not result.ok and calls == []
