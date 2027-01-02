import copy
import json
from pathlib import Path

import pytest

from sryatool.core.maintenance_profiles import PLATFORMS, load_profiles

SHIPPED = Path(__file__).parent.parent / "config" / "maintenance_profiles.json"


def test_the_shipped_file_holds_the_agreed_tasks():
    found = {p.id for p in load_profiles(str(SHIPPED))}
    assert found == {
        "mtk_erase_frp",
        "mtk_clear_cache",
        "mtk_fix_logo_hang",
        "mtk_unlock_bootloader",
        "mtk_lock_bootloader",
        "spd_erase_frp",
        "spd_clear_cache",
        "spd_reset_data",
        "qcom_erase_frp",
        "qcom_clear_cache",
        "qcom_reset_data",
        "adb_frp_reset",
        "adb_wipe_storage",
        "fastboot_erase_frp",
        "fastboot_erase_config",
        "fastboot_unlock_bootloader",
        "fastboot_getvar_all",
        "fastboot_reboot",
    }


def test_the_build_ships_the_profiles_and_fastboot():
    spec = (SHIPPED.parent.parent / "packaging" / "sryatool.spec").read_text(encoding="utf-8")
    assert "maintenance_profiles.json" in spec and "fastboot.exe" in spec


ERASE = {"id": "e", "label": "L", "description": "D", "platform": "mtk",
         "action_type": "erase", "target_partitions": ["cache"], "requires_input": False}
COMMANDS = {"id": "c", "label": "L", "description": "D", "platform": "fastboot",
            "action_type": "commands", "commands": ["getvar all"], "requires_input": False}


def load(tmp_path, *entries, **sections):
    data = {name: [] for name in PLATFORMS}
    for entry in entries:
        data[entry["platform"]].append(entry)
    data.update(sections)
    path = tmp_path / "p.json"
    path.write_text(json.dumps(data), encoding="utf-8-sig")
    return load_profiles(str(path))


def test_input_is_allowed_where_the_command_has_a_place_for_it(tmp_path):
    [profile] = load(tmp_path, {**COMMANDS, "commands": ["fastboot oem device-info {input}"],
                                "requires_input": True, "timeout": 5})
    assert profile.requires_input and profile.timeout == 5
    assert profile.commands == (("oem", "device-info", "{input}"),)


@pytest.mark.parametrize("base,change", [
    *[(ERASE, {"target_partitions": [name]}) for name in (
        "preloader", "nvram", "nvdata", "protect1", "protect2", "nvcfg", "proinfo",
        "seccfg", "persist", "misc", "")],
    *[(ERASE, {"platform": "spd", "target_partitions": [name]}) for name in (
        "splloader", "uboot", "fixnv1", "fixnv2", "runtimenv1", "runtimenv2", "prodnv")],
    (ERASE, {"target_partitions": []}),
    (ERASE, {"target_partitions": "cache"}),
    (ERASE, {"target_partitions": ["cache", "cache"]}),
    (ERASE, {"target_partitions": ["userdata"]}),  # without metadata, its keys stay
    (ERASE, {"platform": "adb"}),
    (ERASE, {"commands": ["reboot"]}),
    (ERASE, {"requires_input": True}),
    (ERASE, {"requires_input": "yes"}),
    (ERASE, {"action_type": "format"}),
    (ERASE, {"label": " "}),
    (ERASE, {"id": None}),
    (ERASE, {"surprise": 1}),
    (COMMANDS, {"commands": []}),
    (COMMANDS, {"commands": ["flash boot boot.img"]}),
    (COMMANDS, {"commands": ["erase nvram"]}),
    (COMMANDS, {"commands": ["oem device-info {input}"]}),
    (COMMANDS, {"requires_input": True}),
    (COMMANDS, {"timeout": 0}),
    (COMMANDS, {"timeout": True}),
    (COMMANDS, {"platform": "adb", "commands": ["shell sh"]}),
    (COMMANDS, {"platform": "adb", "commands": ["shell service call iphonesubinfo 1"]}),
    (COMMANDS, {"platform": "adb", "commands": ["shell rm /data/system/locksettings.db"]}),
    (COMMANDS, {"platform": "mtk", "commands": ["e nvram"]}),
])
def test_an_unsafe_or_damaged_entry_is_refused(tmp_path, base, change):
    load(tmp_path, copy.deepcopy(base))  # sound without the change
    with pytest.raises(ValueError):
        load(tmp_path, {**base, **change})


def test_ids_are_unique_and_the_section_must_match(tmp_path):
    with pytest.raises(ValueError, match="id"):
        load(tmp_path, ERASE, {**ERASE, "label": "other"})
    with pytest.raises(ValueError, match="platform"):
        load(tmp_path, spd=[ERASE])
    with pytest.raises(ValueError, match="qualcomm"):
        load(tmp_path, qualcomm=[])
    with pytest.raises(ValueError):
        load(tmp_path, mtk={})


def test_tasks_are_shown_in_the_chosen_language(monkeypatch, tmp_path):
    from sryatool.ui import strings
    monkeypatch.setattr(strings, "_language", "en")
    labels = [profile.label for profile in load_profiles(str(SHIPPED))]
    assert all(label.isascii() for label in labels) and "Exit Fastboot" in labels
    path = tmp_path / "p.json"
    path.write_text(json.dumps({"mtk": [ERASE]}), encoding="utf-8")  # no English text
    assert load_profiles(str(path))[0].label == "L"
