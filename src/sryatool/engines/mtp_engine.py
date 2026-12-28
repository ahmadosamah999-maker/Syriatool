"""Basic details of a running phone over MTP, for when USB debugging is off.

MTP gives the phone's name and maker; Android's version and build need ADB. It has
no command that restarts a phone, so nothing here does.
"""

import subprocess

from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.detect.pnp import PnpDevices


class MtpEngine:
    def __init__(self, devices: PnpDevices):
        self._devices = devices

    def read_info(self) -> DeviceInfo:
        """``extra["status"]`` is set if there is not exactly one phone to read."""
        info = DeviceInfo(mode=DeviceMode.MTP)
        try:
            phones = [phone for phone in self._devices.portable() if phone.working]
        except subprocess.TimeoutExpired:
            info.extra["status"] = "timeout"
            return info
        if len(phones) != 1:
            info.extra["status"] = "mtp_several" if phones else "mtp_none"
            return info
        phone, = phones
        info.brand, info.model = phone.maker or None, phone.name or None
        info.extra["usb"] = phone.ids
        return info
