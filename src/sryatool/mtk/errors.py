"""Standardized MTK Engine error taxonomy (18 codes), verification outcomes, and capability states.

Implements Sections 14, 18, and 23 of SYRIATOOL — MTK ENGINE V1.0.
Pure Python (no Qt).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


class MtkErrorCode(str, Enum):
    USB_DISCONNECTED = "USB_DISCONNECTED"
    DRIVER_NOT_FOUND = "DRIVER_NOT_FOUND"
    DRIVER_ERROR = "DRIVER_ERROR"
    UNSUPPORTED_CHIP = "UNSUPPORTED_CHIP"
    UNKNOWN_BOOT_MODE = "UNKNOWN_BOOT_MODE"
    DA_NOT_COMPATIBLE = "DA_NOT_COMPATIBLE"
    AUTHENTICATION_REQUIRED = "AUTHENTICATION_REQUIRED"
    SECURE_BOOT_REJECTED = "SECURE_BOOT_REJECTED"
    STORAGE_INITIALIZATION_FAILED = "STORAGE_INITIALIZATION_FAILED"
    PARTITION_MAP_MISMATCH = "PARTITION_MAP_MISMATCH"
    READ_ACCESS_DENIED = "READ_ACCESS_DENIED"
    BACKUP_INCOMPLETE = "BACKUP_INCOMPLETE"
    IMAGE_HASH_MISMATCH = "IMAGE_HASH_MISMATCH"
    FIRMWARE_SIGNATURE_INVALID = "FIRMWARE_SIGNATURE_INVALID"
    FIRMWARE_COMPATIBILITY_FAILED = "FIRMWARE_COMPATIBILITY_FAILED"
    WRITE_VERIFICATION_FAILED = "WRITE_VERIFICATION_FAILED"
    DEVICE_NOT_BOOTING = "DEVICE_NOT_BOOTING"
    OPERATION_CANCELLED = "OPERATION_CANCELLED"


class VerificationOutcome(str, Enum):
    """Independent post-operation verification states (Section 14)."""

    SUCCESS_VERIFIED = "SUCCESS_VERIFIED"
    SUCCESS_WITH_WARNINGS = "SUCCESS_WITH_WARNINGS"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    NOT_VERIFIED = "NOT_VERIFIED"


class CapabilityState(str, Enum):
    """Explicit progression of device readiness (Section 23)."""

    DETECTED = "Detected"
    IDENTIFIED = "Identified"
    CONNECTED = "Connected"
    AUTHORIZED = "Authorized"
    READABLE = "Readable"
    WRITABLE = "Writable"
    VERIFIED = "Verified"


@dataclass(frozen=True)
class MtkErrorDetail:
    code: MtkErrorCode
    message_ar: str
    message_en: str
    failed_stage: str
    recovery_suggestion_ar: str
    recovery_suggestion_en: str
    log_ref: str = ""
    raw_detail: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "error_code": self.code.value,
            "message_ar": self.message_ar,
            "message_en": self.message_en,
            "failed_stage": self.failed_stage,
            "safe_recovery_suggestion_ar": self.recovery_suggestion_ar,
            "safe_recovery_suggestion_en": self.recovery_suggestion_en,
            "log_ref": self.log_ref,
            "raw_detail": self.raw_detail,
        }


class MtkEngineError(RuntimeError):
    """Exception carrying a structured ``MtkErrorDetail``."""

    def __init__(self, detail: MtkErrorDetail):
        self.detail = detail
        super().__init__(f"[{detail.code.value}] {detail.message_en}")


_CATALOG: dict[MtkErrorCode, tuple[str, str, str, str]] = {
    MtkErrorCode.USB_DISCONNECTED: (
        "انقطع اتصال USB بالهاتف أثناء الجلسة.",
        "USB connection to the device was lost during the session.",
        "افحص الكابل ومنفذ USB الخلفي، ثم أعد توصيل الهاتف مطفأً.",
        "Inspect the USB cable/rear port and reconnect the powered-off phone.",
    ),
    MtkErrorCode.DRIVER_NOT_FOUND: (
        "تعريف MediaTek/UsbDk غير مثبّت لهذا الجهاز.",
        "Required MediaTek VCOM or UsbDk driver is not installed.",
        "ثبّت التعريف الرسمي الموقّع (MediaTek VCOM / UsbDk) وأعد تشغيل ويندوز.",
        "Install the official signed driver (MediaTek VCOM / UsbDk) and reboot Windows.",
    ),
    MtkErrorCode.DRIVER_ERROR: (
        "أبلغ ويندوز عن خطأ في تشغيل تعريف USB للجهاز.",
        "Windows reported a USB driver error for this device.",
        "افتح إدارة الأجهزة وتحقق من رمز الخطأ وأعد تثبيت التعريف الرسمي.",
        "Check Device Manager problem code and reinstall the official driver.",
    ),
    MtkErrorCode.UNSUPPORTED_CHIP: (
        "معالج MediaTek المكتشف غير مدعوم في جدول التعريفات أو اللودرات الحالية.",
        "Detected MediaTek chipset is not supported by the loaded configuration.",
        "أضف ملف DA رسمي متوافق مع رمز العتاد (HW Code) لهذا المعالج.",
        "Provide an official DA compatible with this chipset HW Code.",
    ),
    MtkErrorCode.UNKNOWN_BOOT_MODE: (
        "تعذّر تحديد وضع إقلاع الهاتف بدقة (BROM / Preloader / ADB).",
        "Unable to determine the phone boot mode reliably.",
        "افصل الكابل وأطفئ الهاتف تماماً ثم أعد التوصيل بالوضع المطلوب.",
        "Disconnect, power off the phone completely, and reconnect in the target mode.",
    ),
    MtkErrorCode.DA_NOT_COMPATIBLE: (
        "ملف Download Agent (DA) غير متوافق مع هذه الشريحة أو الجيل (V3/V5/V6).",
        "Download Agent (DA) is incompatible with this chip or protocol generation.",
        "اختر ملف DA مطابقاً للشركة المصنّعة وجيل البروتوكول (V5 أو V6).",
        "Select a vendor-matched DA matching the chipset and protocol generation.",
    ),
    MtkErrorCode.AUTHENTICATION_REQUIRED: (
        "الجهاز يتطلب مصادقة رسمية (SLA / DAA / Auth) قبل السماح بالوصول.",
        "Device requires official authentication (SLA / DAA / Auth) before access.",
        "استخدم المسار الرسمي أو ملف التفويض الموقّع من الشركة المصنّعة.",
        "Use the official manufacturer authorization/signed auth path.",
    ),
    MtkErrorCode.SECURE_BOOT_REJECTED: (
        "رفض Secure Boot تحميل اللودر أو الصورة لعدم تطابق التوقيع (PK_HASH / DAA).",
        "Secure Boot rejected the loader or image due to signature mismatch.",
        "تأكد من استخدام ملف DA وPreloader رسميّين وموقّعين لنفس الموديل.",
        "Use unmodified official signed DA and Preloader for the exact model.",
    ),
    MtkErrorCode.STORAGE_INITIALIZATION_FAILED: (
        "فشل تهيئة ذاكرة التخزين (EMI / DRAM / eMMC / UFS).",
        "Storage or memory initialization failed (EMI / DRAM / eMMC / UFS).",
        "تأكد من مطابقة ملف Preloader/EMI للوحة الجهاز وفحص سلامة الذاكرة.",
        "Verify the Preloader/EMI matches the device board and check storage health.",
    ),
    MtkErrorCode.PARTITION_MAP_MISMATCH: (
        "تعارض بين خريطة أقسام الجهاز الفعلية (GPT/PMT) وملف Scatter.",
        "Mismatch detected between the live device partition table and Scatter.",
        "أوقف الكتابة فوراً وراجع تقرير مقارنة العناوين والأحجام قبل أي تفليش.",
        "Abort writes and review the partition comparison report before flashing.",
    ),
    MtkErrorCode.READ_ACCESS_DENIED: (
        "رفض الجهاز قراءة هذا القسم المحمي بالسياسة الأمنية.",
        "Device denied read access to this protected partition.",
        "سُجّل القسم كمحمي؛ تابع قراءة الأقسام المسموح بها فقط.",
        "Partition recorded as protected; read only authorized partitions.",
    ),
    MtkErrorCode.BACKUP_INCOMPLETE: (
        "النسخة الاحتياطية غير مكتملة أو ينقصها قسم أو ملف تحقق.",
        "Backup is incomplete or missing expected bytes/verification artifacts.",
        "لا تعتمد هذه النسخة للاستعادة؛ أعد النسخ الاحتياطي باتصال مستقر.",
        "Do not use this backup for restore; re-run backup with a stable USB link.",
    ),
    MtkErrorCode.IMAGE_HASH_MISMATCH: (
        "بصمة SHA-256 لملف الصورة لا تطابق البصمة المتوقعة.",
        "Image SHA-256 digest does not match the expected checksum.",
        "أعد تنزيل ملف Firmware الرسمي وتحقق من سلامته قبل المحاولة مجدداً.",
        "Re-download the official firmware file and re-verify SHA-256.",
    ),
    MtkErrorCode.FIRMWARE_SIGNATURE_INVALID: (
        "توقيع حزمة Firmware غير صالح أو غير موثّق.",
        "Firmware package signature is invalid or unverified.",
        "استخدم حزمة Firmware رسمية موقّعة ومطابقة لموديل ومنطقة الجهاز.",
        "Use an official signed firmware package matching model and region.",
    ),
    MtkErrorCode.FIRMWARE_COMPATIBILITY_FAILED: (
        "حزمة Firmware غير متوافقة مع موديل الجهاز أو المعالج أو إصدار Anti-Rollback.",
        "Firmware package is incompatible with device model, SoC, or Anti-Rollback.",
        "طابق الموديل واللوحة والمنطقة وإصدار الحماية (BIT/ARB) قبل التفليش.",
        "Match model, board, region, and rollback revision before flashing.",
    ),
    MtkErrorCode.WRITE_VERIFICATION_FAILED: (
        "فشل التحقق المستقل بعد الكتابة (عدم تطابق الحجم أو البصمة).",
        "Independent post-write verification failed (size or hash mismatch).",
        "لا تفصل الهاتف عشوائياً؛ راجع السجل وأعد التحقق من القسم المستهدف.",
        "Inspect the operation log and re-verify the target partition safely.",
    ),
    MtkErrorCode.DEVICE_NOT_BOOTING: (
        "لم يُقلع الهاتف إلى النظام بعد العملية.",
        "Device did not boot into Android OS after the operation.",
        "افحص وضع الإقلاع الحالي واستعد النسخة الاحتياطية الموثّقة للجهاز نفسه.",
        "Inspect boot state and restore the verified backup for this exact device.",
    ),
    MtkErrorCode.OPERATION_CANCELLED: (
        "أُلغيت العملية بأمان بناءً على طلب المستخدم.",
        "Operation was safely cancelled at the user's request.",
        "أعد توصيل الهاتف عند الرغبة في بدء جلسة جديدة.",
        "Reconnect the phone when ready to start a new session.",
    ),
}


def strip_ansi(text: str | None) -> str:
    return _ANSI_RE.sub("", text or "")


def make_error(
    code: MtkErrorCode,
    failed_stage: str,
    *,
    raw_detail: str = "",
    log_ref: str = "",
) -> MtkErrorDetail:
    msg_ar, msg_en, rec_ar, rec_en = _CATALOG[code]
    return MtkErrorDetail(
        code=code,
        message_ar=msg_ar,
        message_en=msg_en,
        failed_stage=failed_stage,
        recovery_suggestion_ar=rec_ar,
        recovery_suggestion_en=rec_en,
        log_ref=log_ref,
        raw_detail=strip_ansi(raw_detail).strip(),
    )


def classify_mtk_log_error(
    log_text: str | None,
    failed_stage: str = "connection",
    log_ref: str = "",
) -> MtkErrorDetail:
    """Map raw MTK/BROM/Preloader/DA log text into a standardized ``MtkErrorDetail``."""
    clean = strip_ansi(log_text)
    low = clean.lower()

    if any(k in low for k in ("cancelled", "canceled", "user abort")):
        code = MtkErrorCode.OPERATION_CANCELLED
    elif any(k in low for k in ("0x1d18", "sla_challenge", "status_sla", "sla required", "auth file", "auth_needed")):
        code = MtkErrorCode.AUTHENTICATION_REQUIRED
    elif any(k in low for k in ("daa_sig_verify", "sec_img_type", "pk_hash", "secure boot", "status_sec_")):
        code = MtkErrorCode.SECURE_BOOT_REJECTED
    elif any(k in low for k in ("emi", "dram", "storage_init", "ext_ram", "ufs_init", "emmc_init")):
        code = MtkErrorCode.STORAGE_INITIALIZATION_FAILED
    elif any(k in low for k in ("unsupported", "da not compatible", "da_hash_mismatch", "invalid da", "wrong da")):
        code = MtkErrorCode.DA_NOT_COMPATIBLE
    elif any(k in low for k in ("usbdk", "no backend", "libusb", "driver not found", "code 28")):
        code = MtkErrorCode.DRIVER_NOT_FOUND
    elif any(k in low for k in ("disconnected", "pipe error", "device disappeared", "no such device")):
        code = MtkErrorCode.USB_DISCONNECTED
    elif any(k in low for k in ("read_denied", "access denied", "protected partition", "security deny")):
        code = MtkErrorCode.READ_ACCESS_DENIED
    elif any(k in low for k in ("partition_map", "gpt mismatch", "scatter mismatch")):
        code = MtkErrorCode.PARTITION_MAP_MISMATCH
    elif any(k in low for k in ("sha256", "hash mismatch", "checksum mismatch")):
        code = MtkErrorCode.IMAGE_HASH_MISMATCH
    elif any(k in low for k in ("error on sending payload", "kamakiri", "brom disabled", "unknown boot")):
        code = MtkErrorCode.UNKNOWN_BOOT_MODE
    else:
        code = MtkErrorCode.DRIVER_ERROR

    return make_error(code, failed_stage, raw_detail=clean[-400:], log_ref=log_ref)
