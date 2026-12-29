"""Basic details of a running phone over MTP, for when USB debugging is off.

MTP gives the phone's name and maker; Android's version and build need ADB. It has
no command that restarts a phone, so nothing here does.
"""

import time

from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.detect.pnp import PnpDevices


class MtpEngine:
    def __init__(self, devices: PnpDevices, wait: float = 6):
        self._devices = devices
        self._wait = wait  # seconds; Windows starts the driver after the phone appears

    def read_info(self) -> DeviceInfo:
        """``extra["status"]`` is set if there is not exactly one phone to read."""
        info = DeviceInfo(mode=DeviceMode.MTP)
        deadline = time.monotonic() + self._wait
        while not (phones := [p for p in self._devices.portable() if p.working]):
            if time.monotonic() >= deadline:
                break
            time.sleep(0.5)
        if len(phones) != 1:
            info.extra["status"] = "mtp_several" if phones else "mtp_none"
            return info
        phone, = phones
        info.brand, info.model = phone.maker or None, phone.name or None
        info.extra["usb"] = phone.ids
        return info
