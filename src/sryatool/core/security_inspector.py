"""Security & Protection Inspector: Samsung BIT, Android patch, MTK SBC/SLA/DAA, SPD Secure Boot."""

from __future__ import annotations

import re
from dataclasses import dataclass

from sryatool.core.models_db import ModelProfile
from sryatool.core.types import DeviceInfo, DeviceMode

# Samsung PDA/Build binary revision pattern, e.g. A145FXXU6CXA1 or TP1A.220624.014.A145FXXS4BWL2
_SAMSUNG_BUILD_RE = re.compile(
    r"(?:^|[._\s-])([A-Z]\d{3}[A-Z0-9]{1,3})([A-Z]{2})([US])([0-9A-Z])[A-Z0-9]{3,5}(?:$|[._\s-])"
)
_MTK_FLAG_RE = re.compile(r"\b(SBC|SLA|DAA|SWJTAG|MEID)\s*[:=]\s*(True|False|1|0)\b", re.IGNORECASE)


def parse_samsung_bit(build: str | None) -> int | None:
    """Extract the numeric Samsung Binary/BIT (SW REV) from an Android build ID, or None."""
    if not build:
        return None
    match = _SAMSUNG_BUILD_RE.search(build.strip().upper())
    if not match:
        return None
    rev_char = match.group(4)
    if rev_char.isdigit():
        return int(rev_char)
    if "A" <= rev_char <= "Z":
        return 10 + (ord(rev_char) - ord("A"))
    return None


def parse_mtk_security_flags(log: str | None) -> dict[str, bool]:
    """Parse MediaTek BROM security fuses (SBC/SLA/DAA/SWJTAG) from mtkclient logs."""
    flags: dict[str, bool] = {}
    if not log:
        return flags
    for key, val in _MTK_FLAG_RE.findall(log):
        flags[key.upper()] = val.lower() in ("true", "1")
    return flags


@dataclass(frozen=True)
class SecurityReport:
    level: str  # "safe" | "caution" | "restricted"
    samsung_bit: int | None
    patch_date: str | None
    mtk_flags: dict[str, bool]
    auth_mode: str
    summary_ar: str
    summary_en: str
    details_ar: tuple[str, ...]
    details_en: tuple[str, ...]
    recommendations_ar: tuple[str, ...]
    recommendations_en: tuple[str, ...]

    def summary(self, lang: str = "ar") -> str:
        return self.summary_ar if lang == "ar" else self.summary_en

    def details(self, lang: str = "ar") -> tuple[str, ...]:
        return self.details_ar if lang == "ar" else self.details_en

    def recommendations(self, lang: str = "ar") -> tuple[str, ...]:
        return self.recommendations_ar if lang == "ar" else self.recommendations_en

    def format_lines(self, lang: str = "ar") -> list[str]:
        lines = [self.summary(lang)]
        lines.extend(self.details(lang))
        lines.extend(self.recommendations(lang))
        return lines


def inspect_security(
    info: DeviceInfo | None = None,
    model: ModelProfile | None = None,
    raw_log: str = "",
) -> SecurityReport:
    """Analyze device telemetry and/or model profile to classify protection level safely."""
    level = "safe"
    details_ar: list[str] = []
    details_en: list[str] = []
    rec_ar: list[str] = []
    rec_en: list[str] = []

    samsung_bit = parse_samsung_bit(info.build if info else None)
    patch_date = (info.security_patch or "").strip() or None if info else None
    mtk_flags = parse_mtk_security_flags(raw_log)
    if info and isinstance(info.extra.get("security_flags"), dict):
        for k, v in info.extra["security_flags"].items():
            mtk_flags[str(k).upper()] = bool(v)

    auth_mode = model.security.auth_mode if model else "unknown"
    brom_status = model.security.brom_status if model else ""
    max_bit = model.security.max_supported_bit if model else None

    # 1. Model static protection profile
    if model is not None:
        if brom_status == "auth_v6" or auth_mode == "da_v6_auth":
            level = "caution"
            details_ar.append(f"بروتوكول الحماية: DA V6 / Preloader Auth ({model.soc})")
            details_en.append(f"Protection protocol: DA V6 / Preloader Auth ({model.soc})")
            rec_ar.append("تأكد من وجود ملف DA V6 متوافق وملف Preloader المطابق للموديل.")
            rec_en.append("Ensure a compatible DA V6 binary and matching Preloader file are loaded.")
        elif brom_status == "preloader_only":
            level = "caution"
            details_ar.append("وضع BROM مقيد على أغلب التحديثات؛ يعتمد على Preloader/EMI.")
            details_en.append("BROM is restricted on recent builds; relies on Preloader/EMI.")
            rec_ar.append("استخدم وضع اتصال Auto أو Serial COM مع ملف Preloader المطابق.")
            rec_en.append("Use Auto or Serial COM transport with a matching Preloader file.")
        elif brom_status == "signed_fdl":
            level = "caution"
            details_ar.append(f"حماية Unisoc Secure Boot ({model.soc}): يتطلب FDL1/FDL2 خام موقّعين.")
            details_en.append(f"Unisoc Secure Boot ({model.soc}): requires raw signed FDL1/FDL2.")
            rec_ar.append("استخرج FDL1 وFDL2 من فلاشة .pac الرسمية من صفحة الإعدادات (تجنب ملفات Pandora).")
            rec_en.append("Extract raw FDL1/FDL2 from official .pac firmware in Settings (no Pandora files).")
        elif brom_status == "firehose_vip_auth" or auth_mode == "firehose_vip_auth":
            level = "caution"
            details_ar.append(f"حماية Qualcomm EDL VIP / Auth ({model.soc}): يتطلب Firehose مطابق لـ PK_HASH.")
            details_en.append(f"Qualcomm EDL VIP / Auth ({model.soc}): requires PK_HASH-matched Firehose.")
            rec_ar.append("تحقق من مطابقة HWID وPK_HASH في الإعدادات واحفظ نسخة احتياطية من modemst1/2 وfsg وpersist أولًا.")
            rec_en.append("Verify HWID & PK_HASH match in Settings and back up modemst1/2, fsg and persist first.")
            rec_ar.append("ملاحظة: بعض الشركات (مثل شاومي) تقفل EDL خلف Firehose موقّع/حساب مصرّح؛ بدونه لا يمكن الخدمة عبر EDL — وهذا قفل من الشركة لا عيب في الأداة.")
            rec_en.append("Note: some vendors (e.g. Xiaomi) gate EDL behind a signed Firehose / authorized account; without it, EDL servicing is not possible — a vendor lock, not a tool fault.")
        elif brom_status == "firehose_no_auth" or auth_mode == "firehose_no_auth":
            details_ar.append(f"معالج كوالكوم ({model.soc}) يدعم Firehose قياسي بدون مصادقة سحابية (No-Auth).")
            details_en.append(f"Qualcomm SoC ({model.soc}) supports standard No-Auth Firehose programmer.")
            rec_ar.append("انسخ أقسام الشبكة (modemst1 وmodemst2 وfsg وpersist) احتياطيًا قبل أي عملية.")
            rec_en.append("Back up EFS/NV partitions (modemst1, modemst2, fsg, persist) before servicing.")
        elif brom_status == "open":
            details_ar.append(f"حماية قياسية مدعومة بالكامل عبر BROM/Preloader ({model.soc}).")
            details_en.append(f"Standard protection fully supported via BROM/Preloader ({model.soc}).")

    # 2. Live Samsung BIT check
    if samsung_bit is not None:
        details_ar.append(f"حماية سامسونج المكتشفة: BIT {samsung_bit} (Binary U{samsung_bit}/S{samsung_bit})")
        details_en.append(f"Detected Samsung Security: BIT {samsung_bit} (Binary U{samsung_bit}/S{samsung_bit})")
        if max_bit is not None and samsung_bit > max_bit:
            level = "restricted"
            details_ar.append(
                f"تنبيه: BIT {samsung_bit} أعلى من الحد المفتوح لـ BROM (BIT {max_bit})."
            )
            details_en.append(
                f"Warning: BIT {samsung_bit} exceeds open BROM limit (BIT {max_bit})."
            )
            rec_ar.append(
                "BROM مغلق بحماية eFuse على هذا الإصدار؛ استخدم Preloader/EMI مطابق أو DA موقّع وتجنب التفليش العشوائي."
            )
            rec_en.append(
                "BROM is locked by eFuse on this revision; use matching Preloader/EMI or authorized DA."
            )
        elif max_bit is not None:
            details_ar.append(f"إصدار BIT {samsung_bit} ضمن النطاق المدعوم (حتى BIT {max_bit}).")
            details_en.append(f"BIT {samsung_bit} is within the supported range (up to BIT {max_bit}).")

    # 3. Live Android security patch date
    if patch_date:
        details_ar.append(f"تحديث الأمان (Security Patch): {patch_date}")
        details_en.append(f"Android Security Patch: {patch_date}")
        year_match = re.match(r"^(20\d{2})", patch_date)
        if year_match and int(year_match.group(1)) >= 2024 and level == "safe":
            level = "caution"
            rec_ar.append("تحديث أمان حديث (2024+): يُنصح بأخذ نسخة احتياطية للأقسام قبل أي تعديل.")
            rec_en.append("Recent security patch (2024+): back up critical partitions before making changes.")

    # 4. Live MTK fuse flags (SBC / SLA / DAA)
    if mtk_flags:
        active = [k for k, v in sorted(mtk_flags.items()) if v]
        if active:
            details_ar.append(f"فيوزات حماية MTK المفعّلة: {', '.join(active)}")
            details_en.append(f"Active MTK security fuses: {', '.join(active)}")
            if mtk_flags.get("SLA") or mtk_flags.get("DAA"):
                if level == "safe":
                    level = "caution"
                rec_ar.append("حماية SLA/DAA مفعّلة؛ سيتولى mtkclient تجاوز مصادقة الاتصال أو استخدام DA المطابق.")
                rec_en.append("SLA/DAA active; mtkclient will handle handshake bypass or use matching DA.")

    # 4b. Live Qualcomm Sahara HWID / PK_HASH telemetry
    if info and info.extra.get("pk_hash"):
        pk = str(info.extra["pk_hash"])
        hwid = str(info.extra.get("hwid") or "—")
        details_ar.append(f"معرّف كوالكوم Sahara: HWID={hwid} | PK_HASH={pk[:16]}…")
        details_en.append(f"Qualcomm Sahara ID: HWID={hwid} | PK_HASH={pk[:16]}…")

    # 5. Live loader_error from MTK / QCOM backend
    if info and info.extra.get("loader_error"):
        level = "restricted"
        err = str(info.extra["loader_error"])
        details_ar.append(f"حالة اللودر: {err}")
        details_en.append(f"Loader status: {err}")
        rec_ar.append("أضف ملف DA/Preloader متوافق مع هذا المعالج من صفحة الإعدادات قبل المتابعة.")
        rec_en.append("Add a compatible DA/Preloader for this chipset in Settings before proceeding.")

    # 6. Summary banner
    if level == "restricted":
        summary_ar = "حماية عالية / مقيدة — راجع التوصيات قبل التنفيذ"
        summary_en = "High / Restricted Security — review recommendations before running"
    elif level == "caution":
        summary_ar = "حماية متوسطة / تتطلب لودر أو وضع اتصال محدد"
        summary_en = "Moderate Security — requires specific loader or connection mode"
    else:
        summary_ar = "حماية قياسية — جاهز للعمليات المدعومة بأمان"
        summary_en = "Standard Security — ready for supported operations"

    if not details_ar and info is not None and info.mode is DeviceMode.MTP:
        details_ar.append("تمت القراءة عبر MTP فقط؛ فعّل تصحيح USB أو وصّل بوضع الفلاش لفحص الحماية بدقة.")
        details_en.append("Read via MTP only; enable USB debugging or connect in flash mode for full security check.")

    return SecurityReport(
        level=level,
        samsung_bit=samsung_bit,
        patch_date=patch_date,
        mtk_flags=mtk_flags,
        auth_mode=auth_mode,
        summary_ar=summary_ar,
        summary_en=summary_en,
        details_ar=tuple(details_ar),
        details_en=tuple(details_en),
        recommendations_ar=tuple(rec_ar),
        recommendations_en=tuple(rec_en),
    )
