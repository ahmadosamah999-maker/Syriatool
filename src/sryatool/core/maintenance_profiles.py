"""The tasks of the maintenance page, read from config/maintenance_profiles.json.

Anyone can edit that file, so it decides nothing about safety: an entry loads only if
the engines' own rules accept every partition and command in it. The engines check
again before they act.
"""

import json
from dataclasses import dataclass

from sryatool.engines import adb_engine, fastboot_engine
from sryatool.engines.mtk_engine import is_mtk_command_allowed, wipe_problem
from sryatool.ui.strings import is_rtl

PLATFORMS = ("mtk", "spd", "qcom", "adb", "fastboot")

_COMMAND_RULES = {
    "adb": adb_engine.is_allowed,
    "fastboot": fastboot_engine.is_allowed,
    "mtk": is_mtk_command_allowed,
}
_ERASE_PLATFORMS = ("mtk", "spd", "qcom")
_COMMON = {"id", "label", "description", "label_en", "description_en",
           "platform", "action_type", "requires_input"}
_FIELDS = {"erase": _COMMON | {"target_partitions"},
           "commands": _COMMON | {"commands", "timeout"}}


@dataclass(frozen=True)
class Profile:
    id: str
    label: str
    description: str
    platform: str  # one of PLATFORMS
    action_type: str  # "erase" (mtk, spd) or "commands" (adb, fastboot)
    target_partitions: tuple[str, ...] = ()
    commands: tuple[tuple[str, ...], ...] = ()  # arguments, one tuple per step
    requires_input: bool = False  # ask for the value of fastboot_engine.INPUT
    timeout: float = adb_engine.DEFAULT_TASK_TIMEOUT  # seconds for each command


def load_profiles(path: str) -> list[Profile]:
    """Read the whole file; OSError or ValueError if any of it is unusable."""
    with open(path, encoding="utf-8-sig") as handle:  # Notepad may add a BOM
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("expected one list of tasks per platform")
    unknown = sorted(set(data) - set(PLATFORMS))
    if unknown:
        raise ValueError(f"unknown platform: {', '.join(unknown)}")
    profiles = []
    for platform in PLATFORMS:
        entries = data.get(platform, [])
        if not isinstance(entries, list):
            raise ValueError(f"{platform}: must be a list")
        profiles += [_to_profile(platform, number, entry)
                     for number, entry in enumerate(entries, start=1)]
    ids = [profile.id for profile in profiles]
    repeated = sorted({i for i in ids if ids.count(i) > 1})
    if repeated:
        raise ValueError(f"id used more than once: {', '.join(repeated)}")
    return profiles


def _to_profile(platform: str, number: int, entry) -> Profile:
    def check(good: bool, problem: str) -> None:
        if not good:
            raise ValueError(f"{platform} task {number}: {problem}")

    check(isinstance(entry, dict), "must be an object")
    action = entry.get("action_type")
    allowed = (
        ("erase", "commands") if platform == "mtk"
        else ("erase",) if platform in _ERASE_PLATFORMS
        else ("commands",)
    )
    check(action in allowed, "action_type must be one of: " + ", ".join(allowed))
    unknown = sorted(set(entry) - _FIELDS[action])
    check(not unknown, f"unexpected field: {', '.join(unknown)}")
    check(entry.get("platform") == platform, "platform differs from its section")
    for name in ("id", "label", "description"):
        value = entry.get(name)
        check(isinstance(value, str) and bool(value.strip()), f"{name} is missing")
    for name in ("label", "description"):  # the English text is optional
        value = entry.get(f"{name}_en", entry[name])
        check(isinstance(value, str) and bool(value.strip()), f"{name}_en must be text")
    requires_input = entry.get("requires_input")
    check(isinstance(requires_input, bool), "requires_input must be true or false")
    label, description = (
        entry[name] if is_rtl() else entry.get(f"{name}_en", entry[name])
        for name in ("label", "description"))
    common = (entry["id"].strip(), label.strip(), description.strip(), platform, action)

    key = "target_partitions" if action == "erase" else "commands"
    items = entry.get(key)
    check(isinstance(items, list) and bool(items)
          and all(isinstance(item, str) for item in items),
          f"{key} must be a list of texts")

    if action == "erase":
        check(not requires_input, "erasing takes no input")
        check(len(set(items)) == len(items), "a partition is listed twice")
        problem = wipe_problem(items, platform)
        check(problem is None, str(problem))
        return Profile(*common, target_partitions=tuple(items))

    timeout = entry.get("timeout", adb_engine.DEFAULT_TASK_TIMEOUT)
    check(type(timeout) in (int, float) and 0 < timeout <= adb_engine.MAX_TASK_TIMEOUT,
          f"timeout must be 1 to {adb_engine.MAX_TASK_TIMEOUT} seconds")
    commands = []
    for line in items:
        words = line.split()
        command = tuple(words[1:] if words[:1] == [platform] else words)
        check(_COMMAND_RULES[platform](command), f"command not allowed: {line!r}")
        commands.append(command)
    check(requires_input == any(fastboot_engine.INPUT in c for c in commands),
          f"requires_input must be true exactly when a command has {fastboot_engine.INPUT}")
    return Profile(*common, commands=tuple(commands), requires_input=requires_input,
                   timeout=timeout)
