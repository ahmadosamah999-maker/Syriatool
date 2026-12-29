"""Names and drivers from Windows, and the phone details read over MTP."""

import sys
import time
from dataclasses import replace

import pytest

from sryatool.core.types import DeviceMode
from sryatool.detect.pnp import PnpDevices, UsbDevice, ids_of, read_devices
from sryatool.engines.mtp_engine import MtpEngine
from sryatool.ui.present import driver_lines, info_lines, port_lines
from sryatool.ui.strings import tr

PHONE = UsbDevice("TECNO KL4", "TECNO", "WPD", "Microsoft", "10.0.22621.1", True, "0E8D:201D")
PORT = UsbDevice("MediaTek USB Port (COM5)", "MTK", "Ports", "MTK", "3.0", True, "0E8D:2000")
MOUSE = UsbDevice("USB Input Device", "", "HIDClass", "Microsoft", "1", True, "046D:C077")


def windows(*devices):
    return PnpDevices(read=lambda: [("id", device) for device in devices])


def test_one_phone_gives_its_name_maker_and_ids():
    info = MtpEngine(windows(PHONE, MOUSE), wait=0).read_info()
    assert (info.mode, info.brand, info.model) == (DeviceMode.MTP, "TECNO", "TECNO KL4")
    text = "\n".join(info_lines(info))
    assert "TECNO KL4" in text and "0E8D:201D" in text


@pytest.mark.parametrize("devices, status", [
    ((), "mtp_none"), ((MOUSE,), "mtp_none"), ((replace(PHONE, working=False),), "mtp_none"),
    ((PHONE, replace(PHONE, name="x")), "mtp_several")])
def test_anything_else_says_why(devices, status):
    info = MtpEngine(windows(*devices), wait=0).read_info()
    assert info.extra["status"] == status and info_lines(info) == [tr(f"status_{status}")]


def test_a_driver_that_starts_a_moment_later_is_waited_for():
    answers = iter([[], [("id", PHONE)]])
    engine = MtpEngine(PnpDevices(read=lambda: next(answers)), wait=5)
    assert engine.read_info().model == "TECNO KL4"


def test_each_question_gets_only_its_devices():
    devices = windows(PHONE, PORT, MOUSE)
    assert devices.drivers(0x0E8D, 0x2000) == [PORT]
    assert devices.portable() == [PHONE]
    assert devices.ports() == [PHONE, PORT]  # MediaTek without a driver has no class
    assert ids_of("USB\\VID_04E8&PID_6860&MI_01\\6&1a") == "04E8:6860"


@pytest.mark.parametrize("ids, fix", [
    ("04E8:6860", "samsung"), ("0E8D:0003", "mtk"), ("1782:4D00", "spd"), ("1:2", "other")])
def test_a_missing_driver_is_named_with_the_one_to_install(ids, fix):
    (working, line), = driver_lines([UsbDevice("", "", "", "", "", False, ids)])
    assert not working and tr("driver_missing") in line and ids in line
    assert line.splitlines()[1] == tr(f"fix_driver_{fix}")


def test_driver_lines_name_the_driver():
    assert driver_lines([PHONE]) == [
        (True, f"{tr('driver')}: TECNO KL4 — Microsoft 10.0.22621.1")]
    assert driver_lines([]) == [(False, tr("driver_unknown"))]
    assert driver_lines([PHONE, PHONE]) == driver_lines([PHONE])


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows itself")
def test_windows_answers_at_once_with_names_and_drivers():
    started = time.monotonic()
    found = [device for name in ("USB", "PCI", "ACPI", "ROOT", "SWD", "VMBUS")
             for _instance, device in read_devices(name)]
    assert time.monotonic() - started < 5
    assert any(d.name and d.kind and d.provider and d.version and d.working for d in found)


@pytest.mark.skipif(sys.platform == "win32", reason="this is not Windows")
def test_only_windows_can_be_asked():
    with pytest.raises(OSError):
        read_devices()


def test_port_lines_name_the_port_or_the_missing_driver():
    good = UsbDevice("MediaTek USB Port (COM5)", "MTK", "Ports", "MTK", "3.0", True, "0E8D:2000")
    bad = UsbDevice("SPRD U2S Diag", "", "Ports", "", "", False, "1782:4D00")
    assert port_lines([good]) == [(True, f"{tr('scan_done')}: MediaTek USB Port (COM5)")]
    (working, line), = port_lines([bad])
    assert not working and tr("driver_missing") in line and "1782:4D00" in line
    assert port_lines([]) == [(False, tr("no_port"))]
