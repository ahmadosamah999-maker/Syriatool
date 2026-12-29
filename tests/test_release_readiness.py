"""Release readiness checks: version sync, configs, notices, and packaging spec."""

import json
from pathlib import Path

from sryatool.core.maintenance_profiles import load_profiles
from sryatool.core.types import DeviceMode
from sryatool.engines.spd_backend import normalize_hex_addr
from sryatool.ui import strings

ROOT = Path(__file__).parents[1]


def test_third_party_notices_have_no_unfilled_placeholders():
    notices = (ROOT / "packaging" / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
    assert "[REPLACE" not in notices
    assert "spreadtrum_flash" in notices


def test_usb_devices_database_is_valid_json_with_valid_modes():
    data = json.loads((ROOT / "config" / "usb_devices.json").read_text(encoding="utf-8"))
    assert data["vendors"] and data["flash_modes"]
    for entry in data["flash_modes"]:
        assert int(entry["vid"], 16) > 0 and int(entry["pid"], 16) >= 0
        assert DeviceMode[entry["mode"]]


def test_spd_profiles_presets_have_valid_hex_addresses():
    data = json.loads((ROOT / "loaders" / "spd_profiles.json").read_text(encoding="utf-8"))
    assert data["presets"]
    for preset in data["presets"]:
        assert preset["chip"]
        assert normalize_hex_addr(preset["fdl1_addr"]).startswith("0x")
        assert normalize_hex_addr(preset["fdl2_addr"]).startswith("0x")


def test_maintenance_profiles_load_in_both_arabic_and_english(monkeypatch):
    path = str(ROOT / "config" / "maintenance_profiles.json")
    for lang in ("ar", "en"):
        monkeypatch.setattr(strings, "_language", lang)
        profiles = load_profiles(path)
        assert len(profiles) >= 14
        assert all(p.label and p.description for p in profiles)


def test_spec_bundles_configs_loaders_drivers_and_spd():
    spec = (ROOT / "packaging" / "sryatool.spec").read_text(encoding="utf-8")
    for token in ("maintenance_profiles.json", "usb_devices.json", "fastboot.exe",
                  "spd_dump.exe", "_collect_tree"):
        assert token in spec
