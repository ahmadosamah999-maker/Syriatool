"""Samsung Download Mode & Odin Firmware Engine. Pure Python, no Qt.

Provides:
- Download Mode device telemetry reading (Model, BIT/SW REV, CSC, FRP/KG) via injectable backend;
- Official 4-file Samsung firmware inspection & Anti-Rollback BIT validation;
- Guarded flash planning (excludes EFS/sec_efs/cpefs/steady/param automatically);
- Strict fail-closed write protection (writing_enabled is False by default).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.firmware.samsung_parser import SamsungFirmwarePackage, parse_samsung_package
from sryatool.firmware.validator import FirmwareValidationReport, validate_samsung_odin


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


class _ReadOnlySamsungBackend:
    """Default safe read-only backend when no Odin protocol driver/CLI is attached."""

    def __init__(self, allow_write: bool = False):
        self._allow_write = allow_write

    @property
    def writing_enabled(self) -> bool:
        return self._allow_write

    def set_writing_enabled(self, enabled: bool) -> None:
        self._allow_write = bool(enabled)

    def read_download_info(self) -> dict:
        return {
            "status": "none",
            "error": (
                "لم يُعثر على جهاز سامسونج في وضع Download Mode (04E8:685D). "
                "أدخل الهاتف وضع الداونلود وتأكد من تعريف Samsung Mobile USB."
            ),
        }

    def reboot_normal(self) -> bool:
        return False


class SamsungEngine:
    """Dedicated Samsung servicing & official Odin package engine."""

    def __init__(self, backend: SamsungBackend | None = None):
        self._backend = backend or _ReadOnlySamsungBackend()

    @property
    def writing_enabled(self) -> bool:
        return bool(getattr(self._backend, "writing_enabled", False))

    def set_writing_enabled(self, enabled: bool) -> None:
        setter = getattr(self._backend, "set_writing_enabled", None)
        if setter is not None:
            setter(enabled)

    def read_info(self) -> DeviceInfo:
        """Read Samsung Download Mode telemetry (Model, Build/BIT, CSC, FRP/KG)."""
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
        on_line("✔ تم إرسال أمر الخروج من وضع Download Mode." if ok else "✖ تعذّر إرسال أمر الخروج من وضع Download.")
        return ok
