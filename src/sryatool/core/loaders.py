"""The technician's own DA, preloader and auth files, chosen by the phone's chip.

``compatibility.json`` says which files go with which chip. Syriatool ships it empty
and never ships the files. No Qt here: mtk.exe uses this module too.
"""

import hashlib
import json
import os
import re
import shutil
import struct
from dataclasses import dataclass, field

from sryatool.core.chips import (
    codes_of,
    normalize_platform,
    platforms_of,
    same_chip,
)

INDEX_NAME = "compatibility.json"
ROLES = ("da", "preloader", "auth", "cert")
_FIELDS = {"hw_code", "platform", "models", "brand", "da_mode", "note", "sha256", *ROLES}
_SHA256 = re.compile(r"[0-9a-f]{64}")
_DA_MAGIC = b"MTK_DOWNLOAD_AGENT"
_GFH_MAGIC = b"MMM\x01"
_DA_V6_HINTS = (b"DA_PL", b"DA_BR", b"DA_STAGE", b"MTK_DA", b"DA_INIT", b"<?xml", b"download_agent")
_PRELOADER_MAGIC = b"MTK_BLOADER_INFO_v"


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
    brand: str | None = None  # optional manufacturer scope (e.g. "Samsung", "Tecno")
    da_mode: str = "auto"  # "auto", "v5", or "v6"


def ensure_folder(folder: str, template: str) -> str:
    """Create ``folder`` recursively from ``template`` without overwriting existing files."""
    os.makedirs(folder, exist_ok=True)
    if os.path.isdir(template):
        for root, _dirs, files in os.walk(template):
            rel_dir = os.path.relpath(root, template)
            dest_dir = folder if rel_dir == "." else os.path.join(folder, rel_dir)
            os.makedirs(dest_dir, exist_ok=True)
            for name in sorted(files):
                target = os.path.join(dest_dir, name)
                if not os.path.exists(target):
                    shutil.copyfile(os.path.join(root, name), target)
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
               model: str | None = None, brand: str | None = None) -> LoaderEntry | None:
    """The entry for this phone, or None. LoaderError if it can't be told which.

    When ``brand`` is known, brand-matching entries are isolated ahead of generic ones.
    """
    fitting = [e for e in entries if hw_code in e.hw_codes]
    if brand:
        wanted_brand = brand.strip().casefold()
        branded = [e for e in fitting if e.brand and e.brand.strip().casefold() == wanted_brand]
        unbranded = [e for e in fitting if not e.brand]
        fitting = branded or unbranded
    general = [e for e in fitting if not e.models]
    if model:
        wanted = model.casefold()
        fitting = [e for e in fitting
                   if wanted in (m.casefold() for m in e.models)] or general
    elif len(fitting) > 1 and general:
        fitting = general
    if len(fitting) > 1:
        if all(not e.models for e in fitting) and len({
            (tuple(sorted(e.files.items())), tuple(sorted(e.sha256.items()))) for e in fitting
        }) == 1:
            return fitting[0]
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
        elif role == "da" and not is_valid_da_bytes(data):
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
    brand = entry.get("brand")
    check(brand is None or (isinstance(brand, str) and bool(brand.strip())),
          "brand must be a non-empty text")
    da_mode = str(entry.get("da_mode", "auto")).strip().lower()
    check(da_mode in ("auto", "v5", "v6"), "da_mode must be auto, v5 or v6")
    return LoaderEntry(codes, files, tuple(models),
                       {role: str(h).lower() for role, h in hashes.items()},
                       brand=brand.strip() if isinstance(brand, str) else None,
                       da_mode=da_mode)


def _inside(folder: str, name) -> str | None:
    if not isinstance(name, str) or not name.strip():
        return None
    parts = name.replace("\\", "/").split("/")
    if "" in parts or ".." in parts or ":" in name:
        return None
    return os.path.join(folder, *parts)


@dataclass
class ImportResult:
    """The outcome of importing a folder of DA files."""

    added: list[tuple[str, str]] = field(default_factory=list)  # (path in loaders, chip)
    skipped: list[str] = field(default_factory=list)  # a chip that already had a DA
    unidentified: list[str] = field(default_factory=list)  # a DA whose chip the name hides
    not_da: int = 0  # files that are not DA files


def is_da_v6_bytes(data: bytes) -> bool:
    """True for standalone signed MediaTek DA V6 (GFH MMM\x01 / XML) binaries; never preloaders."""
    if len(data) < 64:
        return False
    head = data[:65536]
    if _PRELOADER_MAGIC in head:
        return False
    if head.startswith(_GFH_MAGIC) and any(h in head for h in _DA_V6_HINTS):
        return True
    if b"MTK_DA" in head[:512] and not head.startswith(_DA_MAGIC):
        return True
    return False


def is_valid_da_bytes(data: bytes) -> bool:
    """True for either MediaTek DA V5 (MTK_DOWNLOAD_AGENT) or signed DA V6 binaries."""
    return data.startswith(_DA_MAGIC) or is_da_v6_bytes(data)


def is_da_file(path: str) -> bool:
    """True if the file is a valid MediaTek DA V5 or DA V6 binary; never raises."""
    try:
        with open(path, "rb") as handle:
            return is_valid_da_bytes(handle.read(65536))
    except OSError:
        return False


def parse_da_header_platforms(data: bytes) -> list[str]:
    """Extract known MediaTek platform names from a binary DA header (0xDADA records)."""
    if not data.startswith(_DA_MAGIC) or len(data) < 0x6C:
        return []
    count = struct.unpack_from("<I", data, 0x68)[0]
    if count <= 0 or count > 512 or 0x6C + count * 0xDC > len(data):
        return []
    found: list[str] = []
    for idx in range(count):
        offset = 0x6C + idx * 0xDC
        magic, chip_id = struct.unpack_from("<HH", data, offset)
        if magic != 0xDADA:
            continue
        names = list(platforms_of(chip_id))
        bcd = f"MT{chip_id:04X}"
        if codes_of(bcd) and bcd not in names:
            names.append(bcd)
        for platform in names:
            if platform not in found:
                found.append(platform)
    return found


def inspect_da_chips(path: str) -> list[str]:
    """Read the binary header of a DA file to identify all supported MediaTek chips."""
    try:
        with open(path, "rb") as handle:
            header = handle.read(0x6C + 512 * 0xDC)
    except OSError:
        return []
    return parse_da_header_platforms(header)


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _platforms_in_path(relative_path: str) -> list[str]:
    """Known MediaTek platforms named in the path's folders or file; first seen first."""
    found: list[str] = []
    for token in re.findall(r"MT\d{4}", relative_path, re.IGNORECASE):
        platform = token.upper()
        if codes_of(platform) and platform not in found:
            found.append(platform)
    return found


def _raw_entries(index_path: str) -> list:
    """The index's entries as written, or [] if there is no readable index."""
    try:
        with open(index_path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    entries = data.get("entries") if isinstance(data, dict) else None
    return entries if isinstance(entries, list) else []


def _covered_platforms(entries: list) -> set:
    """Every chip that some entry already provides a DA for."""
    covered = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        platform = normalize_platform(str(entry.get("platform") or ""))
        if platform:
            covered.add(platform)
        try:
            covered.update(platforms_of(int(str(entry.get("hw_code")), 16)))
        except (ValueError, TypeError):
            pass
    return covered


def import_da_folder(source: str, loaders_dir: str) -> ImportResult:
    """Copy the DA files under ``source`` into chip folders of ``loaders_dir``.

    A DA whose chip can be told from its folder or file name is copied to
    ``loaders_dir/<CHIP>/`` and added to the index, one DA per chip: a chip that
    already has one is left alone. One unreadable file is skipped; a disk or index
    error propagates, and the index is written only once everything parses.
    """
    os.makedirs(loaders_dir, exist_ok=True)
    index_path = os.path.join(loaders_dir, INDEX_NAME)
    entries = _raw_entries(index_path)
    covered = _covered_platforms(entries)
    result = ImportResult()
    new_entries = []
    for root, _dirs, files in os.walk(source):
        for name in sorted(files):
            path = os.path.join(root, name)
            if not is_da_file(path):
                result.not_da += 1
                continue
            relative = os.path.relpath(path, source).replace("\\", "/")
            path_platforms = _platforms_in_path(relative)
            from_binary = not path_platforms
            platforms = path_platforms or inspect_da_chips(path)
            if not platforms:
                result.unidentified.append(relative)
                continue
            digest = _sha256_file(path)
            shared = from_binary and len(platforms) > 1
            for platform in platforms:
                subdir = "allinone" if shared else platform
                target = subdir + "/" + name
                if platform in covered:
                    result.skipped.append(target)
                    continue
                covered.add(platform)
                destination = os.path.join(loaders_dir, subdir, name)
                os.makedirs(os.path.dirname(destination), exist_ok=True)
                if not os.path.exists(destination):
                    shutil.copyfile(path, destination)
                new_entries.append({"platform": platform, "da": target, "sha256": {"da": digest}})
                result.added.append((target, platform))
    if new_entries:
        _write_index(index_path, entries + new_entries)
    return result


def _write_index(index_path: str, entries: list) -> None:
    """Write the entries atomically, but only if the result is a valid index."""
    temporary = index_path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump({"entries": entries}, handle, ensure_ascii=False, indent=2)
    try:
        load_index(temporary)  # never leave a broken index behind
    except LoaderError:
        os.remove(temporary)
        raise
    os.replace(temporary, index_path)
