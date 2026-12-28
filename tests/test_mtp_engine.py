"""Names and drivers from Windows, and the phone details read over MTP."""

import json
import subprocess
import sys

import pytest

from sryatool.core.types import DeviceMode
from sryatool.detect.pnp import PnpDevices, UsbDevice
from sryatool.engines.mtp_engine import MtpEngine
from sryatool.ui.present import driver_lines, info_lines, port_lines
from sryatool.ui.strings import tr

PHONE = {"name": "TECNO KL4", "maker": "TECNO", "kind": "WPD", "status": "OK",
         "id": "USB\\VID_0E8D&PID_201D&MI_00\\6&1A2B", "provider": "Microsoft",
         "version": "10.0.22621.1"}


class PowerShell:
    def __init__(self, answer, stderr=""):
        self.answer = answer if isinstance(answer, (str, Exception)) else json.dumps(answer)
        self.stderr, self.scripts = stderr, []

    def __call__(self, cmd, **kwargs):
        self.scripts.append(cmd[-1])
        if isinstance(self.answer, Exception):
            raise self.answer
        return subprocess.CompletedProcess(cmd, 0, self.answer, self.stderr)


def read(answer):
    return MtpEngine(PnpDevices(run=PowerShell(answer))).read_info()


def test_one_phone_gives_its_name_maker_and_ids():
    info = read([PHONE])
    assert (info.mode, info.brand, info.model) == (DeviceMode.MTP, "TECNO", "TECNO KL4")
    text = "\n".join(info_lines(info))
    assert "TECNO KL4" in text and "0E8D:201D" in text


@pytest.mark.parametrize("answer, status", [
    ([], "mtp_none"), ("", "mtp_none"), ([PHONE, {**PHONE, "name": "x"}], "mtp_several"),
    ([{**PHONE, "status": "Error"}], "mtp_none"),
    (subprocess.TimeoutExpired("powershell", 1), "timeout")])
def test_anything_else_says_why(answer, status):
    info = read(answer)
    assert info.extra["status"] == status and info_lines(info) == [tr(f"status_{status}")]


def test_an_unreadable_answer_is_an_error_not_an_empty_list():
    with pytest.raises(RuntimeError, match="broken"):
        PnpDevices(run=PowerShell("nonsense", "broken")).portable()


def test_only_the_ids_asked_for_are_queried():
    shell = PowerShell([PHONE])
    PnpDevices(run=shell).drivers(0x0E8D, 0x0003)
    assert r"'USB\VID_0E8D&PID_0003*'" in shell.scripts[0]
    assert "{{" not in shell.scripts[0]


def test_driver_lines_name_the_driver_or_say_it_is_missing():
    good, bad = PnpDevices(run=PowerShell(
        [PHONE, {**PHONE, "name": "", "status": "Error", "provider": "", "version": ""}]
    )).drivers(1, 2)
    assert driver_lines([good]) == [(True, f"{tr('driver')}: TECNO KL4 — Microsoft 10.0.22621.1")]
    (working, line), = driver_lines([bad])
    assert not working and tr("driver_missing") in line and "0E8D:201D" in line
    assert driver_lines([]) == [(False, tr("driver_unknown"))]
    assert driver_lines([good, good]) == driver_lines([good])  # one line for each driver


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows itself")
def test_the_real_powershell_understands_the_script():
    devices = PnpDevices(timeout=120)
    assert isinstance(devices.portable(), list)
    result = subprocess.run(["powershell", "-NoProfile", "-Command",
                             "(Get-PnpDevice -PresentOnly | Select-Object -First 1).InstanceId"],
                            capture_output=True, text=True, timeout=120)
    first = devices._query(result.stdout.strip().replace("[", "`[") or "*")
    assert first and all(isinstance(device.name, str) for device in first)


def test_ports_asks_windows_for_com_mediatek_and_spd():
    shell = PowerShell([{**PHONE, "name": "MediaTek USB Port (COM5)", "kind": "Ports"}])
    ports = PnpDevices(run=shell).ports()
    assert ports and "COM5" in ports[0].name
    script = shell.scripts[0]
    assert "Ports" in script and "VID_0E8D" in script and "VID_1782" in script


def test_port_lines_name_the_port_or_the_missing_driver():
    good = UsbDevice("MediaTek USB Port (COM5)", "MTK", "Ports", "MTK", "3.0", True, "0E8D:2000")
    bad = UsbDevice("SPRD U2S Diag", "", "Ports", "", "", False, "1782:4D00")
    assert port_lines([good]) == [(True, f"{tr('scan_done')}: MediaTek USB Port (COM5)")]
    (working, line), = port_lines([bad])
    assert not working and tr("driver_missing") in line and "1782:4D00" in line
    assert port_lines([]) == [(False, tr("no_port"))]
