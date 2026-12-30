"""Phase 13 (v0.4.3) tests: Isolated 3-Section MediaTek Architecture
(BROM / Preloader-V6 / Meta Mode), Transsion (Infinix/Tecno/Itel) full support,
Meta Mode info/ADB/factory-reset/reboot, MTK reset command, and 205-model catalog.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.models_db import load_models_db
from sryatool.engines.mtk_engine import MtkEngine, is_mtk_command_allowed
from sryatool.engines.service_tools import (
    MTK_META_ADB_COMMANDS,
    MTK_META_FACTORY_RESET_COMMANDS,
    MTK_META_INFO_COMMANDS,
    MTK_META_REBOOT_COMMANDS,
    mtk_meta_enable_adb,
    mtk_meta_factory_reset,
    mtk_meta_read_info,
    mtk_meta_reboot_normal,
)


class FakeMetaSerial:
    def __init__(self, reply: bytes = b"Infinix X6831\r\nOK\r\n"):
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


def test_mtk_meta_mode_full_suite_info_adb_reset_and_reboot() -> None:
    transsion_ports = [
        SimpleNamespace(device="COM21", vid=0x2B4C, description="Transsion Meta VCOM", manufacturer="Infinix"),
    ]

    # 1. Read Info (Meta Mode)
    s1 = FakeMetaSerial(b"Infinix-X6831\r\nOK\r\n")
    r_info = mtk_meta_read_info(list_ports_fn=lambda: transsion_ports, open_serial_fn=lambda *_a: s1, wait_s=0.0)
    assert r_info.ok and r_info.port == "COM21"
    assert tuple(s1.written) == MTK_META_INFO_COMMANDS

    # 2. Enable ADB (Meta Mode)
    s2 = FakeMetaSerial(b"OK\r\n")
    r_adb = mtk_meta_enable_adb(list_ports_fn=lambda: transsion_ports, open_serial_fn=lambda *_a: s2, wait_s=0.0)
    assert r_adb.ok and tuple(s2.written) == MTK_META_ADB_COMMANDS

    # 3. Factory Reset (Meta Mode)
    s3 = FakeMetaSerial(b"OK\r\n")
    r_rst = mtk_meta_factory_reset(list_ports_fn=lambda: transsion_ports, open_serial_fn=lambda *_a: s3, wait_s=0.0)
    assert r_rst.ok and tuple(s3.written) == MTK_META_FACTORY_RESET_COMMANDS

    # 4. Exit Meta / Reboot Normal
    s4 = FakeMetaSerial(b"OK\r\n")
    r_reb = mtk_meta_reboot_normal(list_ports_fn=lambda: transsion_ports, open_serial_fn=lambda *_a: s4, wait_s=0.0)
    assert r_reb.ok and tuple(s4.written) == MTK_META_REBOOT_COMMANDS


def test_mtk_engine_transport_switching_and_safe_reset_command() -> None:
    assert is_mtk_command_allowed(("reset",)) is True
    assert is_mtk_command_allowed(("da", "seccfg", "unlock")) is True
    assert is_mtk_command_allowed(("w", "preloader", "bad.bin")) is False

    seen = {"transport": None, "cmds": []}

    class StubBackend:
        writing_enabled = False  # reboot_normal works even in read-only mode!

        def set_transport(self, t: str) -> None:
            seen["transport"] = t

        def run_service_command(self, args: list[str]) -> str:
            seen["cmds"].append(list(args))
            return "Resetting target..."

    eng = MtkEngine(StubBackend())
    eng.set_transport("serial")
    assert seen["transport"] == "serial"
    res = eng.reboot_normal(lambda _l: None)
    assert res.ok and seen["cmds"] == [["reset"]]


def test_200_plus_models_with_strong_transsion_and_mtk_coverage() -> None:
    cat = load_models_db()
    assert len(cat) >= 200, f"Expected >=200 models, got {len(cat)}"
    assert len(cat.search(brand="Infinix")) >= 25
    assert len(cat.search(brand="Tecno")) >= 25
    assert len(cat.search(brand="Itel")) >= 15
    assert len(cat.search(platform="mtk")) >= 120
    # Spot-check key Transsion MTK & SPD models
    assert cat.get("infinix_hot_30i_mtk").platform == "mtk"
    assert cat.get("infinix_hot_30i").platform == "spd"
    assert cat.get("itel_rs4").platform == "mtk"
    assert cat.get("itel_a70").platform == "spd"


def test_ui_isolates_mediatek_into_three_distinct_sections() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from sryatool.core.logbus import LogBus
    from sryatool.core.settings import Settings
    from sryatool.ui.main_window import MainWindow

    _app = QApplication.instance() or QApplication([])
    transports: list[str] = []
    mtk = SimpleNamespace(
        writing_enabled=True,
        cancel_read=lambda: None,
        set_transport=transports.append,
        reboot_normal=lambda cb: SimpleNamespace(ok=True, summary="OK"),
    )
    spd = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None)
    qcom = SimpleNamespace(writing_enabled=True, cancel_read=lambda: None)
    w = MainWindow(
        engines=SimpleNamespace(adb=object(), mtk=mtk, fastboot=object(), spd=spd, qcom=qcom),
        monitor=SimpleNamespace(poll=lambda: []),
        logbus=LogBus(),
        settings=Settings(),
    )
    tools = w.page("device_info")

    # Select Infinix (Transsion) -> all 3 MTK sub-tabs available & isolated in stack; SPD & QCOM hidden!
    w.brands["Infinix"].click()
    assert not tools.mode_buttons["brom"].isHidden()
    assert not tools.mode_buttons["preloader"].isHidden()
    assert not tools.mode_buttons["meta"].isHidden()
    assert tools.branch_stack.currentWidget() is tools.mtk_brom_box
    tools.mode_buttons["preloader"].click()
    assert tools.branch_stack.currentWidget() is tools.mtk_preloader_box
    tools.mode_buttons["meta"].click()
    assert tools.branch_stack.currentWidget() is tools.mtk_meta_box
    assert tools.spd_box.isHidden() and tools.qcom_box.isHidden()

    # Clicking BROM vs Preloader buttons sets the right MTK transport!
    tools._run_mtk_profile("usb", "mtk_erase_frp")
    assert transports[-1] == "usb"
    tools._run_mtk_profile("serial", "mtk_erase_frp")
    assert transports[-1] == "serial"

    # Switch to SPD -> all 3 MTK sections hide cleanly, wait_button isHidden()!
    w.chips["spd"].click()
    assert tools.mtk_brom_box.isHidden()
    assert tools.mtk_preloader_box.isHidden()
    assert tools.mtk_meta_box.isHidden()
    assert tools.wait_button.isHidden()
    assert not tools.spd_box.isHidden()

    # Switch to Samsung (supports Qualcomm) -> QCOM visible, MTK & SPD hidden!
    w.brands["Samsung"].click()
    w.chips["qcom"].click()
    assert not tools.qcom_box.isHidden()
    assert tools.spd_box.isHidden() and tools.mtk_brom_box.isHidden()
    w.close()
