"""Unified Pre-Flight Firmware Validator across MTK, SPD, Qualcomm, and Samsung.

Implements Steps 5-9 of the professional flashing pipeline BEFORE any write begins:
1. Confirms target device identity when required (never flashes an unidentified phone blindly).
2. Verifies firmware compatibility (SoC/platform, model, Samsung BIT Anti-Rollback).
3. Verifies every required image exists, is non-empty, and passes binary format/checksum checks.
4. Automatically separates writable partitions from protected identity/boot partitions.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from sryatool.core.chips import same_chip
from sryatool.core.pac_extractor import parse_pac_header
from sryatool.core.security_inspector import parse_samsung_bit
from sryatool.core.sparse_image import SparseImageError, is_sparse_file, parse_sparse_image
from sryatool.core.types import DeviceInfo
from sryatool.engines.qcom_backend import parse_rawprogram_xml
from sryatool.firmware.samsung_parser import parse_samsung_package
from sryatool.scatter.parser import is_protected, parse_platform, parse_scatter, validate_images


@dataclass(frozen=True)
class FirmwareValidationReport:
    ok: bool
    platform: str  # "mtk" | "spd" | "qcom" | "samsung"
    summary: str
    writable_partitions: tuple[str, ...] = ()
    excluded_protected: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    metadata: dict[str, str] = field(default_factory=dict)


def validate_mtk_scatter(
    scatter_path: str | Path,
    firmware_dir: str | Path,
    device_info: DeviceInfo | None = None,
    require_device_identity: bool = False,
) -> FirmwareValidationReport:
    """Pre-flight validation for a MediaTek Scatter + raw/Android Sparse firmware folder."""
    errors: list[str] = []
    warnings: list[str] = []
    meta: dict[str, str] = {}

    if require_device_identity and (
        device_info is None or not (device_info.chipset or device_info.extra.get("hwcode") or device_info.model)
    ):
        errors.append("هوية الجهاز غير محددة: اقرأ معلومات الهاتف أولًا قبل التحقق من الفلاشة.")

    try:
        text = Path(scatter_path).read_text(encoding="utf-8-sig")
        parts = parse_scatter(text)
        fw_platform = parse_platform(text)
    except Exception as exc:
        return FirmwareValidationReport(False, "mtk", f"فشل قراءة ملف Scatter: {exc}", errors=(str(exc),))

    if fw_platform:
        meta["firmware_platform"] = fw_platform
    else:
        errors.append("ملف Scatter لا يحدد اسم المعالج (platform).")

    if device_info and fw_platform and device_info.extra.get("hwcode"):
        try:
            hw_int = int(str(device_info.extra["hwcode"]), 16)
            if not same_chip(fw_platform, hw_int):
                errors.append(
                    f"عدم تطابق المعالج: الفلاشة لمعالج {fw_platform} بينما الهاتف {device_info.chipset or hex(hw_int)}."
                )
        except ValueError:
            pass

    writable = [p for p in parts if p.is_download and p.file_name and not is_protected(p.name, "mtk")]
    excluded = [p.name for p in parts if is_protected(p.name, "mtk")]

    if not writable:
        errors.append("لا توجد أقسام قابلة للتفليش داخل ملف Scatter.")
    else:
        for problem in validate_images(writable, str(firmware_dir)):
            errors.append(problem)
        for p in writable:
            img_path = os.path.join(str(firmware_dir), p.file_name or "")
            if os.path.isfile(img_path) and is_sparse_file(img_path):
                try:
                    sp = parse_sparse_image(img_path)
                    if p.size > 0 and sp.unpacked_size > p.size:
                        errors.append(
                            f"{p.name}: حجم صورة Sparse بعد فك الضغط ({sp.unpacked_size}) أكبر من القسم ({p.size})."
                        )
                except SparseImageError as exc:
                    errors.append(f"{p.name}: صورة Android Sparse تالفة ({exc}).")

    if excluded:
        warnings.append(f"أقسام محمية مستبعدة تلقائيًا: {', '.join(excluded)}")

    ok = not errors
    summary = (
        f"✔ فلاشة MTK ({fw_platform or '?'}) متوافقة وجاهزة ({len(writable)} قسم قابل للكتابة)."
        if ok
        else f"✖ فشل التحقق من فلاشة MTK: {errors[0]}"
    )
    return FirmwareValidationReport(
        ok=ok,
        platform="mtk",
        summary=summary,
        writable_partitions=tuple(p.name for p in writable),
        excluded_protected=tuple(excluded),
        errors=tuple(errors),
        warnings=tuple(warnings),
        metadata=meta,
    )


def validate_spd_pac(
    pac_path: str | Path,
    device_info: DeviceInfo | None = None,
    require_device_identity: bool = False,
) -> FirmwareValidationReport:
    """Pre-flight validation for a Unisoc / Spreadtrum ``.pac`` firmware archive."""
    errors: list[str] = []
    warnings: list[str] = []
    meta: dict[str, str] = {}

    if require_device_identity and (
        device_info is None or not (device_info.chipset or device_info.model)
    ):
        errors.append("هوية جهاز Unisoc/SPD غير محددة: اقرأ معلومات الهاتف أولًا.")

    try:
        info = parse_pac_header(pac_path)
    except Exception as exc:
        return FirmwareValidationReport(False, "spd", f"ملف PAC غير صالح: {exc}", errors=(str(exc),))

    meta["product_name"] = info.product_name
    meta["product_version"] = info.product_version
    meta["pac_version"] = info.version

    has_fdl1 = any(e.file_id.upper() in ("FDL", "FDL1") or "fdl1" in e.file_name.lower() for e in info.entries)
    has_fdl2 = any(e.file_id.upper() == "FDL2" or "fdl2" in e.file_name.lower() for e in info.entries)
    if not (has_fdl1 and has_fdl2):
        errors.append("ملف PAC لا يحتوي على FDL1 وFDL2 مكتملين.")

    writable: list[str] = []
    excluded: list[str] = []
    for entry in info.entries:
        fid_low = entry.file_id.lower()
        if fid_low in ("fdl", "fdl1", "fdl2"):
            continue
        if is_protected(fid_low, "spd"):
            excluded.append(entry.file_id)
        else:
            writable.append(entry.file_id)

    if excluded:
        warnings.append(f"أقسام SPD محمية مستبعدة تلقائيًا: {', '.join(excluded)}")

    ok = not errors
    summary = (
        f"✔ فلاشة PAC ({info.product_name or Path(pac_path).name}) سليمة ({len(writable)} قسم + FDL1/FDL2)."
        if ok
        else f"✖ فشل التحقق من فلاشة PAC: {errors[0]}"
    )
    return FirmwareValidationReport(
        ok=ok,
        platform="spd",
        summary=summary,
        writable_partitions=tuple(writable),
        excluded_protected=tuple(excluded),
        errors=tuple(errors),
        warnings=tuple(warnings),
        metadata=meta,
    )


def validate_qcom_rawprogram(
    xml_path: str | Path,
    firmware_dir: str | Path,
    device_info: DeviceInfo | None = None,
    require_device_identity: bool = False,
) -> FirmwareValidationReport:
    """Pre-flight validation for Qualcomm EDL ``rawprogram*.xml`` firmware packages."""
    errors: list[str] = []
    warnings: list[str] = []

    if require_device_identity and (
        device_info is None or not (device_info.chipset or device_info.extra.get("hwid") or device_info.model)
    ):
        errors.append("هوية جهاز Qualcomm غير محددة: اقرأ HWID/PK_HASH أولًا.")

    try:
        items = parse_rawprogram_xml(Path(xml_path).read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return FirmwareValidationReport(False, "qcom", f"فشل تحليل rawprogram XML: {exc}", errors=(str(exc),))

    if not items:
        return FirmwareValidationReport(False, "qcom", "ملف rawprogram XML فارغ.", errors=("no downloadable items",))

    writable: list[str] = []
    excluded: list[str] = []
    for item in items:
        if is_protected(item.label, "qcom"):
            if item.label not in excluded:
                excluded.append(item.label)
            continue
        img = os.path.join(str(firmware_dir), item.filename)
        if not os.path.isfile(img) or os.path.getsize(img) == 0:
            errors.append(f"{item.label}: الملف مفقود أو فارغ ({item.filename})")
        else:
            writable.append(item.label)

    if excluded:
        warnings.append(f"أقسام Qualcomm الحساسة مستبعدة تلقائيًا: {', '.join(excluded)}")

    ok = not errors and bool(writable)
    summary = (
        f"✔ حزمة Qualcomm EDL جاهزة ({len(writable)} قسم قابل للكتابة، {len(excluded)} محمي)."
        if ok
        else f"✖ فشل التحقق من حزمة Qualcomm: {errors[0] if errors else 'لا توجد أقسام قابلة للكتابة'}"
    )
    return FirmwareValidationReport(
        ok=ok,
        platform="qcom",
        summary=summary,
        writable_partitions=tuple(writable),
        excluded_protected=tuple(excluded),
        errors=tuple(errors),
        warnings=tuple(warnings),
    )


def validate_samsung_odin(
    archive_paths: list[str | Path],
    device_info: DeviceInfo | None = None,
    require_device_identity: bool = False,
    verify_md5: bool = True,
) -> FirmwareValidationReport:
    """Pre-flight validation for official Samsung 1..4 file Odin packages (.tar/.tar.md5)."""
    dev_model = device_info.model if device_info else None
    dev_bit = parse_samsung_bit(device_info.build if device_info else None)
    pkg = parse_samsung_package(
        archive_paths,
        device_model=dev_model,
        device_bit=dev_bit,
        verify_md5=verify_md5,
    )
    errors = list(pkg.errors)
    if require_device_identity and not dev_model:
        errors.insert(0, "هوية هاتف سامسونج غير محددة: اقرأ الطراز ورقم الحماية (BIT) أولًا.")

    writable = tuple(e.partition_name for s in pkg.slots for e in s.writable_entries)
    excluded = tuple(sorted({e.partition_name for s in pkg.slots for e in s.protected_entries}))
    meta: dict[str, str] = {}
    if pkg.model_hint:
        meta["model"] = pkg.model_hint
    if pkg.bit_version is not None:
        meta["bit"] = str(pkg.bit_version)
    meta["slots"] = ", ".join(s.slot for s in pkg.slots)

    ok = not errors and bool(pkg.slots)
    bit_txt = f" | BIT {pkg.bit_version}" if pkg.bit_version is not None else ""
    summary = (
        f"✔ فلاشة سامسونج ({pkg.model_hint or '?'}{bit_txt}) سليمة ({len(writable)} قسم عبر {meta['slots']})."
        if ok
        else f"✖ فشل التحقق من فلاشة سامسونج: {errors[0]}"
    )
    return FirmwareValidationReport(
        ok=ok,
        platform="samsung",
        summary=summary,
        writable_partitions=writable,
        excluded_protected=excluded,
        errors=tuple(errors),
        warnings=pkg.warnings,
        metadata=meta,
    )
