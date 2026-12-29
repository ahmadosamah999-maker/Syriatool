"""Validate bundled loaders and compatibility.json before finalizing a build.

Used by sryatool.spec:
- Strips stray ``mtkclient/Library/Exploit/test/`` binaries.
- Allows ``mtkclient/Loader/`` (built-in open-source DA/Preloader pack) and
  curated technician loaders placed under ``_internal/loaders/``.
- Verifies ``_internal/loaders/compatibility.json`` is valid JSON and every
  referenced file exists and passes binary/SHA-256 verification.
"""

import os
import re

from sryatool.core.loaders import INDEX_NAME, LoaderError, load_index, verify_files

_FORBIDDEN_TEST_DIR = re.compile(r"(^|/)mtkclient/library/exploit/test/", re.IGNORECASE)
_ALLOWED_DIRS = re.compile(
    r"(^|/)(_internal/loaders/|mtkclient/loaders?/|mtkclient/payloads/)",
    re.IGNORECASE,
)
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
    """Stray loader binaries outside the allowed loader folders."""
    if not os.path.isdir(dist_dir):
        raise FileNotFoundError(f"no build output to check: {dist_dir}")
    found = []
    for folder, _dirs, files in os.walk(dist_dir):
        for name in files:
            path = os.path.relpath(os.path.join(folder, name), dist_dir)
            path = path.replace("\\", "/")
            if _FORBIDDEN_TEST_DIR.search(path):
                found.append(path)
                continue
            if _ALLOWED_DIRS.search(path):
                continue
            if "Loader" in name or _LOADER_IMAGE.fullmatch(name):
                found.append(path)
    return sorted(found)
