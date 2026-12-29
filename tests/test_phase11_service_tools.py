"""Phase 11 tests: Reset FRP Google, Open YouTube/Chrome (MTP/ADB),
Samsung *#0*# Test Mode ADB Enabler, and MTK/Infinix Meta Mode ADB Enabler.
"""

from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace

import pytest

from sryatool.engines.adb_engine import AdbEngine, is_allowed
from sryatool.engines.service_tools import (
    CHROME_URL,
    MTK_META_ADB_COMMANDS,
    SAMSUNG_TESTMODE_AT_COMMANDS,
    YOUTUBE_URL,
    build_mtp_browser_url_payload,
    build_mtp_open_session_packet,
    find_mtk_meta_port,
    find_samsung_modem_port,
    mtk_meta_enable_adb,
    open_youtube_or_chrome,
    reset_frp_google_adb,
    samsung_testmode_enable_adb,
)


class FakeSerial:
    def __init__(self, reply: bytes = b"OK\r\n"):
        self.reply = reply
        self.written: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def write(self, data: bytes) -> int:
        self.written.append(data.decode("ascii", errors="ignore").strip())
        return len(data)

    def flush(self) -> None:
        pass

    def read(self, _n: int = 1024) -> bytes:
        return self.reply


def test_samsung_testmode_at_sequence_enables_adb_on_samsung_modem_port() -> None:
    fake_ports = [
        SimpleNamespace(device="COM4", vid=0x04E8, description="SAMSUNG Mobile USB Modem", manufacturer="Samsung"),
    ]
    assert find_samsung_modem_port(lambda: fake_ports) == "COM4"

    ser = FakeSerial(b"OK\r\n")
    lines: list[str] = []
    res = samsung_testmode_enable_adb(
        on_line=lines.append,
        list_ports_fn=lambda: fake_ports,
        open_serial_fn=lambda *_a: ser,
        wait_s=0.0,
    )
    assert res.ok and res.port == "COM4"
    assert tuple(ser.written) == SAMSUNG_TESTMODE_AT_COMMANDS
    assert any("AT+KSTRINGB=0,3" in l for l in lines)
    assert any("AT+DEBUGLVC=0,5" in l for l in lines)

    # Missing port returns clean failure
    res_none = samsung_testmode_enable_adb(list_ports_fn=lambda: [], wait_s=0.0)
    assert not res_none.ok and "*#0*#" in res_none.summary


def test_mtk_infinix_meta_mode_at_sequence_enables_adb() -> None:
    fake_ports = [
        SimpleNamespace(device="COM18", vid=0x0E8D, description="MediaTek USB VCOM (Meta)", manufacturer="MediaTek"),
    ]
    assert find_mtk_meta_port(lambda: fake_ports) == "COM18"

    ser = FakeSerial(b"OK\r\n")
    lines: list[str] = []
    res = mtk_meta_enable_adb(
        on_line=lines.append,
        list_ports_fn=lambda: fake_ports,
        open_serial_fn=lambda *_a: ser,
        wait_s=0.0,
    )
    assert res.ok and res.port == "COM18"
    assert tuple(ser.written) == MTK_META_ADB_COMMANDS
    assert "AT+EADB=1" in ser.written

    # Transsion/Infinix VID 0x2B4C also detected
    infinix_ports = [SimpleNamespace(device="COM22", vid=0x2B4C, description="Infinix Meta Port", manufacturer="Transsion")]
    assert find_mtk_meta_port(lambda: infinix_ports) == "COM22"


def test_open_youtube_and_chrome_via_adb_and_mtp_fallback() -> None:
    # Whitelist allows YouTube & Chrome URLs, rejects arbitrary URLs
    assert is_allowed(("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", YOUTUBE_URL))
    assert is_allowed(("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", CHROME_URL))
    assert not is_allowed(("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", "http://evil.local"))

    # 1. ADB path
    calls: list[list[str]] = []

    def fake_adb(argv, **kwargs):
        calls.append(list(argv))
        if "devices" in argv:
            return subprocess.CompletedProcess(argv, 0, "List of devices attached\nABC123\tdevice\n", "")
        return subprocess.CompletedProcess(argv, 0, "Starting: Intent\n", "")

    adb = AdbEngine("adb", run=fake_adb)
    res_yt = open_youtube_or_chrome(YOUTUBE_URL, adb_engine=adb)
    assert res_yt.ok and any(YOUTUBE_URL in " ".join(c) for c in calls)

    # 2. MTP fallback when no ADB device
    sent_urls: list[str] = []
    res_ch = open_youtube_or_chrome(CHROME_URL, adb_engine=None, mtp_send_fn=lambda u: sent_urls.append(u) or True)
    assert res_ch.ok and sent_urls == [CHROME_URL]

    # 3. MTP packet builders produce valid binary frames
    assert len(build_mtp_open_session_packet(1, 0)) == 16
    assert "youtube.com".encode("utf-16-le") in build_mtp_browser_url_payload(YOUTUBE_URL)

    # 4. Reset FRP Google via ADB
    res_frp = reset_frp_google_adb(adb)
    assert res_frp.ok


def test_device_info_page_exposes_phase11_service_tool_buttons() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from sryatool.core.logbus import LogBus
    from sryatool.core.settings import Settings
    from sryatool.ui.main_window import MainWindow

    _app = QApplication.instance() or QApplication([])
    w = MainWindow(
        engines=SimpleNamespace(adb=object(), mtk=object(), fastboot=object(), spd=None, qcom=None),
        monitor=SimpleNamespace(poll=lambda: []),
        logbus=LogBus(),
        settings=Settings(),
    )
    tools = w.page("device_info")
    assert tools.open_youtube_button.isEnabled()
    assert tools.open_chrome_button.isEnabled()
    assert tools.samsung_adb_button.isEnabled()
    assert tools.mtk_meta_adb_button.isEnabled()
    w.close()
