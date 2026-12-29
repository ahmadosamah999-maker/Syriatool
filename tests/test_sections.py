"""Which section and branch the window opens, and what each one may offer."""

import pytest

from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.detect.monitor import Connected
from sryatool.ui.sections import BRANCHES, SECTIONS, TABS, place_for, section_of

ADB, MTP, FASTBOOT = DeviceMode.ADB, DeviceMode.MTP, DeviceMode.FASTBOOT


def test_the_map_is_the_agreed_one():
    phone = ("mtk", "fastboot", "adb")
    assert list(SECTIONS) == ["samsung", "mediatek", "spd", "services", "whatsapp"]
    assert BRANCHES == {"samsung": phone, "mediatek": phone, "spd": ("spd",),
                        "services": (), "whatsapp": ()}
    assert TABS == {"mtk": ("service", "backup", "mtk_flash"),
                    "fastboot": ("service", "fastboot_flash")}


@pytest.mark.parametrize("mode, vid, current, place", [
    (ADB, 0x04E8, "mediatek", ("samsung", "adb")),
    (MTP, 0x04E8, "spd", ("samsung", "adb")),
    (ADB, 0x0E8D, "samsung", ("mediatek", "adb")),
    # An SPD phone that is running is an ADB phone; only download mode is SPD.
    (ADB, 0x1782, "spd", ("mediatek", "adb")),
    (DeviceMode.SPD_DOWNLOAD, 0x1782, "samsung", ("spd", "spd")),
    # These ids are the chip's, not the brand's, so the technician's choice stays.
    (DeviceMode.MTK_BROM, 0x0E8D, "samsung", ("samsung", "mtk")),
    (DeviceMode.MTK_PRELOADER, 0x0E8D, "services", ("mediatek", "mtk")),
    (FASTBOOT, 0x18D1, "samsung", ("samsung", "fastboot")),
    (FASTBOOT, 0x18D1, "whatsapp", ("mediatek", "fastboot")),
    # WhatsApp works on a running phone: plugging one in must not leave it.
    (ADB, 0x04E8, "whatsapp", None),
    (MTP, 0x0E8D, "whatsapp", None),
    (DeviceMode.UNKNOWN, 0x04E8, "spd", None),
    (DeviceMode.QUALCOMM_EDL, 0x05C6, "samsung", None),
])
def test_a_connected_phone_opens_its_place(mode, vid, current, place):
    assert place_for(Connected(mode, vid, 1), current) == place


@pytest.mark.parametrize("brand, model, section", [
    ("samsung", "SM-A145P", "samsung"), ("TECNO", "TECNO KL4", "mediatek"),
    ("Infinix", "X6525", "mediatek"), ("Itel", "itel A665L", "mediatek"),
    ("Xiaomi", "2201117TG", None), (None, None, None), ("Digitel", "D1", None)])
def test_the_brand_that_was_read_chooses_the_section(brand, model, section):
    assert section_of(DeviceInfo(ADB, brand=brand, model=model)) == section
