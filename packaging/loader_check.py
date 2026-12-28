"""Fail a build whose output contains OEM loader files (used by sryatool.spec)."""

import os
import re

# DA and preloader images by their usual names, wherever they end up.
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
            parts = path.replace("\\", "/").split("/")
            if (any("loader" in part.lower() for part in parts[:-1])
                    or "Loader" in name or _LOADER_IMAGE.fullmatch(name)):
                found.append("/".join(parts))
    return sorted(found)
