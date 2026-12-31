"""Automatic online downloader for MediaTek DA & Preloader packs. No Qt here.

Downloads the official ``bkerler/mtkclient`` archive from GitHub, extracts only
verified MediaTek DA (``MTK_DOWNLOAD_AGENT``) and Preloader
(``MTK_BLOADER_INFO_v``) binaries into the technician's ``loaders/`` folder,
scans each DA's binary 0xDADA header, computes SHA-256 hashes, and updates
``compatibility.json`` atomically.
"""

import io
import os
import shutil
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field

from sryatool.core.loaders import ImportResult, import_da_folder

DEFAULT_ARCHIVE_URL = (
    "https://codeload.github.com/bkerler/mtkclient/zip/refs/heads/main"
)
_MAX_ZIP_BYTES = 120 * 1024 * 1024  # 120 MiB safety cap
_PRELOADER_MAGIC = b"MTK_BLOADER_INFO_v"
_DA_MAGIC = b"MTK_DOWNLOAD_AGENT"


@dataclass
class DownloadResult:
    ok: bool
    da_import: ImportResult = field(default_factory=ImportResult)
    preloaders_added: list[str] = field(default_factory=list)
    preloaders_skipped: int = 0
    error: str | None = None


def _default_fetch(url: str, timeout: float) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Syriatool/0.5.8"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(_MAX_ZIP_BYTES + 1)
    if len(data) > _MAX_ZIP_BYTES:
        raise ValueError("loader archive exceeded size limit")
    return data


def _is_loader_member(member_path: str) -> str | None:
    """Classify a zip member inside ``mtkclient/Loader/`` as 'da', 'preloader', or None."""
    norm = member_path.replace("\\", "/").strip("/")
    parts = norm.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    lower = "/".join(parts).lower()
    if not lower.endswith(".bin"):
        return None
    if "/mtkclient/loader/preloader/" in lower or lower.startswith("mtkclient/loader/preloader/"):
        return "preloader"
    if "/mtkclient/loader/" in lower or lower.startswith("mtkclient/loader/"):
        return "da"
    return None


def download_mtk_loaders(
    loaders_dir: str,
    url: str = DEFAULT_ARCHIVE_URL,
    fetch: Callable[[str, float], bytes] = _default_fetch,
    timeout: float = 90.0,
) -> DownloadResult:
    """Download, verify and register DA + Preloader binaries into ``loaders_dir``."""
    os.makedirs(loaders_dir, exist_ok=True)
    try:
        raw_zip = fetch(url, timeout)
    except Exception as exc:
        return DownloadResult(False, error=str(exc) or type(exc).__name__)

    preloaders_dir = os.path.join(loaders_dir, "preloaders")
    added_preloaders: list[str] = []
    skipped_preloaders = 0

    try:
        with zipfile.ZipFile(io.BytesIO(raw_zip)) as archive, tempfile.TemporaryDirectory() as stage:
            da_stage = os.path.join(stage, "da")
            os.makedirs(da_stage, exist_ok=True)
            for info in archive.infolist():
                if info.is_dir():
                    continue
                kind = _is_loader_member(info.filename)
                if kind is None:
                    continue
                base = os.path.basename(info.filename)
                if not base:
                    continue
                payload = archive.read(info)
                if kind == "da":
                    if not payload.startswith(_DA_MAGIC):
                        continue
                    rel_parts = info.filename.replace("\\", "/").split("/")
                    # Preserve subfolder name (e.g. V6) without path traversal
                    sub = rel_parts[-2] if len(rel_parts) >= 2 and rel_parts[-2].lower() != "loader" else ""
                    dest_dir = os.path.join(da_stage, sub) if sub else da_stage
                    os.makedirs(dest_dir, exist_ok=True)
                    with open(os.path.join(dest_dir, base), "wb") as handle:
                        handle.write(payload)
                elif kind == "preloader":
                    if _PRELOADER_MAGIC not in payload:
                        continue
                    os.makedirs(preloaders_dir, exist_ok=True)
                    dest = os.path.join(preloaders_dir, base)
                    if os.path.exists(dest):
                        skipped_preloaders += 1
                    else:
                        with open(dest, "wb") as handle:
                            handle.write(payload)
                        added_preloaders.append(base)

            da_result = import_da_folder(da_stage, loaders_dir)
    except Exception as exc:
        return DownloadResult(False, error=str(exc) or type(exc).__name__)

    return DownloadResult(
        ok=True,
        da_import=da_result,
        preloaders_added=sorted(added_preloaders),
        preloaders_skipped=skipped_preloaders,
    )
