"""The technician's own DA, preloader and auth files, chosen by the phone's chip.

``compatibility.json`` says which files go with which chip. SryaTool ships it empty
and never ships the files. No Qt here: mtk.exe uses this module too.
"""

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass, field

from sryatool.core.chips import codes_of, normalize_platform, same_chip

INDEX_NAME = "compatibility.json"
ROLES = ("da", "preloader", "auth")
_FIELDS = {"hw_code", "platform", "models", "note", "sha256", *ROLES}
_SHA256 = re.compile(r"[0-9a-f]{64}")


class LoaderError(Exception):
    """``code`` is "index", "ambiguous", "none", "damaged" or "unsupported"."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


@dataclass(frozen=True)
class LoaderEntry:
    hw_codes: frozenset[int]
    files: dict[str, str]  # role -> absolute path
    models: tuple[str, ...] = ()  # empty: any model with this chip
    sha256: dict[str, str] = field(default_factory=dict)


def ensure_folder(folder: str, template: str) -> str:
    """Create the technician's folder from ``template``; return its index path."""
    os.makedirs(folder, exist_ok=True)
    for name in sorted(os.listdir(template)):
        target = os.path.join(folder, name)
        if not os.path.exists(target):
            shutil.copyfile(os.path.join(template, name), target)
    return os.path.join(folder, INDEX_NAME)


def load_index(path: str) -> list[LoaderEntry]:
    """Read the whole index, or raise LoaderError: one wrong line may hide another."""
    try:
        with open(path, encoding="utf-8-sig") as handle:  # Notepad may add a BOM
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise LoaderError("index", f"{path}: {exc}") from exc
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise LoaderError("index", f'{path}: expected {{"entries": [...]}}')
    folder = os.path.dirname(os.path.abspath(path))
    return [_to_entry(number, entry, folder) for number, entry in enumerate(entries, 1)]


def find_entry(entries: list[LoaderEntry], hw_code: int,
               model: str | None = None) -> LoaderEntry | None:
    """The entry for this phone, or None. LoaderError if it can't be told which.

    A phone in BROM mode tells its chip but not its model, and a preloader for another
    model may have the wrong memory settings, so several candidates are never guessed at.
    """
    fitting = [e for e in entries if hw_code in e.hw_codes]
    general = [e for e in fitting if not e.models]
    if model:
        wanted = model.casefold()
        fitting = [e for e in fitting
                   if wanted in (m.casefold() for m in e.models)] or general
    elif len(fitting) > 1 and general:
        fitting = general
    if len(fitting) > 1:
        names = ", ".join(m for e in fitting for m in e.models) or "?"
        raise LoaderError("ambiguous", f"{hw_code:#x}: {names}")
    return fitting[0] if fitting else None


def verify_files(entry: LoaderEntry) -> list[str]:
    """What is wrong with the files of ``entry``; empty if they can be used."""
    problems = []
    for role, path in entry.files.items():
        name = os.path.basename(path)
        try:
            with open(path, "rb") as handle:
                data = handle.read()
        except OSError:
            problems.append(f"{name}: missing")
            continue
        wanted = entry.sha256.get(role)
        if not data:
            problems.append(f"{name}: empty")
        elif role == "da" and not data.startswith(b"MTK_DOWNLOAD_AGENT"):
            problems.append(f"{name}: not a DA file")
        elif role == "preloader" and b"MTK_BLOADER_INFO_v" not in data:
            problems.append(f"{name}: not a preloader file")
        elif wanted and hashlib.sha256(data).hexdigest() != wanted:
            problems.append(f"{name}: sha256 differs from the index")
    return problems


def _to_entry(number: int, entry, folder: str) -> LoaderEntry:
    def check(good: bool, problem: str) -> None:
        if not good:
            raise LoaderError("index", f"entry {number}: {problem}")

    check(isinstance(entry, dict), "must be an object")
    unknown = sorted(set(entry) - _FIELDS)
    check(not unknown, f"unknown field: {', '.join(unknown)}")

    codes: frozenset[int] = frozenset()
    if "platform" in entry:
        platform = normalize_platform(str(entry["platform"]))
        codes = codes_of(platform) if platform else codes
        check(bool(codes), f"unknown platform: {entry['platform']}")
    if "hw_code" in entry:
        try:
            code = int(str(entry["hw_code"]), 16)
        except ValueError:
            code = 0
        check(code > 0, f"hw_code must look like 0x766: {entry['hw_code']}")
        check("platform" not in entry or same_chip(platform, code),
              "platform and hw_code are different chips")
        codes = frozenset({code})
    check(bool(codes), "hw_code or platform is missing")

    models = entry.get("models", [])
    check(isinstance(models, list) and all(isinstance(m, str) and m for m in models),
          "models must be a list of texts")
    check("da" in entry, "da is missing")
    files = {}
    for role in ROLES:
        if role in entry:
            files[role] = _inside(folder, entry[role])
            check(files[role] is not None,
                  f"{role} must be a file inside the loaders folder")
    hashes = entry.get("sha256", {})
    check(isinstance(hashes, dict) and set(hashes) <= set(files)
          and all(_SHA256.fullmatch(str(h).lower()) for h in hashes.values()),
          "sha256 must give 64 hex digits for files of this entry")
    return LoaderEntry(codes, files, tuple(models),
                       {role: str(h).lower() for role, h in hashes.items()})


def _inside(folder: str, name) -> str | None:
    if not isinstance(name, str) or not name.strip():
        return None
    parts = name.replace("\\", "/").split("/")
    if "" in parts or ".." in parts or ":" in name:
        return None
    return os.path.join(folder, *parts)
