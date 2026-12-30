"""SoC -> platform recognition, incl. newer Unisoc chips (pure, no Qt)."""
import pytest

from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.ui.present import platform_from_adb_info


def _info(chipset="", soc_platform=""):
    return DeviceInfo(mode=DeviceMode.ADB, chipset=chipset,
                      extra={"soc_platform": soc_platform})


@pytest.mark.parametrize("chip", ["T615", "T616", "T618", "T620", "T760", "T820"])
def test_bare_unisoc_socs_are_spd(chip):
    # Even without the "Unisoc" prefix, the bare chip name routes to SPD.
    assert platform_from_adb_info(_info(chipset=chip)) == "spd"


def test_unisoc_prefixed_and_existing_still_spd():
    assert platform_from_adb_info(_info(chipset="Unisoc T760")) == "spd"
    assert platform_from_adb_info(_info(chipset="T606")) == "spd"


def test_mtk_and_qcom_unaffected():
    assert platform_from_adb_info(_info(chipset="MT6769")) == "mtk"
    assert platform_from_adb_info(_info(chipset="SM6375")) == "qcom"
    assert platform_from_adb_info(_info(chipset="SM7325")) == "qcom"


def test_unknown_soc_is_none():
    assert platform_from_adb_info(_info(chipset="Exynos 1330")) is None
