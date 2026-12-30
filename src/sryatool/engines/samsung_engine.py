"""Samsung Download Mode & Odin Firmware Engine. Pure Python, no Qt.

Provides:
- Real Samsung Download Mode USB/COM detection (VID 0x04E8 PIDs 0x685D/0x6601/0x68C3)
  and read-only Odin LOKE handshake probe (b"ODIN" -> b"LOKE");
- Optional Heimdall CLI integration if placed in vendor/samsung/ or PATH;
- Official 1..4 file Samsung .tar/.tar.md5 inspection, streaming MD5, Anti-Rollback BIT
  guard, and automatic EFS/calibration partition exclusion;
- Strict fail-closed write protection (writing_enabled is False by default).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.firmware.samsung_parser import SamsungFirmwarePackage, parse_samsung_package
from sryatool.firmware.validator import FirmwareValidationReport, validate_samsung_odin

SAMSUNG_VID = 0x04E8
SAMSUNG_DOWNLOAD_PIDS = frozenset({0x685D, 0x6601, 0x68C3})


class SamsungBackend(Protocol):
    writing_enabled: bool

    def read_download_info(self) -> dict: ...
    def reboot_normal(self) -> bool: ...


@dataclass
class SamsungFlashPlan:
    ok: bool
    slots: tuple[str, ...] = ()
    writable_partitions: tuple[str, ...] = ()
    excluded_protected: tuple[str, ...] = ()
    model: str | None = None
    bit_version: int | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def default_heimdall_command(bundle_dir: str | None = None) -> list[str] | None:
    """Locate optional Heimdall CLI in vendor/samsung/ or on system PATH."""
    if bundle_dir:
        for name in ("heimdall.exe", "heimdall"):
            candidate = os.path.join(bundle_dir, "vendor", "samsung", name)
            if os.path.isfile(candidate):
                return [candidate]
    found = shutil.which("heimdall")
    return [found] if found else None


def find_samsung_download_port(list_ports_fn: Callable[[], list] | None = None) -> tuple[str, int, int] | None:
    """Find a Samsung Download Mode serial/modem port (04E8:685D / 6601 / 68C3)."""
    if list_ports_fn is None:
        try:
            from serial.tools import list_ports
            list_ports_fn = list_ports.comports
        except Exception:
            return None
    try:
        ports = list_ports_fn()
    except Exception:
        return None
    for port in ports:
        vid = getattr(port, "vid", None)
        pid = getattr(port, "pid", None)
        desc = f"{getattr(port, 'description', '')} {getattr(port, 'hwid', '')}".lower()
        if vid == SAMSUNG_VID and pid in SAMSUNG_DOWNLOAD_PIDS:
            return (port.device, int(vid), int(pid))
        if vid == SAMSUNG_VID and ("download" in desc or "odin" in desc or "modem" in desc):
            return (port.device, int(vid), int(pid or 0))
    return None


def probe_odin_loke_handshake(
    port_name: str,
    serial_factory: Callable | None = None,
    timeout: float = 2.0,
) -> tuple[bool, str]:
    """Perform a read-only Samsung Odin LOKE handshake probe (b'ODIN' -> b'LOKE').

    Never writes to flash or alters device state; only verifies the Download Mode
    bootloader responds to the standard LOKE greeting.
    """
    if serial_factory is None:
        try:
            import serial
            serial_factory = serial.Serial
        except Exception as exc:
            return False, f"pyserial غير متوفر: {exc}"
    try:
        with serial_factory(port_name, baudrate=115200, timeout=timeout) as ser:
            ser.write(b"ODIN")
            reply = ser.read(4)
            if reply == b"LOKE":
                return True, "LOKE"
            return False, f"رد غير متوقع ({reply!r})" if reply else "لا يوجد رد LOKE"
    except Exception as exc:
        return False, str(exc) or type(exc).__name__


class SamsungDownloadBackend:
    """Real read-only Samsung Download Mode detector & LOKE handshake backend."""

    def __init__(
        self,
        allow_write: bool = False,
        list_ports_fn: Callable[[], list] | None = None,
        serial_factory: Callable | None = None,
        heimdall_cmd: list[str] | None = None,
        run_fn: Callable = subprocess.run,
    ):
        self._allow_write = allow_write
        self._list_ports_fn = list_ports_fn
        self._serial_factory = serial_factory
        self._heimdall_cmd = heimdall_cmd
        self._run_fn = run_fn

    @property
    def writing_enabled(self) -> bool:
        return self._allow_write

    def set_writing_enabled(self, enabled: bool) -> None:
        self._allow_write = bool(enabled)

    def read_download_info(self) -> dict:
        found = find_samsung_download_port(self._list_ports_fn)
        if found is None:
            return {
                "status": "none",
                "error": (
                    "لم يُعثر على جهاز سامسونج في وضع Download Mode (04E8:685D). "
                    "أدخل الهاتف وضع الداونلود وتأكد من تعريف Samsung Mobile USB."
                ),
            }
        port_name, vid, pid = found
        loke_ok, detail = probe_odin_loke_handshake(port_name, self._serial_factory)
        return {
            "port": port_name,
            "usb": f"{vid:04X}:{pid:04X}",
            "loke_handshake": "OK (LOKE)" if loke_ok else f"Pending ({detail})",
            "flash_support": "inspect_only" if not self._heimdall_cmd else "heimdall_cli",
        }

    def reboot_normal(self) -> bool:
        if not self._heimdall_cmd:
            return False
        try:
            proc = self._run_fn(
                [*self._heimdall_cmd, "close-pc-screen", "--no-reboot"],
                capture_output=True,
                timeout=15,
            )
            return proc.returncode == 0
        except Exception:
            return False


class SamsungEngine:
    """Dedicated Samsung servicing, Download Mode LOKE probe & official Odin package engine."""

    def __init__(self, backend: SamsungBackend | None = None):
        self._backend = backend or SamsungDownloadBackend()

    @property
    def writing_enabled(self) -> bool:
        return bool(getattr(self._backend, "writing_enabled", False))

    def set_writing_enabled(self, enabled: bool) -> None:
        setter = getattr(self._backend, "set_writing_enabled", None)
        if setter is not None:
            setter(enabled)

    def read_info(self) -> DeviceInfo:
        """Probe Samsung Download Mode port & LOKE handshake (never writes to flash)."""
        raw = self._backend.read_download_info()
        extra = dict(raw)
        model = extra.pop("model", None)
        build = extra.pop("build", None)
        chipset = extra.pop("chipset", None)
        storage = extra.pop("storage", None)
        return DeviceInfo(
            mode=DeviceMode.SAMSUNG_DOWNLOAD,
            brand="Samsung",
            model=model,
            build=build,
            chipset=chipset,
            storage=storage,
            extra=extra,
        )

    def inspect_firmware(
        self,
        archive_paths: list[str | Path],
        device_info: DeviceInfo | None = None,
        verify_md5: bool = True,
    ) -> FirmwareValidationReport:
        """Validate official Samsung 1..4 file Odin archives (MD5, BIT Anti-Rollback, EFS guard)."""
        return validate_samsung_odin(
            archive_paths,
            device_info=device_info,
            verify_md5=verify_md5,
        )

    def plan_flash(
        self,
        archive_paths: list[str | Path],
        device_info: DeviceInfo | None = None,
        verify_md5: bool = True,
    ) -> SamsungFlashPlan:
        """Build a verified, EFS-safe Samsung Odin flash plan (refuses BIT downgrade & bad MD5)."""
        pkg: SamsungFirmwarePackage = parse_samsung_package(
            archive_paths,
            device_model=device_info.model if device_info else None,
            device_bit=None,
            verify_md5=verify_md5,
        )
        rep = self.inspect_firmware(archive_paths, device_info=device_info, verify_md5=verify_md5)
        errors = list(rep.errors)
        if not self.writing_enabled:
            errors.append("عمليات الكتابة والتفليش مقفلة (وضع القراءة فقط).")
        return SamsungFlashPlan(
            ok=not errors and pkg.ok,
            slots=tuple(s.slot for s in pkg.slots),
            writable_partitions=rep.writable_partitions,
            excluded_protected=rep.excluded_protected,
            model=pkg.model_hint,
            bit_version=pkg.bit_version,
            errors=tuple(errors),
            warnings=rep.warnings,
        )

    def reboot_normal(self, on_line: Callable[[str], None] = lambda _s: None) -> bool:
        ok = bool(self._backend.reboot_normal())
        on_line("✔ تم إرسال أمر الخروج من وضع Download Mode." if ok else "✖ تعذّر إرسال أمر الخروج من وضع Download (يتطلب Heimdall أو ضغط خفض الصوت + التشغيل 7 ثوانٍ).")
        return ok
