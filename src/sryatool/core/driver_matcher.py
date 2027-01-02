"""Smart per-device Windows driver matcher, verifier & selective installer. No Qt.

Maps a connected phone's ``(vid, pid, mode)`` and instant ``cfgmgr32`` PnP status
to the exact driver(s) required from ``DRIVER_CATALOG`` (keeping all 6 catalog
entries unchanged). Installs ONLY the missing driver package(s) — first checking
local ``drivers/``, then verified direct HTTPS downloads (via ``download_fast``
with 8 parallel connections, resume & mandatory SHA-256), and finally falling
back honestly to the official vendor download page when no verified binary URL
is configured.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import urllib.parse
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from sryatool.core.drivers import (
    DRIVER_CATALOG,
    DriverInstallResult,
    DriverPackage,
    DriverSpec,
    _match_local_packages,
    scan_driver_folder,
    usbdk_installed,
)
from sryatool.core.types import DeviceMode

DRIVER_MANIFEST_NAME = "drivers_manifest.json"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_BY_ID: dict[str, DriverSpec] = {spec.id: spec for spec in DRIVER_CATALOG}

_SONY_MTK_PIDS = frozenset({0xF200, 0xD1E9, 0xD1E2, 0xD1EC, 0xD1DD})
_ANDROID_VIDS = frozenset({0x18D1, 0x2717, 0x22D9, 0x2D95, 0x22B8, 0x12D1, 0x2A70})
_MTK_VIDS = frozenset({0x0E8D, 0x2B4C})
_SPD_VIDS = frozenset({0x1782})
_SAMSUNG_VIDS = frozenset({0x04E8})


@dataclass(frozen=True)
class DriverDownloadAsset:
    spec_id: str
    filename: str
    url: str
    sha256: str


DIRECT_DRIVER_DOWNLOADS: dict[str, DriverDownloadAsset] = {
    "usbdk": DriverDownloadAsset(
        spec_id="usbdk",
        filename="UsbDk_1.0.22_x64.msi",
        url="https://github.com/daynix/UsbDk/releases/download/v1.00-22/UsbDk_1.0.22_x64.msi",
        sha256="91f6f695e1e13c656024e6d3b55620bf08d8835ef05ee0496935ba6bb62466a5",
    ),
}


@dataclass(frozen=True)
class ConnectedDriverReport:
    vid: int
    pid: int
    mode: DeviceMode | None
    required: tuple[DriverSpec, ...] = ()
    ready: tuple[DriverSpec, ...] = ()
    missing: tuple[DriverSpec, ...] = ()
    local_ready: dict[str, tuple[DriverPackage, ...]] = field(default_factory=dict)
    direct_downloadable: tuple[str, ...] = ()
    summary_ar: str = ""

    @property
    def actionable(self) -> bool:
        return bool(self.missing)

    @property
    def missing_ids(self) -> tuple[str, ...]:
        return tuple(spec.id for spec in self.missing)


@dataclass
class SmartDriverResult:
    spec_id: str
    status: str  # "installed" | "already" | "manual_url" | "cancelled" | "error"
    installed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    open_url: str = ""
    reboot: bool = False
    message: str = ""


def _valid_https_url(url: str, *, allow_local_http: bool = False) -> bool:
    parsed = urllib.parse.urlparse((url or "").strip())
    if parsed.scheme == "https" and bool(parsed.netloc):
        return True
    if allow_local_http and parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost"):
        return True
    return False


def load_driver_manifest(
    drivers_dir: str,
    *,
    allow_local_http: bool = False,
) -> dict[str, DriverDownloadAsset]:
    """Load verified direct downloads (built-in pins + optional ``drivers_manifest.json``)."""
    assets = dict(DIRECT_DRIVER_DOWNLOADS)
    if not drivers_dir:
        return assets
    manifest_path = os.path.join(drivers_dir, DRIVER_MANIFEST_NAME)
    if not os.path.isfile(manifest_path):
        return assets
    try:
        with open(manifest_path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return assets
    raw_map = data.get("drivers") if isinstance(data, dict) else None
    if not isinstance(raw_map, dict):
        return assets
    for spec_id, item in raw_map.items():
        if spec_id not in _BY_ID or not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        filename = str(item.get("filename") or "").strip()
        sha = str(item.get("sha256") or "").strip().lower()
        if not _valid_https_url(url, allow_local_http=allow_local_http):
            continue
        if not _SAFE_NAME_RE.fullmatch(filename) or ".." in filename:
            continue
        if not _SHA256_RE.fullmatch(sha):
            continue
        if not filename.lower().endswith((".msi", ".exe", ".inf")):
            continue
        assets[spec_id] = DriverDownloadAsset(
            spec_id=spec_id,
            filename=filename,
            url=url,
            sha256=sha,
        )
    return assets


def required_driver_ids(vid: int, pid: int, mode: DeviceMode | None = None) -> tuple[str, ...]:
    """Return ordered ``DRIVER_CATALOG`` spec IDs needed for this connected phone."""
    if mode is DeviceMode.ADB:
        return ("samsung_usb", "android_adb") if vid in _SAMSUNG_VIDS else ("android_adb",)
    if mode is DeviceMode.FASTBOOT:
        return ("android_adb",)
    if mode is DeviceMode.MTP:
        return ("samsung_usb",) if vid in _SAMSUNG_VIDS else ()
    if mode in (DeviceMode.MTK_BROM, DeviceMode.MTK_PRELOADER):
        return ("usbdk", "mtk_vcom")
    if mode is DeviceMode.SPD_DOWNLOAD:
        return ("spd_diag",)
    if mode is DeviceMode.QUALCOMM_EDL:
        return ("qcom_9008",)
    if mode is DeviceMode.SAMSUNG_DOWNLOAD:
        return ("samsung_usb",)

    if vid in _MTK_VIDS or (vid == 0x0FCE and pid in _SONY_MTK_PIDS):
        return ("usbdk", "mtk_vcom")
    if vid in _SPD_VIDS:
        return ("spd_diag",)
    if vid == 0x05C6 or (vid == 0x2717 and pid == 0x9008):
        return ("qcom_9008",)
    if vid in _SAMSUNG_VIDS:
        return ("samsung_usb",)
    if vid in _ANDROID_VIDS:
        return ("android_adb",)
    return ()


def _device_matches_spec(dev, spec: DriverSpec) -> bool:
    blob = f"{getattr(dev, 'name', '')} {getattr(dev, 'maker', '')} {getattr(dev, 'provider', '')}".lower()
    return any(tok in blob for tok in spec.match_tokens)


def diagnose_connected_drivers(
    vid: int,
    pid: int,
    mode: DeviceMode | None,
    pnp_devices: Iterable = (),
    drivers_dir: str = "",
    *,
    run: Callable = subprocess.run,
    platform_name: str | None = None,
    usbdk_check: Callable[[Callable], bool] | None = None,
) -> ConnectedDriverReport:
    """Fast, PowerShell-free driver diagnosis for a single connected USB device."""
    req_ids = required_driver_ids(vid, pid, mode)
    required = tuple(_BY_ID[sid] for sid in req_ids if sid in _BY_ID)
    plat = sys.platform if platform_name is None else platform_name
    if not required or plat != "win32":
        return ConnectedDriverReport(vid=vid, pid=pid, mode=mode, required=required, ready=required)

    local_pkgs = scan_driver_folder(drivers_dir)
    manifest = load_driver_manifest(drivers_dir)
    devices = list(pnp_devices)
    broken = [d for d in devices if not getattr(d, "working", True)]

    check_usbdk = usbdk_check or usbdk_installed
    usbdk_ok = True
    if "usbdk" in req_ids:
        try:
            usbdk_ok = bool(check_usbdk(run))
        except Exception:
            usbdk_ok = False

    ready: list[DriverSpec] = []
    missing: list[DriverSpec] = []
    local_ready: dict[str, tuple[DriverPackage, ...]] = {}
    downloadable: list[str] = []

    for spec in required:
        is_missing = False
        if spec.id == "usbdk":
            is_missing = not usbdk_ok
        elif broken:
            matched_broken = [d for d in broken if _device_matches_spec(d, spec)]
            unnamed_broken = [
                d for d in broken
                if not any(_device_matches_spec(d, s) for s in required if s.id != "usbdk")
            ]
            is_missing = bool(matched_broken or unnamed_broken)

        if is_missing:
            missing.append(spec)
            matched_local = _match_local_packages(spec, local_pkgs)
            if matched_local:
                local_ready[spec.id] = matched_local
            if spec.id in manifest:
                downloadable.append(spec.id)
        else:
            ready.append(spec)

    summary_ar = ""
    if missing:
        names = " + ".join(spec.name_ar for spec in missing)
        if any(s.id in local_ready or s.id in downloadable for s in missing):
            summary_ar = f"تعريف مطلوب غير مكتمل: {names} — جاهز للسحب والتثبيت التلقائي."
        else:
            summary_ar = f"تعريف مطلوب غير مكتمل: {names} — اضغط لفتح صفحة التعريف الرسمية."

    return ConnectedDriverReport(
        vid=vid,
        pid=pid,
        mode=mode,
        required=required,
        ready=tuple(ready),
        missing=tuple(missing),
        local_ready=local_ready,
        direct_downloadable=tuple(downloadable),
        summary_ar=summary_ar,
    )


def _install_packages(
    packages: Iterable[DriverPackage],
    run: Callable = subprocess.run,
    platform_name: str | None = None,
) -> DriverInstallResult:
    """Install only the given .inf / .msi / .exe driver packages."""
    plat = sys.platform if platform_name is None else platform_name
    if plat != "win32":
        return DriverInstallResult(False, failed=["driver installation is only supported on Windows"])
    pkg_list = list(packages)
    if not pkg_list:
        return DriverInstallResult(False, failed=["no matching driver packages found"])

    installed: list[str] = []
    failed: list[str] = []
    output: list[str] = []
    reboot = False
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    for pkg in pkg_list:
        try:
            low = pkg.path.lower()
            if pkg.kind == "inf" or low.endswith(".inf"):
                cmd = ["pnputil", "/add-driver", os.path.abspath(pkg.path), "/install"]
                proc = run(
                    cmd, capture_output=True, encoding="utf-8", errors="replace",
                    timeout=120, creationflags=flags,
                )
                ok_codes = (0, 259, 3010)
            elif low.endswith(".msi"):
                cmd = ["msiexec", "/i", os.path.abspath(pkg.path), "/passive", "/norestart"]
                proc = run(
                    cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=300,
                )
                ok_codes = (0, 1641, 3010)
            else:
                cmd = [os.path.abspath(pkg.path), "/S"]
                proc = run(
                    cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=300,
                )
                ok_codes = (0, 1641, 3010)

            detail = (proc.stdout or proc.stderr or "").replace("\0", "").strip()
            if detail:
                output.append(f"{pkg.name}: {detail}")
            if proc.returncode in ok_codes:
                installed.append(pkg.name)
                reboot = reboot or proc.returncode in (1641, 3010)
            elif proc.returncode == 1602:
                failed.append(f"{pkg.name} (ألغى المستخدم التثبيت)")
            elif proc.returncode == 1618:
                failed.append(f"{pkg.name} (تثبيت آخر قيد التنفيذ في ويندوز)")
            else:
                failed.append(f"{pkg.name} (exit {proc.returncode})")
        except Exception as exc:
            failed.append(f"{pkg.name}: {str(exc) or type(exc).__name__}")

    return DriverInstallResult(
        ok=bool(installed) and not failed,
        installed=installed,
        failed=failed,
        output=output,
        reboot=reboot,
    )


def ensure_driver_spec(
    spec_id: str,
    drivers_dir: str,
    *,
    run: Callable = subprocess.run,
    platform_name: str | None = None,
    cancel_event: threading.Event | None = None,
    on_line: Callable[[str, str], None] = lambda _t, _l: None,
    on_progress: Callable[[int], None] = lambda _p: None,
    manifest: dict[str, DriverDownloadAsset] | None = None,
    download_fn: Callable | None = None,
    allow_local_http: bool = False,
) -> SmartDriverResult:
    """Resolve (local -> verified fast HTTPS download -> official URL) and install ONE driver."""
    spec = _BY_ID.get(spec_id)
    if spec is None:
        return SmartDriverResult(spec_id=spec_id, status="error", message=f"تعريف غير معروف: {spec_id}")

    plat = sys.platform if platform_name is None else platform_name
    if spec_id == "usbdk" and plat == "win32" and usbdk_installed(run):
        msg = f"✔ {spec.name_ar} مثبّت مسبقاً."
        on_line(msg, "OK")
        return SmartDriverResult(spec_id=spec_id, status="already", message=msg)

    os.makedirs(drivers_dir, exist_ok=True)
    local_pkgs = scan_driver_folder(drivers_dir)
    matched = _match_local_packages(spec, local_pkgs)

    if not matched:
        assets = manifest if manifest is not None else load_driver_manifest(
            drivers_dir, allow_local_http=allow_local_http,
        )
        asset = assets.get(spec_id)
        if asset is None:
            msg = (
                f"لا توجد نسخة محلية أو رابط مباشر موثّق لـ {spec.name_ar}. "
                f"افتح الصفحة الرسمية لتنزيله: {spec.download_url}"
            )
            on_line(msg, "WARN")
            return SmartDriverResult(
                spec_id=spec_id, status="manual_url", open_url=spec.download_url, message=msg,
            )

        dest = os.path.join(drivers_dir, asset.filename)
        on_line(f"جارٍ تنزيل {spec.name_ar} ({asset.filename}) مع تحقق SHA-256…", "INFO")
        try:
            from sryatool.core.app_updater import AppUpdateError, UpdateCancelled, download_fast
            dl = download_fn or download_fast

            def _prog(done: int, total: int, _speed: float) -> None:
                if total > 0:
                    on_progress(min(100, int(100 * done / total)))

            dl(
                asset.url,
                dest,
                expected_sha256=asset.sha256,
                require_sha256=True,
                connections=8,
                cancel_event=cancel_event,
                on_progress=_prog,
                allow_local_http=allow_local_http,
            )
        except UpdateCancelled as exc:
            msg = str(exc) or "تم إيقاف تنزيل التعريف مؤقتاً."
            on_line(msg, "INFO")
            return SmartDriverResult(spec_id=spec_id, status="cancelled", message=msg)
        except (AppUpdateError, Exception) as exc:
            msg = f"فشل تنزيل {spec.name_ar}: {exc}"
            on_line(msg, "WARN")
            return SmartDriverResult(spec_id=spec_id, status="error", message=msg)

        kind = "inf" if asset.filename.lower().endswith(".inf") else "installer"
        matched = (DriverPackage(asset.filename, dest, kind),)

    on_line(f"جارٍ تثبيت {spec.name_ar} ({', '.join(p.name for p in matched)})…", "INFO")
    res = _install_packages(matched, run=run, platform_name=plat)
    if res.ok:
        extra = " — أعد تشغيل ويندوز لإكمال التفعيل." if (res.reboot or spec_id == "usbdk") else ""
        msg = f"✔ تم تثبيت {spec.name_ar}{extra}"
        on_line(msg, "OK" if not res.reboot else "WARN")
        return SmartDriverResult(
            spec_id=spec_id,
            status="installed",
            installed=res.installed,
            reboot=res.reboot or spec_id == "usbdk",
            message=msg,
        )
    msg = f"✖ تعذّر تثبيت {spec.name_ar}: {'; '.join(res.failed)}"
    on_line(msg, "WARN")
    return SmartDriverResult(spec_id=spec_id, status="error", failed=res.failed, message=msg)


def ensure_connected_drivers(
    spec_ids: Iterable[str],
    drivers_dir: str,
    *,
    run: Callable = subprocess.run,
    platform_name: str | None = None,
    cancel_event: threading.Event | None = None,
    on_line: Callable[[str, str], None] = lambda _t, _l: None,
    on_progress: Callable[[int], None] = lambda _p: None,
    manifest: dict[str, DriverDownloadAsset] | None = None,
    download_fn: Callable | None = None,
    allow_local_http: bool = False,
) -> list[SmartDriverResult]:
    """Install each requested driver spec in order and return per-driver results."""
    results: list[SmartDriverResult] = []
    for sid in dict.fromkeys(spec_ids):
        if cancel_event is not None and cancel_event.is_set():
            results.append(SmartDriverResult(spec_id=sid, status="cancelled", message="أُلغي."))
            break
        results.append(
            ensure_driver_spec(
                sid,
                drivers_dir,
                run=run,
                platform_name=platform_name,
                cancel_event=cancel_event,
                on_line=on_line,
                on_progress=on_progress,
                manifest=manifest,
                download_fn=download_fn,
                allow_local_http=allow_local_http,
            )
        )
    return results
