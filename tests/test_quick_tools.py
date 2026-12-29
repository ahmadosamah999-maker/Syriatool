"""quick_tools.json: the buttons of the Quick Service page."""

import json
from pathlib import Path

import pytest

from sryatool.core.quick_tools import find_tools_file, load_tools

ROOT = Path(__file__).parent.parent
SHIPPED = ROOT / "config" / "quick_tools.json"

ERASE = {"tab": "mtk", "label": "Wipe", "type": "erase", "partitions": ["cache"]}
BACKUP = {"tab": "mtk", "label": "Backup", "type": "backup", "partitions": ["nvram"]}
CMD = {"tab": "adb", "label": "Reboot", "type": "cmd", "commands": ["adb reboot"]}


def load(tmp_path, *entries):
    path = tmp_path / "quick_tools.json"
    path.write_text(json.dumps(entries), encoding="utf-8-sig")  # as Notepad may save it
    return load_tools(str(path))


def test_the_shipped_file_is_valid_and_fills_every_tab():
    tools, problems = load_tools(str(SHIPPED))
    assert problems == []
    assert {t.platform for t in tools} == {"mtk", "spd", "adb", "fastboot"}
    assert {"Read Info", "Backup NV", "Wipe Cache"} <= {t.label for t in tools}
    erased = {name for t in tools if t.action_type == "erase" for name in t.target_partitions}
    assert erased == {"cache", "userdata", "metadata"}


def test_each_type_becomes_a_task(tmp_path):
    tools, problems = load(tmp_path, ERASE, BACKUP, CMD)
    assert problems == []
    assert [(t.platform, t.action_type) for t in tools] == [
        ("mtk", "erase"), ("mtk", "backup"), ("adb", "commands")]
    assert tools[1].target_partitions == ("nvram",)
    assert tools[2].commands == (("reboot",),)
    assert len({t.id for t in tools}) == 3


def test_input_replaces_its_placeholder(tmp_path):
    [tool], _ = load(tmp_path, {**CMD, "commands": ["shell getprop {INPUT}"], "needs_input": True})
    assert tool.requires_input and tool.commands == (("shell", "getprop", "{input}"),)


def test_one_bad_button_is_named_and_the_others_still_load(tmp_path):
    tools, problems = load(tmp_path, ERASE, {**CMD, "label": "Bad", "commands": ["shell sh"]}, CMD)
    assert [t.label for t in tools] == ["Wipe", "Reboot"]
    assert len(problems) == 1 and "Bad" in problems[0] and "shell sh" in problems[0]


@pytest.mark.parametrize("tab,name", [
    *[("mtk", n) for n in ("preloader", "nvram", "nvdata", "protect1", "protect2", "nvcfg",
                           "proinfo", "seccfg", "frp", "persist", "NVRAM", "nvram_a")],
    *[("spd", n) for n in ("splloader", "uboot", "fixnv1", "fixnv2", "runtimenv1",
                           "runtimenv2", "prodnv", "l_fixnv1_a", "frp", "persist")]])
def test_guarded_and_lock_partitions_can_not_be_erased(tmp_path, tab, name):
    tools, problems = load(tmp_path, {**ERASE, "tab": tab, "partitions": ["cache", name]})
    assert tools == [] and name in problems[0]


@pytest.mark.parametrize("entry", [
    "text",
    {**CMD, "tab": "qualcomm"},
    {**CMD, "type": "shell"},
    {**CMD, "label": " "},
    {**CMD, "commands": []},
    {**CMD, "commands": "adb reboot"},
    {**CMD, "needs_input": True},  # nowhere to put it
    {**CMD, "needs_input": "yes"},
    {**CMD, "commands": ["shell getprop {INPUT}"]},  # would not be asked for
    {**CMD, "partitions": ["cache"]},
    {**CMD, "timeout": 0},
    {**CMD, "tab": "mtk"},
    {**ERASE, "tab": "fastboot"},
    {**BACKUP, "tab": "adb"},
    {**BACKUP, "partitions": []},
    {**BACKUP, "partitions": ["../x"]},
    {**BACKUP, "partitions": ["nvram", "nvram"]},
    {**BACKUP, "needs_input": True},
    {**BACKUP, "tab": "spd", "partitions": ["all"]},  # words that spd_dump treats specially
    {**BACKUP, "tab": "spd", "partitions": ["preset_modem"]},
    {**BACKUP, "tab": "spd", "partitions": ["12"]},
    {**BACKUP, "tab": "spd", "partitions": ["userdata"]},
    {**CMD, "tab": "fastboot", "commands": ["flash boot boot.img"]},
    {**CMD, "tab": "fastboot", "commands": ["erase frp"]},
    {**CMD, "tab": "fastboot", "commands": ["flashing unlock"]},
    {**CMD, "commands": ["shell settings put secure user_setup_complete 1"]},
    {**CMD, "commands": ["shell getprop; reboot"]},
])
def test_an_unusable_button_is_left_out(tmp_path, entry):
    tools, problems = load(tmp_path, entry)
    assert tools == [] and len(problems) == 1


@pytest.mark.parametrize("text", ["", "{", '{"mtk": []}'])
def test_a_damaged_file_raises(tmp_path, text):
    path = tmp_path / "q.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        load_tools(str(path))


def test_the_file_beside_the_program_wins_and_is_never_overwritten(tmp_path):
    (tmp_path / "quick_tools.json").write_text("mine", encoding="utf-8")
    path = find_tools_file(str(tmp_path), str(SHIPPED))
    assert Path(path) == tmp_path / "quick_tools.json"
    assert Path(path).read_text(encoding="utf-8") == "mine"


def test_a_missing_file_is_created_from_the_built_in_one(tmp_path):
    path = find_tools_file(str(tmp_path), str(SHIPPED))
    assert Path(path) == tmp_path / "quick_tools.json"
    assert load_tools(path)[0]


def test_the_built_in_file_is_used_where_the_program_can_not_write(tmp_path):
    assert find_tools_file(str(tmp_path / "missing"), str(SHIPPED)) == str(SHIPPED)


def test_the_build_ships_the_default_and_the_installer_keeps_an_edited_one():
    spec = (ROOT / "packaging" / "sryatool.spec").read_text(encoding="utf-8")
    iss = (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8")
    assert "quick_tools.json" in spec
    assert 'Excludes: "\\quick_tools.json"' in iss
    [line] = [x for x in iss.splitlines() if x.startswith('Source: "..\\dist\\Syriatool\\quick_tools.json"')]
    assert "onlyifdoesntexist" in line


def test_no_loader_or_tool_is_in_the_repository():
    import subprocess
    listed = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True)
    if listed.returncode:
        pytest.skip("not a git checkout")
    bad = (".exe", ".dll", ".bin", ".img", ".pac")
    assert [f for f in listed.stdout.splitlines() if f.lower().endswith(bad)] == []


def test_an_unedited_older_default_is_replaced_but_an_edited_one_is_kept(tmp_path, monkeypatch):
    import hashlib

    from sryatool.core import quick_tools
    path = tmp_path / "quick_tools.json"
    path.write_text(json.dumps([CMD]), encoding="utf-8")
    find_tools_file(str(tmp_path), str(SHIPPED))
    assert len(load_tools(str(path))[0]) == 1  # not one of ours, so it stays
    digest = hashlib.sha256(json.dumps([CMD], sort_keys=True).encode()).hexdigest()
    monkeypatch.setattr(quick_tools, "_OLD_DEFAULTS", {digest})
    find_tools_file(str(tmp_path), str(SHIPPED))
    assert path.read_bytes() == SHIPPED.read_bytes()
