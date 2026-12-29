"""WhatsApp service operations over adb — install, back up, restore, remove.

A repair-shop task: moving a customer's own WhatsApp to another phone, or
reinstalling it, on the one phone that is connected. Everything here is an
ordinary app action:

  * adb backup / adb restore — Android's own backup. The phone shows a prompt
    that its owner must confirm on the screen, so the data never leaves the
    phone without that tap.
  * adb install / uninstall  — install an APK the technician chose, or remove
    the app (optionally keeping its data).

None of it touches identity (IMEI), FRP, the bootloader, or any account or
screen lock, and nothing here bypasses a lock on a phone the technician does
not already hold unlocked in front of them. The APK files are the technician's
own; the program ships none and downloads none.

The command builders below are the single place the adb arguments are written.
``is_allowed`` repeats the same shapes, so the engine can check a command again
before it runs it and a wrong call can never turn into an arbitrary command.
"""

import re

# WhatsApp and WhatsApp Business: the only packages the package-named actions touch.
PACKAGES = ("com.whatsapp", "com.whatsapp.w4b")

# adb backup waits for the owner to tap "Back up my data"; installs copy a big APK.
BACKUP_TIMEOUT = 600  # seconds
INSTALL_TIMEOUT = 300
READ_TIMEOUT = 30

# A path is one argv element (never a shell string), so spaces are fine; only
# control characters, which no real path holds, are refused.
_CONTROL = re.compile(r"[\x00-\x1f]")
_VERSION = re.compile(r"versionName=(\S+)")


def is_package(pkg: str) -> bool:
    """One of the WhatsApp packages this section is allowed to name."""
    return pkg in PACKAGES


def _is_path(path: object, suffix: str) -> bool:
    return (isinstance(path, str) and bool(path.strip())
            and path.lower().endswith(suffix) and not _CONTROL.search(path))


def is_apk_path(path: object) -> bool:
    """A local .apk file the technician chose; existence is checked by the caller."""
    return _is_path(path, ".apk")


def is_archive_path(path: object) -> bool:
    """A local .ab backup file (adb backup's own format)."""
    return _is_path(path, ".ab")


def info_command(pkg: str) -> tuple[str, ...]:
    """Read the installed version and state of one package; changes nothing."""
    return ("shell", "dumpsys", "package", pkg)


def backup_command(pkg: str, archive: str) -> tuple[str, ...]:
    """Back up the app's data (no APK) to ``archive``; the owner confirms on screen."""
    return ("backup", "-f", archive, "-noapk", pkg)


def restore_command(archive: str) -> tuple[str, ...]:
    """Restore a .ab backup; the owner confirms on screen."""
    return ("restore", archive)


def install_command(apk: str, downgrade: bool = True) -> tuple[str, ...]:
    """Install (or reinstall) an APK, keeping data. ``downgrade`` allows an older one."""
    flags = ("-r", "-d") if downgrade else ("-r",)
    return ("install", *flags, apk)


def uninstall_command(pkg: str, keep_data: bool) -> tuple[str, ...]:
    """Remove the app; ``keep_data`` leaves its data so a reinstall finds it."""
    if keep_data:
        return ("shell", "pm", "uninstall", "-k", pkg)
    return ("uninstall", pkg)


def version_name(dumpsys_output: str) -> str | None:
    """The versionName in ``dumpsys package`` output, or None if the app is absent."""
    match = _VERSION.search(dumpsys_output)
    return match.group(1) if match else None


def is_allowed(command: tuple[str, ...]) -> bool:
    """True only for the exact operations above; the engine checks this again.

    The package-named actions are limited to ``PACKAGES``; the install actions
    take any APK file the technician picked (adb reads the package from the file).
    """
    match tuple(command):
        case ("shell", "dumpsys", "package", pkg):
            return is_package(pkg)
        case ("backup", "-f", archive, "-noapk", pkg):
            return is_package(pkg) and is_archive_path(archive)
        case ("restore", archive):
            return is_archive_path(archive)
        case ("install", "-r", apk):
            return is_apk_path(apk)
        case ("install", "-r", "-d", apk):
            return is_apk_path(apk)
        case ("shell", "pm", "uninstall", "-k", pkg):
            return is_package(pkg)
        case ("uninstall", pkg):
            return is_package(pkg)
    return False
