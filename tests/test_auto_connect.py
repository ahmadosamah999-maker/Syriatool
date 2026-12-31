"""AutoConnect: when the program reads a phone by itself."""

import pytest

from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.ui.present import AutoConnect

ADB, BROM, PRELOADER = DeviceMode.ADB, DeviceMode.MTK_BROM, DeviceMode.MTK_PRELOADER


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def auto(clock):
    auto = AutoConnect(clock)
    auto.enabled = True
    return auto


def info(mode, **extra):
    return DeviceInfo(mode=mode, extra=extra)


@pytest.mark.parametrize("mode", [ADB, BROM, PRELOADER,
                                  DeviceMode.SPD_DOWNLOAD, DeviceMode.QUALCOMM_EDL])
def test_a_supported_phone_is_read_as_soon_as_it_appears(auto, mode):
    assert auto.should_read(mode, changed=True)


@pytest.mark.parametrize("mode", [None, DeviceMode.UNKNOWN, DeviceMode.FASTBOOT,
                                  DeviceMode.SAMSUNG_DOWNLOAD])
def test_anything_else_is_left_alone(auto, mode):
    assert not auto.should_read(mode, changed=True)


@pytest.mark.parametrize("mode", [DeviceMode.SPD_DOWNLOAD, DeviceMode.QUALCOMM_EDL])
def test_spd_and_qualcomm_are_read_once_on_appear_not_while_they_stay(auto, mode):
    assert auto.should_read(mode, changed=True)       # the phone just appeared
    assert not auto.should_read(mode, changed=False)  # still there: no repeat read


def test_nothing_happens_while_it_is_off(auto):
    auto.enabled = False
    assert not auto.should_read(BROM, changed=True)


def test_a_phone_that_stays_is_read_once(auto):
    auto.finished(info(ADB))
    assert not auto.should_read(ADB, changed=False)


def test_the_da_coming_up_after_a_read_is_not_a_new_phone(auto, clock):
    auto.finished(info(BROM, hwcode="0x766"))
    clock.now += 2
    assert not auto.should_read(PRELOADER, changed=True)
    clock.now += 60
    assert auto.should_read(BROM, changed=True)


@pytest.mark.parametrize("status", ["unauthorized", "offline"])
def test_an_adb_phone_is_retried_until_it_is_authorized(auto, clock, status):
    auto.finished(info(ADB, status=status))
    assert not auto.should_read(ADB, changed=False)  # not at once
    clock.now += 4
    assert auto.should_read(ADB, changed=False)
    auto.finished(info(ADB))
    clock.now += 4
    assert not auto.should_read(ADB, changed=False)


def test_a_phone_adb_has_not_listed_yet_is_tried_a_few_times(auto, clock):
    reads = 0
    for _ in range(20):
        auto.finished(info(ADB, status="none"))
        clock.now += 4
        if not auto.should_read(ADB, changed=False):
            break
        reads += 1
    assert reads == AutoConnect.MAX_ABSENT


def test_a_mediatek_phone_that_restarts_is_left_to_start(auto, clock):
    auto.expect_restart()
    clock.now += 20  # its preloader shows up on the way to Android
    assert not auto.should_read(PRELOADER, changed=True)
    assert auto.should_read(ADB, changed=True)
    clock.now += 60
    assert auto.should_read(PRELOADER, changed=True)


def test_retrying_gives_up_after_a_while(auto, clock):
    reads = 0
    for _ in range(100):
        auto.finished(info(ADB, status="unauthorized"))
        clock.now += 4
        if not auto.should_read(ADB, changed=False):
            break
        reads += 1
    assert 5 < reads < 40
    assert auto.should_read(ADB, changed=True)  # reconnected: try again


@pytest.mark.parametrize("status", ["error", "cancelled"])
def test_a_failed_or_cancelled_mtk_read_waits_for_the_next_connection(auto, clock, status):
    auto.finished(info(BROM, status=status))
    clock.now += 60
    assert not auto.should_read(BROM, changed=False)
    assert auto.should_read(BROM, changed=True)
