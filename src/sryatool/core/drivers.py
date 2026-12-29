"""Local driver package discovery and Windows installation helper. No Qt here."""

import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field

_INSTALLERS = (".exe", ".msi")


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
            else:
                failed.append(f"{pkg.name} (exit {proc.returncode})")
        except Exception as exc:
            failed.append(f"{pkg.name}: {str(exc) or type(exc).__name__}")
    return DriverInstallResult(
        ok=bool(installed) and not failed,
        installed=installed,
        failed=failed,
        output=output,
    )
