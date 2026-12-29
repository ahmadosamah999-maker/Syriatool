"""Session log on disk, crash capture and the report sent to support. No Qt here."""

import faulthandler
import json
import os
import platform
import re
import sys
import threading
import traceback
from collections.abc import Callable
from datetime import datetime
from importlib import metadata

import sryatool

_PACKAGES = ("PySide6", "mtkclient", "pyusb", "libusb-package")
_IMEI = re.compile(r"(?<!\d)\d{15}(?!\d)")
_CHIP_ID = re.compile(r"\b((?:ME|SOC)[_ ]?ID\W+)[0-9A-F]{16,}", re.IGNORECASE)

_MAC = re.compile(r"\b(?:[0-9A-F]{2}:){5}[0-9A-F]{2}\b", re.IGNORECASE)
# A phone's serial number: as it is shown, as getprop prints it, as adb complains.
_SERIAL = re.compile(r"((?:الرقم التسلسلي|Serial number): |serialno\]: \[|device ')[^\s'\]]+")


class SessionLog:
    """Append lines to a file at once, so they survive a crash. Never raises."""

    def __init__(self, path: str, max_bytes: int = 2_000_000,
                 now: Callable[[], datetime] = datetime.now):
        self.path = path
        self._now = now
        self._lock = threading.Lock()
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            if os.path.getsize(path) > max_bytes:
                os.replace(path, path + ".1")
        except OSError:
            pass  # no log yet, or another copy of the program has it open

    def write(self, text: str) -> None:
        line = f"{self._now():%Y-%m-%d %H:%M:%S}  {text.rstrip()}\n"
        try:
            with self._lock, open(self.path, "a", encoding="utf-8",
                                  errors="replace", newline="\n") as handle:
                handle.write(line)
        except OSError:
            pass  # logging must not break the operation being logged

    def tail(self, max_bytes: int = 400_000) -> str:
        """The end of the log, from the start of a line."""
        try:
            with open(self.path, "rb") as handle:
                start = max(0, os.path.getsize(self.path) - max_bytes)
                handle.seek(start)
                data = handle.read(max_bytes)
        except OSError:
            return ""
        if start:
            data = data.partition(b"\n")[2]
        return data.decode("utf-8", errors="replace")


def install_crash_hooks(log: SessionLog, notify: Callable[[str], None]) -> None:
    """Log uncaught errors with their traceback; ``notify`` gets one short line."""
    previous, previous_thread = sys.excepthook, threading.excepthook

    def record(kind, error, trace) -> None:
        log.write("".join(traceback.format_exception(kind, error, trace)))
        notify("".join(traceback.format_exception_only(kind, error)).strip())

    def on_error(kind, error, trace) -> None:
        record(kind, error, trace)
        previous(kind, error, trace)

    def on_thread_error(args) -> None:
        if args.exc_type is not SystemExit:
            record(args.exc_type, args.exc_value, args.exc_traceback)
        previous_thread(args)

    sys.excepthook, threading.excepthook = on_error, on_thread_error


def log_native_crashes(log: SessionLog) -> None:
    """Have a crash in Qt or libusb, which Python can't catch, leave a trace too."""
    try:
        # Left open on purpose: it is written to while the process is dying.
        faulthandler.enable(file=open(log.path, "a", encoding="utf-8"))
    except OSError:
        pass


def _version(package: str) -> str:
    try:
        found = metadata.distribution(package)
        origin = json.loads(found.read_text("direct_url.json") or "{}")
    except (metadata.PackageNotFoundError, ValueError):
        return "unknown"
    commit = origin.get("vcs_info", {}).get("commit_id", "")
    return f"{found.version} {commit[:12]}".strip()


def _redact(text: str, home: str) -> str:
    """Drop IMEIs, chip ids, serial numbers, MAC addresses and the Windows user name; support needs none of them."""
    text = _IMEI.sub("[IMEI]", text)
    text = _CHIP_ID.sub(r"\1[ID]", text)
    text = _MAC.sub("[MAC]", text)
    text = _SERIAL.sub(r"\1[SERIAL]", text)
    parts = [re.escape(part) for part in re.split(r"[\\/]+", home.rstrip("\\/"))]
    if len(parts) > 1:
        text = re.sub(r"[\\/]+".join(parts) + r"(?![\w.-])", "~", text,
                      flags=re.IGNORECASE)
    return text


def support_report(log_text: str, facts: dict[str, str], now: datetime | None = None,
                   home: str | None = None) -> str:
    """Versions, ``facts`` about the setup, then the log, without personal data."""
    lines = [
        f"Syriatool {sryatool.__version__}",
        f"Date: {now or datetime.now():%Y-%m-%d %H:%M:%S}",
        f"System: {platform.platform()} ({platform.machine()})",
        f"Python: {platform.python_version()}",
        *(f"{package}: {_version(package)}" for package in _PACKAGES),
        *(f"{name}: {value}" for name, value in facts.items()),
        "", "--- log ---", log_text,
    ]
    return _redact("\n".join(lines), home or os.path.expanduser("~"))


def write_text(path: str, text: str) -> None:
    """Save as UTF-8 with a BOM, so every Windows program shows the Arabic."""
    with open(path, "w", encoding="utf-8-sig") as handle:
        handle.write(text)
