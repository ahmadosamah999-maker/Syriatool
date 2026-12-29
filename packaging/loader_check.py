"""Fail a build that ships OEM loader files, or a loader index that is not usable.

Used by sryatool.spec. The files themselves are checked on the technician's computer,
before each use, by sryatool.core.loaders.verify_files.
"""

import os
import re

from sryatool.core.loaders import INDEX_NAME, LoaderError, load_index

# Judged by folder, as laid out in the pinned mtkclient commit: Loader/ holds the
# OEM per-device DA and preloader files; Library/Exploit/test/ holds stray device
# binaries (DA_BR.bin among them); payloads/ is mtkclient's own GPL code.
_OEM_DIR = re.compile(r"(^|/)(loaders?|library/exploit/test)/", re.IGNORECASE)
_OWN_DIR = re.compile(r"(^|/)mtkclient/payloads/", re.IGNORECASE)
# DA, preloader and FDL images, and spd_dump, by their usual names, if they turn up anywhere else.
_LOADER_IMAGE = re.compile(
    r"(mtk_da|mtk_allinone|da_|preloader_|fdl).*\.(bin|img)|spd_dump.*", re.IGNORECASE)


# Syriatool's own index and its help; anything else in that folder is somebody's file.
_INDEX_FILES = tuple(f"_internal/loaders/{name}" for name in (INDEX_NAME, "README.txt"))


def index_problems(dist_dir: str) -> list[str]:
    """Why the shipped index must not be released; empty if it is valid and empty."""
    try:
        entries = load_index(os.path.join(dist_dir, *_INDEX_FILES[0].split("/")))
    except LoaderError as exc:
        return [str(exc)]
    return ["the shipped index must not list any files"] if entries else []


def find_loaders(dist_dir: str) -> list[str]:
    """Relative paths under ``dist_dir`` that look like loaders; empty means clean."""
    if not os.path.isdir(dist_dir):
        raise FileNotFoundError(f"no build output to check: {dist_dir}")
    found = []
    for folder, _dirs, files in os.walk(dist_dir):
        for name in files:
            path = os.path.relpath(os.path.join(folder, name), dist_dir)
            path = path.replace("\\", "/")
            if path in _INDEX_FILES:
                continue
            if _OEM_DIR.search(path) or (not _OWN_DIR.search(path) and (
                    "Loader" in name or _LOADER_IMAGE.fullmatch(name))):
                found.append(path)
    return sorted(found)
