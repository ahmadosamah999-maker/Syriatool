"""The buttons of the Quick Service page, read from quick_tools.json.

The file is a list, one object per button:

    {"tab": "mtk" | "spd" | "adb" | "fastboot", "label": "...",
     "type": "erase" | "backup" | "cmd",
     "partitions": [...]            for erase and backup (mtk, spd)
     "commands": [...],             for cmd (adb, fastboot), run in this order
     "needs_input": true,           for cmd: ask for a text to put where {INPUT} is
     "timeout": 15}                 for cmd, optional: seconds for each command

Anyone can edit it, so it decides nothing about safety:
a button loads only if the engines' own rules accept all of it, and the engines check
again before they act.
"""

import hashlib
import json
import os
import re
import shutil

from sryatool.core.maintenance_profiles import COMMAND_RULES, PLATFORMS, Profile
from sryatool.engines import adb_engine
from sryatool.engines.mtk_engine import wipe_problem
from sryatool.engines.spd_backend import readable_name

FILE_NAME = "quick_tools.json"
PLACEHOLDER = "{INPUT}"

_FIELDS = {"erase": {"partitions"}, "backup": {"partitions"},
           "cmd": {"commands", "needs_input", "timeout"}}
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")


# Defaults of earlier versions; they repeated what the program has buttons for.
_OLD_DEFAULTS = frozenset({
    "fb97156f6cedd7212710187fd040194246f4f296dcf771700562fb9f92be00c2",
    "c1b56f09910ba09d7175e652dca929fd16eb90927f11dc0a0bd5e5bcfffac45b"})


def _is_old_default(path: str) -> bool:
    try:
        with open(path, encoding="utf-8-sig") as handle:
            text = json.dumps(json.load(handle), sort_keys=True)
    except (OSError, ValueError):
        return False
    return hashlib.sha256(text.encode()).hexdigest() in _OLD_DEFAULTS


def find_tools_file(program_dir: str, built_in: str) -> str:
    """The technician's file beside the program, created from the built-in one.

    An earlier default that nobody edited is replaced. Where writing is not possible,
    the built-in file itself.
    """
    path = os.path.join(program_dir, FILE_NAME)
    if not os.path.isfile(path) or _is_old_default(path):
        try:
            shutil.copyfile(built_in, path)
        except OSError:
            return built_in
    return path


def load_tools(path: str) -> tuple[list[Profile], list[str]]:
    """The usable buttons, and why each of the others was left out.

    OSError or ValueError if the file can't be read as a list at all.
    """
    with open(path, encoding="utf-8-sig") as handle:  # Notepad may add a BOM
        data = json.load(handle)
    if not isinstance(data, list):
        raise ValueError("expected a list of buttons")
    tools, problems = [], []
    for number, entry in enumerate(data, start=1):
        try:
            tools.append(_to_profile(number, entry))
        except ValueError as exc:
            label = entry.get("label") if isinstance(entry, dict) else None
            problems.append(f"{number} ({label or '—'}): {exc}")
    return tools, problems


def _check(good: bool, problem: str) -> None:
    if not good:
        raise ValueError(problem)


def _to_profile(number: int, entry) -> Profile:
    _check(isinstance(entry, dict), "must be an object")
    tab, kind, label = entry.get("tab"), entry.get("type"), entry.get("label")
    _check(tab in PLATFORMS, f"tab must be one of: {', '.join(PLATFORMS)}")
    _check(isinstance(label, str) and bool(label.strip()), "label is missing")
    kinds = ("cmd",) if tab in COMMAND_RULES else ("erase", "backup")
    _check(kind in kinds, f"type must be {' or '.join(kinds)} in the {tab} tab")
    unknown = sorted(set(entry) - {"tab", "type", "label"} - _FIELDS[kind])
    _check(not unknown, f"unexpected field: {', '.join(unknown)}")
    common = (f"{tab}:{number}", label.strip(), "", tab)

    key = "commands" if kind == "cmd" else "partitions"
    items = entry.get(key)
    _check(isinstance(items, list) and bool(items)
           and all(isinstance(item, str) for item in items),
           f"{key} must be a list of texts")
    if kind == "cmd":
        return _commands(common, entry, items)

    _check(len(set(items)) == len(items), "a partition is listed twice")
    if kind == "erase":
        problem = wipe_problem(items, tab)
        _check(problem is None, str(problem))
    else:
        rule = readable_name if tab == "spd" else _NAME.fullmatch
        bad = [name for name in items if not rule(name)]
        _check(not bad, f"can't be backed up: {', '.join(map(repr, bad))}")
    return Profile(*common, kind, target_partitions=tuple(items))


def _commands(common, entry: dict, lines: list[str]) -> Profile:
    tab = common[-1]
    needs_input = entry.get("needs_input", False)
    _check(isinstance(needs_input, bool), "needs_input must be true or false")
    timeout = entry.get("timeout", adb_engine.DEFAULT_TASK_TIMEOUT)
    _check(type(timeout) in (int, float) and 0 < timeout <= adb_engine.MAX_TASK_TIMEOUT,
           f"timeout must be 1 to {adb_engine.MAX_TASK_TIMEOUT} seconds")
    commands = []
    for line in lines:
        words = line.replace(PLACEHOLDER, adb_engine.INPUT).split()
        command = tuple(words[1:] if words[:1] == [tab] else words)
        _check(COMMAND_RULES[tab](command), f"command not allowed: {line!r}")
        commands.append(command)
    _check(needs_input == any(adb_engine.INPUT in command for command in commands),
           f"needs_input must be true exactly when a command has {PLACEHOLDER}")
    return Profile(*common, "commands", commands=tuple(commands), requires_input=needs_input,
                   timeout=timeout)
