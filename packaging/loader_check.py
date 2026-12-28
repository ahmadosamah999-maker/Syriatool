"""Fail a build whose output contains OEM loader files (used by sryatool.spec)."""

import os
import re

# Judged by folder, as laid out in the pinned mtkclient commit: Loader/ holds the
# OEM per-device DA and preloader files; Library/Exploit/test/ holds stray device
# binaries (DA_BR.bin among them); payloads/ is mtkclient's own GPL code.
_OEM_DIR = re.compile(r"(^|/)(loaders?|library/exploit/test)/", re.IGNORECASE)
_OWN_DIR = re.compile(r"(^|/)mtkclient/payloads/", re.IGNORECASE)
# DA and preloader images by their usual names, if they turn up anywhere else.
_LOADER_IMAGE = re.compile(
    r"(mtk_da|mtk_allinone|da_|preloader_).*\.(bin|img)", re.IGNORECASE)


def find_loaders(dist_dir: str) -> list[str]:
    """Relative paths under ``dist_dir`` that look like loaders; empty means clean."""
    if not os.path.isdir(dist_dir):
        raise FileNotFoundError(f"no build output to check: {dist_dir}")
    found = []
    for folder, _dirs, files in os.walk(dist_dir):
        for name in files:
            path = os.path.relpath(os.path.join(folder, name), dist_dir)
            path = path.replace("\\", "/")
            if _OEM_DIR.search(path) or (not _OWN_DIR.search(path) and (
                    "Loader" in name or _LOADER_IMAGE.fullmatch(name))):
                found.append(path)
    return sorted(found)
