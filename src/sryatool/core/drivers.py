"""Windows Drivers Doctor: real driver audit, PnP error detection & pnputil installation. No Qt."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field

_INSTALLERS = (".exe", ".msi")


@dataclass(frozen=True)
class DriverSpec:
    id: str
    name_ar: str
    name_en: str
    platforms: tuple[str, ...]
    match_tokens: tuple[str, ...]
    local_tokens: tuple[str, ...]
    vid_hint: str
    download_url: str


DRIVER_CATALOG: tuple[DriverSpec, ...] = (
    DriverSpec(
        id="usbdk",
        name_ar="تعريف UsbDk (ميدياتك BROM / V6)",
        name_en="UsbDk Runtime (MTK BROM / V6)",
        platforms=("mtk",),
        match_tokens=("usbdk", "daynix"),
        local_tokens=("usbdk",),
        vid_hint="0E8D:*",
        download_url="https://github.com/daynix/UsbDk/releases",
    ),
    DriverSpec(
        id="mtk_vcom",
        name_ar="تعريف MediaTek VCOM / Preloader",
        name_en="MediaTek USB VCOM / Preloader",
        platforms=("mtk",),
        match_tokens=("mediatek", "mtk_vcom", "usb2ser", "preloader", "cdc_acm"),
        local_tokens=("mtk", "mediatek", "vcom", "preloader"),
        vid_hint="0E8D:0003 / 2000",
        download_url="https://github.com/bkerler/mtkclient",
    ),
    DriverSpec(
        id="spd_diag",
        name_ar="تعريف Unisoc / SPD U2S Diag",
        name_en="Unisoc / Spreadtrum U2S Diag",
        platforms=("spd",),
        match_tokens=("spreadtrum", "unisoc", "sprd", "sci_usb", "u2s"),
        local_tokens=("spd", "sprd", "unisoc", "spreadtrum"),
        vid_hint="1782:4D00",
        download_url="https://spdflashtool.com/driver/spd-usb-driver",
    ),
    DriverSpec(
        id="qcom_9008",
        name_ar="تعريف Qualcomm HS-USB QDLoader 9008",
        name_en="Qualcomm HS-USB QDLoader 9008",
        platforms=("qcom",),
        match_tokens=("qualcomm", "qcusbser", "qdloader", "9008"),
        local_tokens=("qcom", "qualcomm", "qdloader", "9008"),
        vid_hint="05C6:9008",
        download_url="https://gsmusbdriver.com/qualcomm-usb-driver",
    ),
    DriverSpec(
        id="samsung_usb",
        name_ar="تعريف Samsung Mobile USB (ADB / Download)",
        name_en="Samsung Mobile USB (ADB / Odin)",
        platforms=("samsung", "adb"),
        match_tokens=("samsung", "ssud", "ss_conn"),
        local_tokens=("samsung", "ssud"),
        vid_hint="04E8:6860 / 685D",
        download_url="https://developer.samsung.com/android-usb-driver",
    ),
    DriverSpec(
        id="android_adb",
        name_ar="تعريف Android ADB / Fastboot WinUSB",
        name_en="Google Android ADB / Fastboot WinUSB",
        platforms=("adb", "fastboot"),
        match_tokens=("android_winusb", "winusb", "google", "adb interface", "bootloader interface"),
        local_tokens=("adb", "winusb", "google", "fastboot"),
        vid_hint="ADB / Fastboot",
        download_url="https://developer.android.com/studio/run/win-usb",
    ),
)


@dataclass(frozen=True)
class DriverPackage:
    name: str
    path: str
    kind: str  # "inf" or "installer"


@dataclass
class DriverInstallResult:
    ok: bool
    installed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    output: list[str] = field(default_factory=list)
    already: list[str] = field(default_factory=list)  # present before, left alone
    reboot: bool = False  # Windows asked for a restart to finish


@dataclass(frozen=True)
class ProblemDevice:
    name: str
    status: str
    instance_id: str
    error_code: int = 0


@dataclass(frozen=True)
class DriverCheck:
    spec: DriverSpec
    status: str  # "installed" | "local_ready" | "missing" | "problem" | "linux_native"
    detail: str
    local_packages: tuple[DriverPackage, ...] = ()


@dataclass
class DriverAuditReport:
    platform_os: str
    checks: list[DriverCheck] = field(default_factory=list)
    problem_devices: list[ProblemDevice] = field(default_factory=list)
    local_packages: list[DriverPackage] = field(default_factory=list)
    error: str | None = None

    def for_platform(self, platform: str) -> list[DriverCheck]:
        wanted = platform.lower()
        return [c for c in self.checks if wanted in c.spec.platforms]

    @property
    def installed_count(self) -> int:
        return sum(1 for c in self.checks if c.status in ("installed", "linux_native"))

    def is_platform_ready(self, platform: str) -> bool:
        items = self.for_platform(platform)
        if not items:
            return True
        return all(c.status in ("installed", "linux_native") for c in items)


def scan_driver_folder(folder: str) -> list[DriverPackage]:
    """Find .inf driver files and .exe/.msi installers under ``folder``."""
    if not folder or not os.path.isdir(folder):
        return []
    found: list[DriverPackage] = []
    for root, _dirs, files in os.walk(folder):
        for name in sorted(files):
            lower = name.lower()
            full = os.path.join(root, name)
            rel = os.path.relpath(full, folder).replace("\\", "/")
            if lower.endswith(".inf"):
                found.append(DriverPackage(rel, full, "inf"))
            elif lower.endswith(_INSTALLERS):
                found.append(DriverPackage(rel, full, "installer"))
    return found


def _match_local_packages(spec: DriverSpec, packages: list[DriverPackage]) -> tuple[DriverPackage, ...]:
    matched = []
    for pkg in packages:
        low = pkg.name.lower()
        if any(tok in low for tok in spec.local_tokens):
            matched.append(pkg)
    return tuple(matched)


_PNP_PROBLEM_SCRIPT = (
    "$ErrorActionPreference='SilentlyContinue';"
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    "$d=@(Get-PnpDevice -PresentOnly | Where-Object { $_.Status -ne 'OK' -and "
    "($_.Class -in @('Ports','USB','USBDevice','AndroidUsbDeviceClass','Modem','Unknown') -or $_.InstanceId -like 'USB*') } | "
    "ForEach-Object { [pscustomobject]@{ name=[string]$_.FriendlyName; status=[string]$_.Status; "
    "id=[string]$_.InstanceId; code=[int]$_.Problem } });"
    "ConvertTo-Json -Compress -InputObject $d"
)


def usbdk_installed(run: Callable = subprocess.run) -> bool:
    """True when Windows knows the UsbDk driver service."""
    try:
        proc = run(
            ["sc", "query", "UsbDk"],
            capture_output=True, encoding="utf-8", errors="replace",
            timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        return False
    return proc.returncode == 0


def audit_windows_drivers(
    drivers_dir: str = "",
    run: Callable = subprocess.run,
    platform_name: str | None = None,
) -> DriverAuditReport:
    """Audit installed servicing drivers & broken USB/COM devices (read-only, never raises)."""
    plat = sys.platform if platform_name is None else platform_name
    local_pkgs = scan_driver_folder(drivers_dir)
    report = DriverAuditReport(platform_os=plat, local_packages=local_pkgs)

    if plat != "win32":
        for spec in DRIVER_CATALOG:
            matched = _match_local_packages(spec, local_pkgs)
            report.checks.append(
                DriverCheck(
                    spec=spec,
                    status="linux_native",
                    detail="Linux libusb / udev (Windows drivers not required)",
                    local_packages=matched,
                )
            )
        return report

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    driver_store_text = ""
    problems: list[ProblemDevice] = []

    try:
        pnp = run(
            ["pnputil", "/enum-drivers"],
            capture_output=True, encoding="utf-8", errors="replace",
            timeout=20, creationflags=flags,
        )
        driver_store_text = f"{pnp.stdout or ''}\n{pnp.stderr or ''}".lower()
    except Exception as exc:
        report.error = f"pnputil: {str(exc) or type(exc).__name__}"

    usbdk_service_ok = usbdk_installed(run)

    try:
        ps = run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PNP_PROBLEM_SCRIPT],
            capture_output=True, encoding="utf-8", errors="replace",
            timeout=20, creationflags=flags,
        )
        raw = (ps.stdout or "").strip().lstrip("\ufeff")
        if raw:
            rows = json.loads(raw)
            for row in (rows if isinstance(rows, list) else [rows]):
                if isinstance(row, dict):
                    problems.append(
                        ProblemDevice(
                            name=str(row.get("name") or "Unknown USB Device").strip(),
                            status=str(row.get("status") or "Error").strip(),
                            instance_id=str(row.get("id") or "").strip(),
                            error_code=int(row.get("code") or 0),
                        )
                    )
    except Exception:
        pass

    report.problem_devices = problems

    for spec in DRIVER_CATALOG:
        matched = _match_local_packages(spec, local_pkgs)
        in_store = any(tok in driver_store_text for tok in spec.match_tokens)
        if spec.id == "usbdk" and usbdk_service_ok:
            in_store = True

        # Check if any present problem device matches this driver's VID
        vid_prefix = spec.vid_hint.split(":")[0].upper() if ":" in spec.vid_hint else ""
        broken_match = [
            p for p in problems
            if vid_prefix and f"VID_{vid_prefix}" in p.instance_id.upper()
        ]
        if broken_match:
            dev = broken_match[0]
            code_txt = f" (Code {dev.error_code})" if dev.error_code else ""
            report.checks.append(
                DriverCheck(
                    spec=spec,
                    status="problem",
                    detail=f"⚠ جهاز به خطأ تعريف: {dev.name}{code_txt}",
                    local_packages=matched,
                )
            )
        elif in_store:
            report.checks.append(
                DriverCheck(
                    spec=spec,
                    status="installed",
                    detail="مثبّت في مستودع تعريفات ويندوز",
                    local_packages=matched,
                )
            )
        elif matched:
            names = ", ".join(p.name for p in matched[:2])
            report.checks.append(
                DriverCheck(
                    spec=spec,
                    status="local_ready",
                    detail=f"جاهز للتثبيت محليًا ({names})",
                    local_packages=matched,
                )
            )
        else:
            report.checks.append(
                DriverCheck(
                    spec=spec,
                    status="missing",
                    detail=f"غير مثبّت — أضف ملفات التعريف في مجلد drivers/ ({spec.vid_hint})",
                    local_packages=(),
                )
            )

    return report


def install_inf_drivers(
    folder: str,
    run: Callable = subprocess.run,
    platform_name: str | None = None,
) -> DriverInstallResult:
    """Install all .inf drivers in ``folder`` on Windows using pnputil."""
    plat = sys.platform if platform_name is None else platform_name
    if plat != "win32":
        return DriverInstallResult(
            False,
            failed=["driver installation via pnputil is only supported on Windows"],
        )
    packages = [pkg for pkg in scan_driver_folder(folder) if pkg.kind == "inf"]
    if not packages:
        return DriverInstallResult(False, failed=["no .inf driver files found"])

    installed: list[str] = []
    failed: list[str] = []
    reboot = False
    output: list[str] = []
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    for pkg in packages:
        try:
            proc = run(
                ["pnputil", "/add-driver", pkg.path, "/install"],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
                creationflags=flags,
            )
            detail = (proc.stdout or proc.stderr or "").strip()
            if detail:
                output.append(f"{pkg.name}: {detail}")
            if proc.returncode in (0, 259, 3010):
                # 0 = installed, 259 = already up to date, 3010 = reboot required
                installed.append(pkg.name)
                reboot = reboot or proc.returncode in (1641, 3010)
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


def install_driver_installers(
    folder: str,
    run: Callable = subprocess.run,
    platform_name: str | None = None,
    skip: Callable[[DriverPackage], bool] = lambda _pkg: False,
) -> DriverInstallResult:
    """Run bundled ``.msi``/``.exe`` driver installers (e.g. UsbDk) and wait.

    UsbDk — the libusb filter MediaTek BROM/Preloader reads need on Windows — is
    an MSI, so ``install_inf_drivers`` (pnputil, .inf only) cannot deploy it. This
    runs each installer: MSI via ``msiexec /i … /passive /norestart`` (a progress
    window plus the UAC elevation prompt), silent ``.exe`` with ``/S``.
    """
    plat = sys.platform if platform_name is None else platform_name
    if plat != "win32":
        return DriverInstallResult(
            False, failed=["running driver installers is only supported on Windows"])
    packages = [pkg for pkg in scan_driver_folder(folder) if pkg.kind == "installer"]
    if not packages:
        return DriverInstallResult(False, failed=["no .msi/.exe driver installers found"])

    installed: list[str] = []
    failed: list[str] = []
    reboot = False
    output: list[str] = []
    already: list[str] = []
    for pkg in packages:
        if skip(pkg):
            already.append(pkg.name)
            continue
        try:
            if pkg.path.lower().endswith(".msi"):
                # msiexec reads "/" as a switch; abspath gives backslashes on Windows.
                cmd = ["msiexec", "/i", os.path.abspath(pkg.path), "/passive", "/norestart"]
            else:
                cmd = [pkg.path, "/S"]
            proc = run(
                cmd, capture_output=True, encoding="utf-8",
                errors="replace", timeout=300,
            )
            # msiexec writes UTF-16
            detail = (proc.stdout or proc.stderr or "").replace("\0", "").strip()
            if detail:
                output.append(f"{pkg.name}: {detail}")
            if proc.returncode in (0, 1641, 3010):
                # 0 = installed, 1641 = reboot initiated, 3010 = reboot required
                installed.append(pkg.name)
                reboot = reboot or proc.returncode in (1641, 3010)
            elif proc.returncode == 1602:
                failed.append(f"{pkg.name} (ألغى المستخدم التثبيت)")
            elif proc.returncode == 1618:
                failed.append(f"{pkg.name} (تثبيت آخر قيد التنفيذ في ويندوز، أعد المحاولة بعده)")
            else:
                failed.append(f"{pkg.name} (exit {proc.returncode})")
        except Exception as exc:
            failed.append(f"{pkg.name}: {str(exc) or type(exc).__name__}")
    return DriverInstallResult(
        ok=bool(installed or already) and not failed,
        already=already,
        installed=installed,
        failed=failed,
        output=output,
        reboot=reboot,
    )


def install_all_drivers(
    folder: str,
    run: Callable = subprocess.run,
    platform_name: str | None = None,
) -> DriverInstallResult:
    """Install every driver in ``folder``: .inf packages, then UsbDk and other installers.

    Blocks until the installers end, so call it off the UI thread. A UsbDk that is
    already there is left alone rather than asking for elevation again.
    """
    plat = sys.platform if platform_name is None else platform_name
    if plat != "win32":
        return DriverInstallResult(
            False, failed=["driver installation is only supported on Windows"])
    kinds = {pkg.kind for pkg in scan_driver_folder(folder)}
    has_usbdk = usbdk_installed(run)
    parts = []
    if "inf" in kinds:
        parts.append(install_inf_drivers(folder, run, plat))
    if "installer" in kinds:
        parts.append(install_driver_installers(
            folder, run, plat,
            skip=lambda pkg: has_usbdk and "usbdk" in pkg.name.lower()))
    return DriverInstallResult(
        ok=bool(parts) and all(part.ok for part in parts),
        installed=[name for part in parts for name in part.installed],
        failed=[name for part in parts for name in part.failed],
        output=[line for part in parts for line in part.output],
        already=[name for part in parts for name in part.already],
        reboot=any(part.reboot for part in parts),
    )


def describe_install(result: DriverInstallResult) -> list[tuple[str, str]]:
    """The outcome as (text, console level) lines."""
    lines = []
    if result.installed:
        lines.append(("تم تثبيت: " + ", ".join(result.installed), "OK"))
    if result.already:
        lines.append(("مثبّت مسبقًا: " + ", ".join(result.already), "OK"))
    if result.failed:
        lines.append(("تعذّر تثبيت: " + "; ".join(result.failed), "WARN"))
    if result.reboot:
        lines.append(("أعد تشغيل الكمبيوتر لإكمال تثبيت التعريفات.", "WARN"))
    elif any("usbdk" in name.lower() for name in result.installed):
        lines.append(("إن لم يظهر هاتف ميدياتك فأعد تشغيل الكمبيوتر.", "INFO"))
    return lines or [("لا توجد ملفات تعريف في مجلد التعريفات.", "WARN")]


def launch_driver_installer(path: str, platform_name: str | None = None) -> tuple[bool, str]:
    """Launch a local Windows .exe/.msi driver installer safely."""
    plat = sys.platform if platform_name is None else platform_name
    if plat != "win32":
        return False, "تشغيل مثبّت التعريفات متاح على ويندوز فقط."
    if not path or not os.path.isfile(path):
        return False, f"ملف المثبّت غير موجود: {path}"
    try:
        if path.lower().endswith(".msi"):
            subprocess.Popen(["msiexec", "/i", path])
        else:
            subprocess.Popen([path])
        return True, f"✔ تم تشغيل المثبّت: {os.path.basename(path)}"
    except Exception as exc:
        return False, str(exc) or type(exc).__name__


def open_device_manager(platform_name: str | None = None) -> tuple[bool, str]:
    """Open Windows Device Manager (devmgmt.msc) so the technician can inspect COM/USB ports."""
    plat = sys.platform if platform_name is None else platform_name
    if plat != "win32":
        return False, "إدارة الأجهزة (devmgmt.msc) متاحة على ويندوز فقط."
    try:
        subprocess.Popen(["cmd", "/c", "start", "", "devmgmt.msc"],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return True, "✔ تم فتح إدارة الأجهزة (Device Manager)."
    except Exception as exc:
        return False, str(exc) or type(exc).__name__
