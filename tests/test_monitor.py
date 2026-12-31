import pytest
from sryatool.detect.monitor import UsbMonitor, Connected, Disconnected
from sryatool.core.types import DeviceMode

def test_connect_then_disconnect():
    snaps = [[], [(0x0E8D,0x0003,None)], [(0x0E8D,0x0003,None)], []]
    it = iter(snaps)
    mon = UsbMonitor(enumerate_fn=lambda: next(it))
    assert mon.poll() == []                                    # empty → empty
    ev = mon.poll(); assert ev == [Connected(DeviceMode.MTK_BROM, 0x0E8D, 0x0003)]
    assert mon.poll() == []                                    # unchanged → no event
    assert mon.poll() == [Disconnected(0x0E8D, 0x0003)]

def test_unknown_mode_still_reported_as_unknown():
    it = iter([[(0x1111,0x2222,None)]])
    mon = UsbMonitor(enumerate_fn=lambda: next(it))
    assert mon.poll() == [Connected(DeviceMode.UNKNOWN, 0x1111, 0x2222)]

def test_mode_switch_reports_disconnect_before_connect():
    it = iter([[(0x0E8D,0x2000,None)], [(0x0E8D,0x0003,None)]])
    mon = UsbMonitor(enumerate_fn=lambda: next(it))
    mon.poll()
    assert mon.poll() == [
        Disconnected(0x0E8D, 0x2000),
        Connected(DeviceMode.MTK_BROM, 0x0E8D, 0x0003),
    ]

def test_failed_enumeration_keeps_previous_snapshot():
    snaps = iter([[(0x0E8D,0x0003,None)], OSError("usb"), [(0x0E8D,0x0003,None)]])
    def enumerate_fn():
        snap = next(snaps)
        if isinstance(snap, Exception):
            raise snap
        return snap
    mon = UsbMonitor(enumerate_fn=enumerate_fn)
    mon.poll()
    with pytest.raises(OSError):
        mon.poll()
    assert mon.poll() == []


ADB_IF = ((0xFF, 0x42, 0x01),)


def test_device_identified_by_interface():
    it = iter([[(0x18D1, 0x4EE7, 0, ADB_IF)]])
    mon = UsbMonitor(enumerate_fn=lambda: next(it))
    assert mon.poll() == [Connected(DeviceMode.ADB, 0x18D1, 0x4EE7, 0, ADB_IF)]


def test_present_device_is_reported_again_when_its_interfaces_change_mode():
    cam = ((0x0E, 0x01, 0x00),)  # a video device: still UNKNOWN
    snaps = iter([
        [(1, 2, 0, cam)],
        [(1, 2, 0, ADB_IF)],  # debugging switched on, same ids
        [(1, 2, 0, ())],      # descriptors unreadable: keep what is known
        [(1, 2, 0, ADB_IF)],
    ])
    mon = UsbMonitor(enumerate_fn=lambda: next(snaps))
    assert mon.poll() == [Connected(DeviceMode.UNKNOWN, 1, 2, 0, cam)]
    assert mon.poll() == [Connected(DeviceMode.ADB, 1, 2, 0, ADB_IF)]
    assert mon.poll() == []
    assert mon.poll() == []
