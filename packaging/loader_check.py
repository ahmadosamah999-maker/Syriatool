"""Validate bundled loaders and compatibility.json before finalizing a build.

Used by sryatool.spec:
- Keeps stray upstream mtkclient/Loader and Library/Exploit/test binaries out of
  ``_internal/mtkclient``.
- Allows curated DA, preloader and auth files placed in ``loaders/`` (bundled under
  ``_internal/loaders/``), provided ``compatibility.json`` is valid and every file
  it references exists and passes binary/SHA-256 verification.
"""

import os
import re

from sryatool.core.loaders import INDEX_NAME, LoaderError, load_index, verify_files

# Upstream mtkclient folders that remain stripped from _internal/mtkclient.
_UPSTREAM_OEM_DIR = re.compile(
    r"(^|/)mtkclient/(loaders?|library/exploit/test)/", re.IGNORECASE
)
_OWN_DIR = re.compile(r"(^|/)mtkclient/payloads/", re.IGNORECASE)
_CUSTOM_LOADERS_DIR = re.compile(r"(^|/)_internal/loaders/", re.IGNORECASE)
_LOADER_IMAGE = re.compile(
    r"(mtk_da|mtk_allinone|da_|preloader_).*\.(bin|img)", re.IGNORECASE
)
_INDEX_PATH = f"_internal/loaders/{INDEX_NAME}"


def index_problems(dist_dir: str) -> list[str]:
    """Why the shipped index must not be released; empty means valid and verified."""
    index_file = os.path.join(dist_dir, *_INDEX_PATH.split("/"))
    try:
        entries = load_index(index_file)
    except LoaderError as exc:
        return [str(exc)]
    problems: list[str] = []
    for entry in entries:
        problems.extend(verify_files(entry))
    return problems


def find_loaders(dist_dir: str) -> list[str]:
    """Stray loader binaries outside the curated ``_internal/loaders/`` folder."""
    if not os.path.isdir(dist_dir):
        raise FileNotFoundError(f"no build output to check: {dist_dir}")
    found = []
    for folder, _dirs, files in os.walk(dist_dir):
        for name in files:
            path = os.path.relpath(os.path.join(folder, name), dist_dir)
            path = path.replace("\\", "/")
            if _CUSTOM_LOADERS_DIR.search(path):
                continue
            if _UPSTREAM_OEM_DIR.search(path) or (
                not _OWN_DIR.search(path)
                and ("Loader" in name or _LOADER_IMAGE.fullmatch(name))
            ):
                found.append(path)
    return sorted(found)
