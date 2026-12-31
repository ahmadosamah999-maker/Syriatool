"""3-Priority Operational Readiness Engine: 1. Drivers -> 2. Files/Loaders -> 3. Verified Ops. No Qt."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from sryatool.core.brand_loaders import find_brand_spd_fdls, scan_brand_loaders
from sryatool.core.drivers import DriverAuditReport
from sryatool.core.loader_resolver import resolve_loader
from sryatool.core.loaders import INDEX_NAME, load_index
from sryatool.core.qcom_loaders import load_firehose_index
from sryatool.engines.spd_backend import is_encrypted_fdl
from sryatool.firmware.validator import (
    FirmwareValidationReport,
    validate_mtk_scatter,
    validate_qcom_rawprogram,
    validate_samsung_odin,
    validate_spd_pac,
)


@dataclass(frozen=True)
class StageStatus:
    key: str       # "drivers" | "files" | "operations"
    state: str     # "ready" | "warn" | "missing"
    title_ar: str
    title_en: str
    detail_ar: str
    detail_en: str

    def title(self, lang: str = "ar") -> str:
        return self.title_ar if lang == "ar" else self.title_en

    def detail(self, lang: str = "ar") -> str:
        return self.detail_ar if lang == "ar" else self.detail_en


@dataclass
class OperationalReadiness:
    brand: str
    platform: str
    drivers_stage: StageStatus
    files_stage: StageStatus
    ops_stage: StageStatus
    global_da_count: int = 0
    global_preloader_count: int = 0
    brand_da_count: int = 0
    brand_preloader_count: int = 0
    spd_fdl_ready: bool = False
    qcom_firehose_count: int = 0
    recent_total: int = 0
    recent_verified_ok: int = 0
    recent_failed: int = 0
    loader_resolution: str = ""  # per-chip resolve_loader status, "" if chip not read
    action_hints: list[str] = field(default_factory=list)

    @property
    def all_ready(self) -> bool:
        return (
            self.drivers_stage.state == "ready"
            and self.files_stage.state == "ready"
            and self.ops_stage.state == "ready"
        )


def _count_files(folder: str, suffixes: tuple[str, ...]) -> int:
    if not folder or not os.path.isdir(folder):
        return 0
    total = 0
    for _root, _dirs, files in os.walk(folder):
        for name in files:
            if name.lower().endswith(suffixes):
                total += 1
    return total


def _files_stage_from_resolution(res) -> StageStatus:
    """Turn a per-chip LoaderResolution into the Files/Loaders stage (chip-specific)."""
    state = {"ready": "ready", "ambiguous": "warn"}.get(res.status, "missing")
    chip = res.chip or "?"
    titles = {
        "ready": (f"2. الملفات: لودر الشريحة {chip} جاهز", f"2. Files: Loader for {chip} Ready"),
        "ambiguous": (f"2. الملفات: عدة لودرات للشريحة {chip}", f"2. Files: Multiple loaders for {chip}"),
    }
    title_ar, title_en = titles.get(
        res.status,
        (f"2. الملفات: ينقص لودر الشريحة {chip}", f"2. Files: Missing loader for {chip}"),
    )
    return StageStatus(
        key="files", state=state,
        title_ar=title_ar, title_en=title_en,
        detail_ar=res.message_ar, detail_en=res.message_en,
    )


def evaluate_readiness(
    *,
    brand: str,
    platform: str,
    loaders_dir: str,
    driver_report: DriverAuditReport | None = None,
    settings=None,
    engines=None,
    chip_hwcode: int | None = None,
    chip_chipset: str | None = None,
    chip_model: str | None = None,
    qcom_hwid: str | None = None,
    qcom_pk_hash: str | None = None,
) -> OperationalReadiness:
    """Evaluate exact 3-step readiness: 1. Drivers -> 2. Files/Loaders -> 3. Verified Operations."""
    plat = (platform or "mtk").lower()
    hints: list[str] = []

    # --- PRIORITY 1: DRIVERS ---
    if driver_report is None:
        drv_stage = StageStatus(
            key="drivers",
            state="warn",
            title_ar="1. التعريفات: بانتظار الفحص",
            title_en="1. Drivers: Not Scanned",
            detail_ar="اضغط «فحص التعريفات» للتأكد من جاهزية منافذ USB.",
            detail_en="Click Scan Drivers to verify USB driver readiness.",
        )
    else:
        rel_checks = driver_report.for_platform(plat)
        broken = [c for c in rel_checks if c.status == "problem"]
        missing = [c for c in rel_checks if c.status in ("missing", "local_ready")]
        if broken:
            names = "، ".join(c.spec.name_ar for c in broken)
            drv_stage = StageStatus(
                key="drivers",
                state="missing",
                title_ar="1. التعريفات: خطأ في التعريف",
                title_en="1. Drivers: Driver Error",
                detail_ar=f"يوجد مثلث أصفر/خطأ: {names}",
                detail_en=f"PnP error detected on: {', '.join(c.spec.name_en for c in broken)}",
            )
            hints.append("أصلح تعريف USB الذي عليه خطأ في إدارة الأجهزة أو أعد التثبيت من زر «تثبيت تعريفات INF».")
        elif missing:
            names = "، ".join(c.spec.name_ar for c in missing)
            drv_stage = StageStatus(
                key="drivers",
                state="warn",
                title_ar=f"1. التعريفات: ينقص {len(missing)} تعريف",
                title_en=f"1. Drivers: {len(missing)} Missing",
                detail_ar=f"المطلوب لمنصة {plat.upper()}: {names}",
                detail_en=f"Needed for {plat.upper()}: {', '.join(c.spec.name_en for c in missing)}",
            )
            hints.append(f"ثبّت تعريفات {plat.upper()} أولاً قبل توصيل الهاتف.")
        else:
            drv_stage = StageStatus(
                key="drivers",
                state="ready",
                title_ar=f"1. التعريفات: جاهزة ({plat.upper()})",
                title_en=f"1. Drivers: Ready ({plat.upper()})",
                detail_ar=f"كل تعريفات {plat.upper()} اللازمة مثبّتة وجاهزة.",
                detail_en=f"All required {plat.upper()} drivers are ready.",
            )

    # --- PRIORITY 2: FILES & LOADERS ---
    inv = scan_brand_loaders(loaders_dir, brand) if loaders_dir else None
    brand_da = len(inv.mtk_da) if inv else 0
    brand_pl = len(inv.preloader) if inv else 0
    global_da = 0
    global_pl = 0
    qcom_fh = len(inv.qcom_firehose) if inv else 0

    if loaders_dir and os.path.isdir(loaders_dir):
        idx_path = os.path.join(loaders_dir, INDEX_NAME)
        if os.path.isfile(idx_path):
            try:
                global_da = len(load_index(idx_path))
            except Exception:
                global_da = 0
        global_pl = _count_files(os.path.join(loaders_dir, "preloaders"), (".bin",))
        try:
            qcom_fh = max(qcom_fh, len(load_firehose_index(loaders_dir)))
        except Exception:
            pass

    f1, f2 = find_brand_spd_fdls(loaders_dir, brand) if loaders_dir else ("", "")
    if (not f1 or not f2) and settings is not None:
        sf1 = getattr(settings, "spd_fdl1_file", "")
        sf2 = getattr(settings, "spd_fdl2_file", "")
        if sf1 and sf2 and os.path.isfile(sf1) and os.path.isfile(sf2):
            if not is_encrypted_fdl(sf1) and not is_encrypted_fdl(sf2):
                f1, f2 = sf1, sf2
    spd_ready = bool(f1 and f2)

    manual_da = bool(settings and getattr(settings, "da_file", "") and os.path.isfile(settings.da_file))
    manual_fh = bool(
        settings
        and getattr(settings, "qcom_firehose_file", "")
        and os.path.isfile(settings.qcom_firehose_file)
    )

    if plat == "mtk":
        total_da = global_da + brand_da + (1 if manual_da else 0)
        total_pl = global_pl + brand_pl
        if total_da > 0:
            files_stage = StageStatus(
                key="files",
                state="ready",
                title_ar="2. الملفات: لودرات MTK جاهزة",
                title_en="2. Files: MTK Loaders Ready",
                detail_ar=f"DA مفهرسة: {total_da} | Preloader: {total_pl} | خزنة {brand}: {brand_da} DA / {brand_pl} PL",
                detail_en=f"Indexed DA: {total_da} | Preloader: {total_pl} | {brand} Vault: {brand_da} DA / {brand_pl} PL",
            )
        else:
            files_stage = StageStatus(
                key="files",
                state="warn",
                title_ar="2. الملفات: لا توجد لودرات DA مخصّصة",
                title_en="2. Files: No Custom DA Pack",
                detail_ar="اضغط «تحميل حزمة MTK DA» أو «استيراد لودرات الشركة» للأجهزة الحديثة (V6).",
                detail_en="Download MTK DA pack or import brand loaders for modern V6 devices.",
            )
            hints.append("حمّل حزمة لودرات MediaTek DA/Preloader أو استوردها لخزنة الشركة لضمان نجاح BROM/Preloader V6.")
    elif plat == "spd":
        if spd_ready:
            files_stage = StageStatus(
                key="files",
                state="ready",
                title_ar="2. الملفات: FDL1 و FDL2 جاهزان",
                title_en="2. Files: FDL1 & FDL2 Ready",
                detail_ar=f"تم التحقق من ملفي FDL الخام ({os.path.basename(f1)} + {os.path.basename(f2)}).",
                detail_en=f"Verified raw FDL pair ({os.path.basename(f1)} + {os.path.basename(f2)}).",
            )
        else:
            files_stage = StageStatus(
                key="files",
                state="missing",
                title_ar="2. الملفات: ينقص FDL1 / FDL2",
                title_en="2. Files: Missing FDL1 / FDL2",
                detail_ar="استخرج FDL1 و FDL2 من فلاشة .pac أو استوردهما لخزنة الشركة (لا يُقبل ملف Pandora مشفّر).",
                detail_en="Extract FDL1 & FDL2 from .pac firmware or import raw bins into brand vault.",
            )
            hints.append("أضف ملفي FDL1 و FDL2 الخام عبر «استخراج من .pac» في قسم SPD الشامل قبل العمل.")
    elif plat == "qcom":
        total_fh = qcom_fh + (1 if manual_fh else 0)
        if total_fh > 0:
            files_stage = StageStatus(
                key="files",
                state="ready",
                title_ar="2. الملفات: Firehose جاهز",
                title_en="2. Files: Firehose Ready",
                detail_ar=f"ملفات Firehose المفحوصة: {total_fh} (مطابقة HWID / PK_HASH تلقائية).",
                detail_en=f"Verified Firehose loaders: {total_fh} (auto HWID / PK_HASH match).",
            )
        else:
            files_stage = StageStatus(
                key="files",
                state="missing",
                title_ar="2. الملفات: ينقص ملف Firehose (.elf/.mbn)",
                title_en="2. Files: Missing Firehose Loader",
                detail_ar="استورد ملفات prog_firehose_*.elf/.mbn في خزنة الشركة أو الإعدادات.",
                detail_en="Import prog_firehose_*.elf/.mbn loaders into the brand vault or Settings.",
            )
            hints.append("استورد ملف Firehose (.elf/.mbn) متوافق مع معالج الهاتف قبل عمليات Qualcomm EDL 9008.")
    else:
        files_stage = StageStatus(
            key="files",
            state="ready",
            title_ar="2. الملفات: أدوات ADB / Fastboot جاهزة",
            title_en="2. Files: ADB / Fastboot Ready",
            detail_ar="أوضاع ADB و Fastboot لا تحتاج لودر خارجي.",
            detail_en="ADB & Fastboot modes require no external binary loader.",
        )

    # --- PER-CHIP REFINEMENT: the loader for THIS device's chip (Chimera-style) ---
    loader_res_status = ""
    if any((chip_hwcode is not None, chip_chipset, qcom_hwid, qcom_pk_hash)):
        try:
            resolution = resolve_loader(
                loaders_dir, plat,
                hwcode=chip_hwcode, chipset=chip_chipset, model=chip_model,
                hw_id=qcom_hwid, pk_hash=qcom_pk_hash,
            )
        except Exception:
            resolution = None
        if resolution is not None and resolution.status in ("ready", "missing", "invalid", "ambiguous"):
            loader_res_status = resolution.status
            files_stage = _files_stage_from_resolution(resolution)
            if resolution.status != "ready":
                hints.append(resolution.message_ar)

    # --- PRIORITY 3: VERIFIED OPERATIONS ---
    eng = getattr(engines, plat, None) if engines is not None else None
    writing = bool(getattr(eng, "writing_enabled", False)) if eng is not None else False
    store = getattr(engines, "report_store", None) if engines is not None else None
    recs = store.recent(100) if store is not None else []
    recent_total = len(recs)
    recent_ok = sum(1 for r in recs if r.get("ok") and r.get("verified"))
    recent_fail = sum(1 for r in recs if not r.get("ok"))

    if eng is None:
        ops_stage = StageStatus(
            key="operations",
            state="missing",
            title_ar=f"3. العمليات: محرك {plat.upper()} غير متوفر",
            title_en=f"3. Operations: {plat.upper()} Engine Missing",
            detail_ar="تأكد من وجود ملفات المحرك داخل مجلد vendor/ أو التثبيت الكامل.",
            detail_en="Ensure engine binaries are bundled in vendor/.",
        )
        hints.append(f"محرك {plat.upper()} غير مثبّت في هذه النسخة.")
    elif not writing:
        ops_stage = StageStatus(
            key="operations",
            state="warn",
            title_ar="3. العمليات: وضع القراءة الآمنة فقط",
            title_en="3. Operations: Read-Only Safe Mode",
            detail_ar=(
                f"القراءة والنسخ الاحتياطي جاهزان | الكتابة/FRP مقفلة للأمان | "
                f"العمليات المُتحقَّق منها: {recent_ok}/{recent_total}"
            ),
            detail_en=(
                f"Read & Backup ready | Write/FRP locked | "
                f"Verified ops: {recent_ok}/{recent_total}"
            ),
        )
    else:
        ops_stage = StageStatus(
            key="operations",
            state="ready",
            title_ar="3. العمليات: جاهز للتنفيذ والتحقق الكامل",
            title_en="3. Operations: Ready (Write + Verify ON)",
            detail_ar=(
                f"محرك {plat.upper()} نشط مع قفل الجهاز وحماية NV/EFS | "
                f"عمليات ناجحة مُتحقَّق منها: {recent_ok}/{recent_total}"
            ),
            detail_en=(
                f"{plat.upper()} engine armed with lock & NV/EFS guard | "
                f"Verified successful ops: {recent_ok}/{recent_total}"
            ),
        )

    return OperationalReadiness(
        brand=brand,
        platform=plat,
        drivers_stage=drv_stage,
        files_stage=files_stage,
        ops_stage=ops_stage,
        global_da_count=global_da,
        global_preloader_count=global_pl,
        brand_da_count=brand_da,
        brand_preloader_count=brand_pl,
        spd_fdl_ready=spd_ready,
        qcom_firehose_count=qcom_fh,
        recent_total=recent_total,
        recent_verified_ok=recent_ok,
        recent_failed=recent_fail,
        loader_resolution=loader_res_status,
        action_hints=hints,
    )


def inspect_any_firmware(paths: list[str | Path], device_info=None) -> FirmwareValidationReport:
    """Unified pre-flight validator for MTK Scatter (.txt), SPD (.pac), QCOM (.xml), and Samsung (.tar/.tar.md5)."""
    if not paths:
        return FirmwareValidationReport(
            platform="unknown", ok=False, errors=("لم يتم اختيار أي ملف فلاشة للفحص.",)
        )
    first = Path(paths[0])
    low = first.name.lower()
    if low.endswith((".tar", ".tar.md5", ".md5")):
        return validate_samsung_odin(paths, device_info=device_info)
    if low.endswith(".pac"):
        return validate_spd_pac(first)
    if low.endswith(".xml"):
        return validate_qcom_rawprogram(first, first.parent)
    if low.endswith(".txt"):
        return validate_mtk_scatter(first, first.parent, device_info=device_info)
    return FirmwareValidationReport(
        platform="unknown",
        ok=False,
        errors=(f"صيغة الملف غير مدعومة للفحص التلقائي: {first.name} (المدعوم: .txt / .pac / .xml / .tar / .tar.md5)",),
    )
