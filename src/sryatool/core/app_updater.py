"""Fast in-app updater: multi-connection HTTP Range download, resume, SHA-256 & silent install.

Pure Python (no Qt). Uses only the standard library:
* Queries GitHub Releases API for the latest Syriatool Windows installer;
* Downloads at maximum line speed via parallel HTTP Range segments (default 8 connections);
* Persists per-segment `.part.<idx>` files + `.resume.json` so interrupted/cancelled downloads
  resume from the exact byte offset without wasting bandwidth;
* Retries transient per-segment socket errors automatically with backoff;
* Verifies exact byte length and mandatory SHA-256 checksum (when available or required)
  before atomic `os.replace()`;
* Launches Inno Setup silently (`/SILENT /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS`).
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

DEFAULT_RELEASES_API = (
    "https://api.github.com/repos/ahmadosamah999-maker/Syriatool/releases/latest"
)
DEFAULT_CONNECTIONS = 8
MAX_CONNECTIONS = 16
MIN_PARALLEL_BYTES = 256 * 1024
MAX_INSTALLER_BYTES = 512 * 1024 * 1024
CHUNK_SIZE = 128 * 1024
HTTP_TIMEOUT = 20.0
SEGMENT_RETRIES = 3

_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
_SHA256_RE = re.compile(r"\b([0-9a-fA-F]{64})\b")
_CONTENT_RANGE_TOTAL_RE = re.compile(r"/(\d+)\s*$")
_USER_AGENT = "Syriatool-FastUpdater/1.0"


class AppUpdateError(RuntimeError):
    """Raised when update metadata, download, or SHA-256 verification fails."""


class UpdateCancelled(AppUpdateError):
    """Raised when the user cancels a download; partial files are kept for resume."""


@dataclass(frozen=True)
class AppRelease:
    version: str
    tag: str
    asset_name: str
    download_url: str
    size: int = 0
    sha256: str | None = None
    release_url: str = ""


@dataclass(frozen=True)
class AppUpdateResult:
    status: str  # "up_to_date" | "downloaded" | "cancelled" | "error"
    current_version: str
    latest_version: str = ""
    installer_path: str = ""
    sha256: str = ""
    bytes_downloaded: int = 0
    resumed_bytes: int = 0
    connections_used: int = 1
    avg_speed_bps: float = 0.0
    message: str = ""


def parse_version(text: str | None) -> tuple[int, int, int] | None:
    match = _VERSION_RE.search(text or "")
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def is_newer_version(latest: str | None, current: str | None) -> bool:
    lat, cur = parse_version(latest), parse_version(current)
    return bool(lat is not None and cur is not None and lat > cur)


def _validate_url(url: str, *, allow_local_http: bool = False) -> str:
    parsed = urllib.parse.urlparse((url or "").strip())
    if parsed.scheme == "https" and parsed.netloc:
        return parsed.geturl()
    if (
        allow_local_http
        and parsed.scheme == "http"
        and parsed.hostname in ("127.0.0.1", "localhost")
    ):
        return parsed.geturl()
    raise AppUpdateError(f"رابط غير آمن مرفوض (يجب أن يكون HTTPS): {url!r}")


def _extract_sha256(text: str | None) -> str | None:
    if not text:
        return None
    match = _SHA256_RE.search(text)
    return match.group(1).lower() if match else None


def _http_get_bytes(
    url: str,
    *,
    timeout: float = HTTP_TIMEOUT,
    max_bytes: int = 2 * 1024 * 1024,
    headers: dict[str, str] | None = None,
    allow_local_http: bool = False,
) -> bytes:
    safe_url = _validate_url(url, allow_local_http=allow_local_http)
    req_headers = {"User-Agent": _USER_AGENT, **(headers or {})}
    req = urllib.request.Request(safe_url, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise AppUpdateError("لا يوجد إصدار منشور بعد على GitHub Releases (404).") from exc
        raise AppUpdateError(f"خطأ من خادم التحديث (HTTP {exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AppUpdateError(f"تعذّر الاتصال بخادم التحديث: {exc}") from exc
    if len(data) > max_bytes:
        raise AppUpdateError("استجابة خادم التحديث أكبر من الحد المسموح.")
    return data


def parse_github_release(
    data: dict,
    *,
    fetch_text: Callable[[str], str] | None = None,
    allow_local_http: bool = False,
) -> AppRelease:
    """Extract the Windows setup asset and optional SHA-256 from a GitHub release JSON."""
    if not isinstance(data, dict):
        raise AppUpdateError("بيانات الإصدار غير صالحة.")
    tag = str(data.get("tag_name") or "").strip()
    parsed_ver = parse_version(tag)
    if parsed_ver is None:
        raise AppUpdateError(f"رقم إصدار غير صالح في GitHub Release: {tag!r}")
    version = ".".join(str(x) for x in parsed_ver)
    assets = data.get("assets") or []
    if not isinstance(assets, list):
        assets = []

    installer = None
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        low = name.lower()
        if low.endswith(".exe") and ("setup" in low or "syriatool" in low):
            installer = asset
            break
    if installer is None:
        raise AppUpdateError("لم يُعثر على ملف المثبّت (Syriatool-Setup-*.exe) في آخر إصدار.")

    asset_name = str(installer["name"])
    download_url = _validate_url(
        str(installer.get("browser_download_url") or ""),
        allow_local_http=allow_local_http,
    )
    size = int(installer.get("size") or 0)
    if size > MAX_INSTALLER_BYTES:
        raise AppUpdateError("حجم ملف التحديث يتجاوز الحد الآمن.")

    sha256 = _extract_sha256(str(installer.get("digest") or ""))
    if sha256 is None and fetch_text is not None:
        wanted_names = {f"{asset_name.lower()}.sha256", "sha256sums.txt", "checksums.txt"}
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            cname = str(asset.get("name") or "").lower()
            if cname in wanted_names:
                c_url = str(asset.get("browser_download_url") or "")
                if c_url:
                    try:
                        sha256 = _extract_sha256(fetch_text(c_url))
                    except Exception:
                        sha256 = None
                if sha256:
                    break
    if sha256 is None:
        sha256 = _extract_sha256(str(data.get("body") or ""))

    return AppRelease(
        version=version,
        tag=tag,
        asset_name=asset_name,
        download_url=download_url,
        size=size,
        sha256=sha256,
        release_url=str(data.get("html_url") or ""),
    )


def fetch_latest_release(
    api_url: str | None = None,
    *,
    timeout: float = HTTP_TIMEOUT,
    allow_local_http: bool = False,
) -> AppRelease:
    """Ask GitHub Releases API for the newest Windows installer release."""
    url = api_url or os.environ.get("SRYATOOL_UPDATE_API") or DEFAULT_RELEASES_API
    raw = _http_get_bytes(
        url,
        timeout=timeout,
        headers={"Accept": "application/vnd.github+json"},
        allow_local_http=allow_local_http,
    )
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise AppUpdateError("استجابة GitHub ليست JSON صالحاً.") from exc

    def _fetch_text(checksum_url: str) -> str:
        return _http_get_bytes(
            checksum_url,
            timeout=timeout,
            max_bytes=64 * 1024,
            allow_local_http=allow_local_http,
        ).decode("utf-8", errors="replace")

    return parse_github_release(data, fetch_text=_fetch_text, allow_local_http=allow_local_http)


def _probe_server(url: str, *, timeout: float, allow_local_http: bool) -> tuple[int, bool]:
    """Return (content_length, supports_range) via a tiny 1-byte Range probe."""
    safe_url = _validate_url(url, allow_local_http=allow_local_http)
    req = urllib.request.Request(
        safe_url, headers={"User-Agent": _USER_AGENT, "Range": "bytes=0-0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            cr = resp.headers.get("Content-Range", "")
            if status == 206 and cr:
                m = _CONTENT_RANGE_TOTAL_RE.search(cr)
                if m:
                    return int(m.group(1)), True
            cl = resp.headers.get("Content-Length")
            accept = resp.headers.get("Accept-Ranges", "").lower()
            return (int(cl) if cl and cl.isdigit() else 0), ("bytes" in accept)
    except urllib.error.HTTPError as exc:
        if exc.code == 416:
            return 0, False
        raise AppUpdateError(f"تعذّر فحص ملف التحديث (HTTP {exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AppUpdateError(f"انقطع الاتصال أثناء فحص التحديث: {exc}") from exc


def _part_path(dest: str, index: int) -> str:
    return f"{dest}.part.{index}"


def _meta_path(dest: str) -> str:
    return f"{dest}.resume.json"


def _cleanup_parts(dest: str, count: int) -> None:
    for idx in range(count):
        path = _part_path(dest, idx)
        if os.path.exists(path):
            try:
                os.unlink(path)
            except OSError:
                pass
    meta = _meta_path(dest)
    if os.path.exists(meta):
        try:
            os.unlink(meta)
        except OSError:
            pass


def _compute_ranges(total_size: int, connections: int) -> list[tuple[int, int]]:
    count = max(1, min(connections, MAX_CONNECTIONS))
    if total_size < MIN_PARALLEL_BYTES:
        count = 1
    base = total_size // count
    ranges: list[tuple[int, int]] = []
    start = 0
    for idx in range(count):
        end = (total_size - 1) if idx == count - 1 else (start + base - 1)
        ranges.append((start, end))
        start = end + 1
    return ranges


def _load_or_reset_resume(
    dest: str, url: str, total_size: int, sha256: str | None, desired_connections: int,
) -> list[tuple[int, int]]:
    meta_file = _meta_path(dest)
    if os.path.isfile(meta_file):
        try:
            with open(meta_file, encoding="utf-8") as handle:
                meta = json.load(handle)
            if (
                meta.get("url") == url
                and meta.get("total_size") == total_size
                and meta.get("sha256") == (sha256 or "")
                and isinstance(meta.get("ranges"), list)
                and meta["ranges"]
            ):
                return [(int(a), int(b)) for a, b in meta["ranges"]]
            old_count = len(meta.get("ranges") or [])
            _cleanup_parts(dest, max(old_count, MAX_CONNECTIONS))
        except (OSError, ValueError, TypeError):
            _cleanup_parts(dest, MAX_CONNECTIONS)
    else:
        _cleanup_parts(dest, MAX_CONNECTIONS)

    ranges = _compute_ranges(total_size, desired_connections)
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    with open(meta_file, "w", encoding="utf-8") as handle:
        json.dump(
            {
                "url": url,
                "total_size": total_size,
                "sha256": sha256 or "",
                "ranges": [list(r) for r in ranges],
            },
            handle,
        )
    return ranges


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def format_speed(bps: float) -> str:
    if bps >= 1024 * 1024:
        return f"{bps / (1024 * 1024):.2f} MB/s"
    if bps >= 1024:
        return f"{bps / 1024:.0f} KB/s"
    return f"{bps:.0f} B/s"


def download_fast(
    url: str,
    dest_path: str,
    *,
    expected_sha256: str | None = None,
    require_sha256: bool = False,
    connections: int = DEFAULT_CONNECTIONS,
    timeout: float = HTTP_TIMEOUT,
    cancel_event: threading.Event | None = None,
    on_progress: Callable[[int, int, float], None] | None = None,
    allow_local_http: bool = False,
) -> tuple[str, str, int, int, int, float]:
    """Download ``url`` to ``dest_path`` using parallel HTTP Range connections with resume."""
    safe_url = _validate_url(url, allow_local_http=allow_local_http)
    expected = expected_sha256.lower() if expected_sha256 else None
    if require_sha256 and (not expected or not _SHA256_RE.fullmatch(expected)):
        raise AppUpdateError("بصمة SHA-256 غير متوفرة للتحقق الآمن من التحديث.")

    if expected and os.path.isfile(dest_path) and _sha256_file(dest_path) == expected:
        size = os.path.getsize(dest_path)
        if on_progress:
            on_progress(size, size, 0.0)
        return dest_path, expected, size, size, 1, 0.0

    total_size, supports_range = _probe_server(
        safe_url, timeout=timeout, allow_local_http=allow_local_http,
    )
    if total_size > MAX_INSTALLER_BYTES:
        raise AppUpdateError("حجم ملف التحديث يتجاوز الحد الآمن.")

    use_parallel = supports_range and total_size >= MIN_PARALLEL_BYTES and connections > 1
    if not use_parallel:
        return _download_single(
            safe_url,
            dest_path,
            total_size=total_size,
            expected_sha256=expected,
            supports_range=supports_range,
            timeout=timeout,
            cancel_event=cancel_event,
            on_progress=on_progress,
        )

    ranges = _load_or_reset_resume(dest_path, safe_url, total_size, expected, connections)
    num_parts = len(ranges)

    resumed_bytes = 0
    for idx, (start, end) in enumerate(ranges):
        expected_len = end - start + 1
        pfile = _part_path(dest_path, idx)
        if os.path.isfile(pfile):
            have = os.path.getsize(pfile)
            if have > expected_len:
                os.unlink(pfile)
                have = 0
            resumed_bytes += have

    progress_lock = threading.Lock()
    state = {"done": resumed_bytes, "new_bytes": 0, "last_emit": 0.0}
    t0 = time.monotonic()

    def _report(added: int, force: bool = False) -> None:
        if on_progress is None:
            return
        with progress_lock:
            state["done"] += added
            state["new_bytes"] += added
            now = time.monotonic()
            if force or (now - state["last_emit"]) >= 0.25:
                elapsed = max(0.05, now - t0)
                speed = state["new_bytes"] / elapsed
                state["last_emit"] = now
                on_progress(state["done"], total_size, speed)

    def _fetch_segment(idx: int, start: int, end: int) -> None:
        pfile = _part_path(dest_path, idx)
        expected_len = end - start + 1
        for attempt in range(SEGMENT_RETRIES):
            if cancel_event is not None and cancel_event.is_set():
                raise UpdateCancelled("تم إيقاف التحميل مؤقتاً.")
            have = os.path.getsize(pfile) if os.path.isfile(pfile) else 0
            if have == expected_len:
                return
            if have > expected_len:
                os.unlink(pfile)
                have = 0
            req_start = start + have
            req = urllib.request.Request(
                safe_url,
                headers={"User-Agent": _USER_AGENT, "Range": f"bytes={req_start}-{end}"},
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    status = getattr(resp, "status", 200)
                    if status != 206:
                        raise AppUpdateError(
                            f"الخادم لم يدعم استئناف الجزء {idx + 1} (HTTP {status})."
                        )
                    mode = "ab" if have > 0 else "wb"
                    remaining = expected_len - have
                    with open(pfile, mode) as out:
                        while remaining > 0:
                            if cancel_event is not None and cancel_event.is_set():
                                raise UpdateCancelled("تم إيقاف التحميل مؤقتاً.")
                            chunk = resp.read(min(CHUNK_SIZE, remaining))
                            if not chunk:
                                break
                            out.write(chunk)
                            remaining -= len(chunk)
                            _report(len(chunk))
                if os.path.getsize(pfile) == expected_len:
                    return
                raise OSError(f"segment {idx} ended early")
            except UpdateCancelled:
                raise
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if attempt + 1 >= SEGMENT_RETRIES:
                    raise AppUpdateError(f"فشل تحميل الجزء {idx + 1}: {exc}") from exc
                time.sleep(0.4 * (attempt + 1))

    _report(0, force=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=num_parts) as pool:
        futures = [
            pool.submit(_fetch_segment, idx, start, end)
            for idx, (start, end) in enumerate(ranges)
        ]
        try:
            for fut in concurrent.futures.as_completed(futures):
                fut.result()
        except BaseException:
            if cancel_event is not None:
                cancel_event.set()
            for fut in futures:
                fut.cancel()
            raise

    _report(0, force=True)
    avg_speed = state["new_bytes"] / max(0.05, time.monotonic() - t0)

    tmp_path = f"{dest_path}.tmp"
    digest = hashlib.sha256()
    assembled = 0
    try:
        with open(tmp_path, "wb") as out:
            for idx in range(num_parts):
                with open(_part_path(dest_path, idx), "rb") as seg:
                    while chunk := seg.read(1024 * 1024):
                        out.write(chunk)
                        digest.update(chunk)
                        assembled += len(chunk)
        if assembled != total_size:
            raise AppUpdateError(
                f"حجم الملف المجمّع ({assembled}) لا يطابق المتوقع ({total_size})."
            )
        actual_sha = digest.hexdigest()
        if expected and actual_sha != expected:
            _cleanup_parts(dest_path, num_parts)
            raise AppUpdateError(
                "فشل التحقق من بصمة SHA-256 لملف التحديث — تم رفض الملف حمايةً لجهازك."
            )
        os.replace(tmp_path, dest_path)
    except BaseException:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise

    _cleanup_parts(dest_path, num_parts)
    return dest_path, actual_sha, assembled, resumed_bytes, num_parts, avg_speed


def _download_single(
    safe_url: str,
    dest_path: str,
    *,
    total_size: int,
    expected_sha256: str | None,
    supports_range: bool,
    timeout: float,
    cancel_event: threading.Event | None,
    on_progress: Callable[[int, int, float], None] | None,
) -> tuple[str, str, int, int, int, float]:
    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    part = _part_path(dest_path, 0)
    have = os.path.getsize(part) if (supports_range and os.path.isfile(part)) else 0
    if total_size and have > total_size:
        os.unlink(part)
        have = 0
    resumed = have
    t0 = time.monotonic()
    new_bytes = 0

    headers = {"User-Agent": _USER_AGENT}
    if supports_range and have > 0:
        headers["Range"] = f"bytes={have}-"
    req = urllib.request.Request(safe_url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            if status != 206:
                have = 0
                resumed = 0
            if not total_size:
                cl = resp.headers.get("Content-Length")
                if cl and cl.isdigit():
                    total_size = int(cl) + have
            mode = "ab" if (status == 206 and have > 0) else "wb"
            done = have
            last_emit = 0.0
            with open(part, mode) as out:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise UpdateCancelled("تم إيقاف التحميل مؤقتاً.")
                    chunk = resp.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    new_bytes += len(chunk)
                    if done > MAX_INSTALLER_BYTES:
                        raise AppUpdateError("حجم ملف التحديث يتجاوز الحد الآمن.")
                    now = time.monotonic()
                    if on_progress and (now - last_emit) >= 0.25:
                        last_emit = now
                        on_progress(done, total_size, new_bytes / max(0.05, now - t0))
            if on_progress:
                on_progress(done, total_size or done, new_bytes / max(0.05, time.monotonic() - t0))
    except UpdateCancelled:
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AppUpdateError(f"تعذّر إكمال تنزيل التحديث: {exc}") from exc

    actual_size = os.path.getsize(part)
    if total_size and actual_size != total_size:
        raise AppUpdateError(f"اكتمل تنزيل ناقص ({actual_size} من {total_size} بايت).")
    actual_sha = _sha256_file(part)
    if expected_sha256 and actual_sha != expected_sha256:
        _cleanup_parts(dest_path, 1)
        raise AppUpdateError(
            "فشل التحقق من بصمة SHA-256 لملف التحديث — تم رفض الملف حمايةً لجهازك."
        )
    os.replace(part, dest_path)
    _cleanup_parts(dest_path, 1)
    avg_speed = new_bytes / max(0.05, time.monotonic() - t0)
    return dest_path, actual_sha, actual_size, resumed, 1, avg_speed


def check_and_download_update(
    current_version: str,
    updates_dir: str,
    *,
    api_url: str | None = None,
    connections: int = DEFAULT_CONNECTIONS,
    cancel_event: threading.Event | None = None,
    on_line: Callable[[str, str], None] = lambda _t, _l: None,
    on_progress: Callable[[int], None] = lambda _p: None,
    allow_local_http: bool = False,
) -> AppUpdateResult:
    """End-to-end check + parallel resumable download + SHA-256 verification. Never raises."""
    try:
        on_line(f"جارٍ التحقق من تحديثات Syriatool (الإصدار الحالي v{current_version})…", "INFO")
        release = fetch_latest_release(api_url, allow_local_http=allow_local_http)
        if not is_newer_version(release.version, current_version):
            msg = f"أنت تستخدم أحدث إصدار بالفعل (v{current_version})."
            on_line(msg, "OK")
            return AppUpdateResult(
                status="up_to_date",
                current_version=current_version,
                latest_version=release.version,
                message=msg,
            )

        os.makedirs(updates_dir, exist_ok=True)
        dest = os.path.join(updates_dir, release.asset_name)
        on_line(
            f"يتوفر تحديث جديد v{release.version} ({release.asset_name}) — "
            f"بدء التحميل السريع ({connections} اتصالات متوازية + استئناف)…",
            "OK",
        )
        last_pct = [-1]

        def _progress(done: int, total: int, speed_bps: float) -> None:
            pct = int(100 * done / total) if total > 0 else 0
            on_progress(min(100, pct))
            if pct >= last_pct[0] + 10 or pct == 100:
                last_pct[0] = pct
                done_mb = done / (1024 * 1024)
                tot_mb = total / (1024 * 1024) if total else 0.0
                on_line(
                    f"التحميل: {pct}% ({done_mb:.1f} / {tot_mb:.1f} MB) — "
                    f"السرعة: {format_speed(speed_bps)}",
                    "INFO",
                )

        path, sha, total, resumed, used, avg_speed = download_fast(
            release.download_url,
            dest,
            expected_sha256=release.sha256,
            connections=connections,
            cancel_event=cancel_event,
            on_progress=_progress,
            allow_local_http=allow_local_http,
        )
        resume_note = (
            f" (استُكمل من {resumed / (1024 * 1024):.1f} MB)" if resumed > 0 else ""
        )
        verify_note = " — تم التحقق من بصمة SHA-256" if release.sha256 else ""
        msg = (
            f"اكتمل تنزيل v{release.version} عبر {used} اتصالات "
            f"بمتوسط {format_speed(avg_speed)}{resume_note}{verify_note}."
        )
        on_line(msg, "OK")
        return AppUpdateResult(
            status="downloaded",
            current_version=current_version,
            latest_version=release.version,
            installer_path=path,
            sha256=sha,
            bytes_downloaded=total,
            resumed_bytes=resumed,
            connections_used=used,
            avg_speed_bps=avg_speed,
            message=msg,
        )
    except UpdateCancelled as exc:
        msg = str(exc) or "تم إيقاف التحميل مؤقتاً — يمكنك الاستئناف لاحقاً."
        on_line(msg, "INFO")
        return AppUpdateResult(status="cancelled", current_version=current_version, message=msg)
    except Exception as exc:
        msg = str(exc) or type(exc).__name__
        on_line(f"تعذّر التحديث: {msg}", "WARN")
        return AppUpdateResult(status="error", current_version=current_version, message=msg)


def launch_installer(
    installer_path: str, *, silent: bool = True, popen: Callable = subprocess.Popen,
) -> None:
    """Launch the downloaded Inno Setup installer detached so the app can close cleanly."""
    if not os.path.isfile(installer_path):
        raise AppUpdateError(f"ملف المثبّت غير موجود: {installer_path}")
    args = [installer_path]
    if silent:
        args += ["/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"]
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    popen(args, **kwargs)
