"""The session log on disk and the reports built from it."""

import os
import re
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

import sryatool
from sryatool.core.support import (
    SessionLog,
    install_crash_hooks,
    support_report,
    write_text,
)

ROOT = Path(__file__).parents[1]
NOW = datetime(2026, 12, 28, 19, 45, 6)


def make_log(tmp_path, **kwargs):
    return SessionLog(str(tmp_path / "logs" / "sryatool.log"), now=lambda: NOW, **kwargs)


def test_lines_are_on_disk_at_once_with_a_time(tmp_path):
    log = make_log(tmp_path)
    log.write("تم توصيل جهاز")
    text = Path(log.path).read_text(encoding="utf-8")
    assert "2026-12-28 19:45:06  تم توصيل جهاز\n" in text


def test_a_new_session_keeps_the_previous_one(tmp_path):
    make_log(tmp_path).write("before the crash")
    log = make_log(tmp_path)
    log.write("after")
    assert log.tail().index("before the crash") < log.tail().index("after")


def test_a_big_log_is_set_aside_at_start(tmp_path):
    make_log(tmp_path).write("x" * 500)
    log = make_log(tmp_path, max_bytes=100)
    assert "x" * 500 not in log.tail()
    assert "x" * 500 in Path(log.path + ".1").read_text(encoding="utf-8")


def test_tail_is_bounded_and_starts_on_a_whole_line(tmp_path):
    log = make_log(tmp_path)
    for i in range(200):
        log.write(f"سطر {i}")
    tail = log.tail(1000)
    assert len(tail.encode("utf-8")) <= 1000
    assert tail.startswith("2026-") and tail.endswith("سطر 199\n")
    assert "\ufffd" not in tail


def test_an_unwritable_log_never_raises(tmp_path):
    (tmp_path / "logs").write_text("a file where the folder should be")
    log = make_log(tmp_path)
    log.write("line")
    assert log.tail() == ""


def test_uncaught_errors_are_logged_with_their_traceback(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", lambda *args: None)
    monkeypatch.setattr(threading, "excepthook", lambda args: None)
    log, seen = make_log(tmp_path), []
    install_crash_hooks(log, seen.append)
    try:
        raise ValueError("boom")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    assert "test_uncaught_errors" in log.tail() and "ValueError: boom" in log.tail()
    assert seen == ["ValueError: boom"]


def test_uncaught_thread_errors_are_logged(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", lambda *args: None)
    monkeypatch.setattr(threading, "excepthook", lambda args: None)
    log = make_log(tmp_path)
    install_crash_hooks(log, lambda _text: None)

    def fail():
        raise RuntimeError("in thread")

    thread = threading.Thread(target=fail)
    thread.start()
    thread.join()
    assert "RuntimeError: in thread" in log.tail()


def test_a_native_crash_leaves_a_trace_in_the_log(tmp_path):
    path = tmp_path / "sryatool.log"
    code = ("import sys, faulthandler\n"
            "from sryatool.core.support import SessionLog, log_native_crashes\n"
            "log_native_crashes(SessionLog(sys.argv[1]))\n"
            "faulthandler._sigabrt()\n")
    result = subprocess.run([sys.executable, "-c", code, str(path)], capture_output=True,
                            env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
    assert result.returncode != 0
    assert "Fatal Python error" in path.read_text(encoding="utf-8")


def test_report_has_what_support_needs(tmp_path):
    log = make_log(tmp_path)
    log.write("mtk gpt exited with 1")
    report = support_report(log.tail(), {"Flash engine": "yes"}, now=NOW)
    assert f"Syriatool {sryatool.__version__}" in report
    assert "2026-12-28 19:45:06" in report
    assert "Windows" in report or "Linux" in report
    assert "PySide6: " in report and "mtkclient: " in report
    assert "Flash engine: yes" in report
    assert "mtk gpt exited with 1" in report


def test_report_hides_what_identifies_the_customer_or_the_technician():
    home = r"C:\Users\Ahmad"
    log = ("IMEI: 356938035643809\n"
           r"saved C:\Users\Ahmad\SryaTool\backups and c:/users/ahmad/x" "\n"
           "ME_ID:\t\t\t0123456789ABCDEF0123456789ABCDEF\n"
           "SOC_ID: 00112233445566778899AABBCCDDEEFF\n"
           "sector 1234567890123456 HW code: 0x707\n")
    report = support_report(log, {}, now=NOW, home=home)
    assert "356938035643809" not in report
    assert "ahmad" not in report.lower()
    assert "0123456789ABCDEF" not in report and "00112233" not in report
    assert "1234567890123456" in report and "0x707" in report  # still useful


def test_write_text_is_utf8_and_keeps_line_ends(tmp_path):
    path = tmp_path / "r.txt"
    write_text(str(path), "سطر\nثان\n")
    assert path.read_bytes().decode("utf-8-sig").splitlines() == ["سطر", "ثان"]


def test_version_is_the_same_everywhere():
    iss = (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8")
    toml = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'#define AppVersion "(.+)"', iss)[1] == sryatool.__version__
    assert re.search(r'^version = "(.+)"', toml, re.M)[1] == sryatool.__version__


def test_a_report_has_no_serial_number_or_mac():
    log = ("الرقم التسلسلي: RZ8XSECRET | عنوان WiFi MAC: AA:BB:CC:DD:EE:0F\n"
           "[ro.serialno]: [RZ8XSECRET]\nSerial number: RZ8XSECRET\n"
           "adb: device 'RZ8XSECRET' not found\n")
    report = support_report(log, {}, now=NOW)
    assert "RZ8XSECRET" not in report and "AA:BB" not in report
    assert report.count("[SERIAL]") == 4
