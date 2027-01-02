"""Authorized MTK FRP Google & Infinix/Transsion Maintenance Workflow.

Enforces customer ownership confirmation, live partition verification, DA/SLA
honesty (never bypasses SLA/Secure Boot/Cloud locks; reports AUTHENTICATION_REQUIRED),
and mandatory independent post-erase blank-check verification.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from sryatool.mtk.errors import (
    MtkErrorCode,
    MtkErrorDetail,
    VerificationOutcome,
    make_error,
)

TRANSSION_BRANDS = frozenset({"infinix", "tecno", "itel", "transsion"})
FRP_PARTITION_CANDIDATES = ("frp", "persistent")


@dataclass(frozen=True)
class FrpExecutionResult:
    outcome: VerificationOutcome
    target_partition: str = ""
    brand_scope: str = ""
    message_ar: str = ""
    message_en: str = ""
    errors: tuple[MtkErrorDetail, ...] = ()


def is_transsion_brand(brand: str | None) -> bool:
    return (brand or "").strip().lower() in TRANSSION_BRANDS


def execute_authorized_mtk_frp(
    *,
    available_partitions: list[str] | tuple[str, ...],
    customer_ownership_confirmed: bool,
    brand: str = "",
    sla_required: bool = False,
    cloud_anti_theft_locked: bool = False,
    erase_fn: Callable[[str], bool],
    blank_check_fn: Callable[[str], bool],
) -> FrpExecutionResult:
    """Run authorized FRP Google reset on MTK (including Infinix/Tecno/Itel) with blank check."""
    scope = "Infinix/Transsion" if is_transsion_brand(brand) else (brand or "Generic MTK")

    if not customer_ownership_confirmed:
        return FrpExecutionResult(
            outcome=VerificationOutcome.FAILED,
            brand_scope=scope,
            message_ar="يجب تأكيد ملكية العميل وموافقته الصريحة قبل مسح قسم FRP.",
            message_en="Customer ownership confirmation is required before erasing FRP.",
            errors=(make_error(MtkErrorCode.OPERATION_CANCELLED, "frp_precheck", raw_detail="Ownership not confirmed"),),
        )

    if cloud_anti_theft_locked:
        return FrpExecutionResult(
            outcome=VerificationOutcome.FAILED,
            brand_scope=scope,
            message_ar="الجهاز مقفل سحابياً (Transsion/Cloud Anti-Theft) — يلزم فك القفل عبر المسار الرسمي لصاحب الحساب.",
            message_en="Cloud anti-theft lock detected; official account-owner authorization is required.",
            errors=(make_error(MtkErrorCode.AUTHENTICATION_REQUIRED, "frp_precheck", raw_detail="Cloud lock active"),),
        )

    if sla_required:
        return FrpExecutionResult(
            outcome=VerificationOutcome.FAILED,
            brand_scope=scope,
            message_ar="الجهاز يطلب مصادقة SLA/DAA رسمية — أضف ملف DA V6/Auth الموقّع من الشركة المصنّعة.",
            message_en="Device requires official SLA/DAA authentication (provide signed vendor DA V6/Auth).",
            errors=(make_error(MtkErrorCode.AUTHENTICATION_REQUIRED, "frp_auth", raw_detail="SLA required"),),
        )

    part_map = {p.lower(): p for p in available_partitions}
    target = next((part_map[c] for c in FRP_PARTITION_CANDIDATES if c in part_map), None)
    if target is None:
        return FrpExecutionResult(
            outcome=VerificationOutcome.FAILED,
            brand_scope=scope,
            message_ar="لم يُعثر على قسم frp في خريطة أقسام الجهاز الحالية.",
            message_en="No frp partition found in the live device partition map.",
            errors=(make_error(MtkErrorCode.PARTITION_MAP_MISMATCH, "frp_locate", raw_detail="frp partition missing"),),
        )

    if not erase_fn(target):
        return FrpExecutionResult(
            outcome=VerificationOutcome.FAILED,
            target_partition=target,
            brand_scope=scope,
            message_ar=f"فشل مسح قسم {target}.",
            message_en=f"Failed to erase partition {target}.",
            errors=(make_error(MtkErrorCode.WRITE_VERIFICATION_FAILED, "frp_erase"),),
        )

    if not blank_check_fn(target):
        return FrpExecutionResult(
            outcome=VerificationOutcome.FAILED,
            target_partition=target,
            brand_scope=scope,
            message_ar=f"فشل التحقق البعدي (blank_check) لقسم {target} — القسم لم يُصفَّر فعلياً.",
            message_en=f"Post-erase blank check failed for {target}.",
            errors=(make_error(MtkErrorCode.WRITE_VERIFICATION_FAILED, "frp_verify"),),
        )

    return FrpExecutionResult(
        outcome=VerificationOutcome.SUCCESS_VERIFIED,
        target_partition=target,
        brand_scope=scope,
        message_ar=f"✔ تم مسح قسم {target} ({scope}) والتحقق البعدي بنجاح.",
        message_en=f"Partition {target} ({scope}) erased and independently verified.",
    )
