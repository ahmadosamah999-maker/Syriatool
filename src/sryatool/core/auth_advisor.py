"""Authorized-model authentication advisor (pure Python, no Qt).

For each device authentication mode it states which OFFICIAL, manufacturer-signed
artifact the technician must supply to flash within the authorized model, and it
guarantees that identity/NV partitions stay read-only. It NEVER describes or
enables an authentication bypass: for locked modes (MTK DA V6, Qualcomm Firehose
VIP) the only path it offers is the official signed loader. ``can_proceed`` is
fail-closed — a locked mode without its official artifact cannot proceed.

This is the authorized way to *support* modern protocols (signed LOKE, Firehose
VIP, DA V6 on a locked BROM), not to defeat them.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AuthRequirement:
    auth_mode: str
    needs_official_artifact: bool   # True when a signed file must be supplied
    artifact_ar: str                # the official file the technician must provide
    artifact_en: str
    summary_ar: str
    summary_en: str
    identity_readonly: bool = True  # invariant: identity/NV is never written

    def can_proceed(self, has_official_artifact: bool) -> bool:
        """Fail-closed: a mode needing an official artifact can't proceed without it."""
        return (not self.needs_official_artifact) or bool(has_official_artifact)

    def artifact(self, lang: str = "ar") -> str:
        return self.artifact_ar if lang == "ar" else self.artifact_en

    def summary(self, lang: str = "ar") -> str:
        return self.summary_ar if lang == "ar" else self.summary_en


_REQUIREMENTS: dict[str, AuthRequirement] = {
    # MediaTek -------------------------------------------------------------
    "brom_exploit": AuthRequirement(
        "brom_exploit", False,
        "فلاشة رسمية (Scatter) موقّعة", "Official signed firmware (Scatter)",
        "BROM مفتوح: استخدم الفلاشة الرسمية الموقّعة فقط. الهوية للقراءة فقط.",
        "Open BROM: use official signed firmware only. Identity stays read-only."),
    "preloader_emi": AuthRequirement(
        "preloader_emi", True,
        "Preloader/EMI رسمي مطابق للموديل", "Matching official Preloader/EMI",
        "يتطلب Preloader/EMI رسمياً مطابقاً للموديل عند BIT الأعلى. لا تجاوز. الهوية للقراءة فقط.",
        "Needs the model's official Preloader/EMI on higher BIT. No bypass. Identity read-only."),
    "da_v6_auth": AuthRequirement(
        "da_v6_auth", True,
        "Download Agent (DA) رسمي موقّع من الشركة", "Official manufacturer-signed Download Agent (DA)",
        "BROM مقفل (DA V6): يتطلب DA رسمياً موقّعاً من الشركة؛ لا يُتجاوز القفل. الهوية للقراءة فقط.",
        "Locked BROM (DA V6): requires the manufacturer's signed DA; the lock is not bypassed. Identity read-only."),
    # Unisoc / SPD ---------------------------------------------------------
    "signed_fdl": AuthRequirement(
        "signed_fdl", True,
        "FDL1/FDL2 موقّعان من فلاشة الجهاز الرسمية", "Signed FDL1/FDL2 from the device's official firmware",
        "Unisoc بحماية Secure Boot: يتطلب FDL1/FDL2 موقّعين مستخرجين من الفلاشة الرسمية. الهوية للقراءة فقط.",
        "Unisoc Secure Boot: requires signed FDL1/FDL2 extracted from official firmware. Identity read-only."),
    # Qualcomm EDL 9008 ----------------------------------------------------
    "firehose_no_auth": AuthRequirement(
        "firehose_no_auth", True,
        "Firehose programmer مطابق للمعالج", "Firehose programmer matching the SoC",
        "Qualcomm No-Auth: يتطلب Firehose مطابقاً للمعالج. انسخ modemst1/2 وfsg وpersist أولاً. الهوية للقراءة فقط.",
        "Qualcomm No-Auth: needs a SoC-matched Firehose. Back up modemst1/2, fsg, persist first. Identity read-only."),
    "firehose_vip_auth": AuthRequirement(
        "firehose_vip_auth", True,
        "Firehose موقّع مطابق لـ PK_HASH (رسمي)", "Signed, PK_HASH-matched official Firehose",
        "Qualcomm VIP/Auth: يتطلب Firehose موقّعاً مطابقاً لـ PK_HASH؛ لا يُتجاوز التوقيع. الهوية للقراءة فقط.",
        "Qualcomm VIP/Auth: requires a signed PK_HASH-matched Firehose; the signature is not bypassed. Identity read-only."),
    # Samsung Odin ---------------------------------------------------------
    "odin_signed": AuthRequirement(
        "odin_signed", True,
        "فلاشة Odin رسمية موقّعة (BL/AP/CP/CSC)", "Official signed Odin firmware (BL/AP/CP/CSC)",
        "Samsung Odin/LOKE: يتطلب فلاشة رسمية موقّعة؛ يُرفض تخفيض BIT. EFS/الهوية للقراءة فقط.",
        "Samsung Odin/LOKE: requires official signed firmware; a BIT downgrade is refused. EFS/identity read-only."),
}

# Public SoC -> authentication family, so new chips are recognised and routed to
# the authorized requirement. Facts about which security the silicon uses; it
# carries no exploit data, hwids or loader binaries.
_SOC_AUTH: dict[str, str] = {
    # Unisoc (signed FDL / Secure Boot)
    "T606": "signed_fdl", "T612": "signed_fdl", "T616": "signed_fdl",
    "T620": "signed_fdl", "T760": "signed_fdl", "T820": "signed_fdl",
    # Qualcomm (VIP / signed Firehose on modern SoCs)
    "SM4375": "firehose_vip_auth", "SM6375": "firehose_vip_auth",
    "SM7325": "firehose_vip_auth",
}

# A generic fallback never weakens the identity-read-only invariant.
_FALLBACK = AuthRequirement(
    "unknown", True,
    "ملف رسمي موقّع مطابق للجهاز", "Official signed file matching the device",
    "وضع مصادقة غير معروف: استخدم ملفاً رسمياً موقّعاً فقط. الهوية للقراءة فقط.",
    "Unknown auth mode: use an official signed file only. Identity read-only.")


def requirement_for(auth_mode: str) -> AuthRequirement:
    """The official-artifact requirement for an auth mode (fail-closed fallback)."""
    return _REQUIREMENTS.get(auth_mode, _FALLBACK)


def requirement_for_profile(model) -> AuthRequirement:
    """Requirement for a ModelProfile. A Samsung phone flashed over its own
    Odin/Download protocol needs signed Odin firmware; a Samsung phone on an MTK
    or Unisoc board keeps that chip's own auth mode."""
    if getattr(model, "platform", "") == "samsung":
        return _REQUIREMENTS["odin_signed"]
    return requirement_for(model.security.auth_mode)


def auth_mode_for_soc(soc: str | None) -> str | None:
    """Recognise a SoC (e.g. new Unisoc/Qualcomm) and return its auth family."""
    if not soc:
        return None
    return _SOC_AUTH.get(soc.strip().upper())
