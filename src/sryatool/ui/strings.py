"""UI strings: Arabic first, English as the fallback."""

_STRINGS: dict[str, tuple[str, str]] = {
    # key: (Arabic, English)
    "connect": ("الاتصال", "Connect"),
    "device_info": ("معلومات الجهاز", "Device info"),
    "mtk_flash": ("تفليش MTK", "MTK flash"),
    "logs": ("السجل", "Logs"),
    "connect_hint": ("وصّل الهاتف بكابل USB.", "Connect the phone with a USB cable."),
    "device_info_hint": ("لا توجد معلومات للجهاز بعد.", "No device information yet."),
    "mtk_flash_hint": ("التفليش غير مفعّل بعد.", "Flashing is not available yet."),
    "not_wired": (
        "كشف الأجهزة غير مفعّل بعد.",
        "Device detection is not available yet.",
    ),
}


def tr(key: str, lang: str = "ar") -> str:
    """Return the text for ``key``; English if ``lang`` is not Arabic or has none."""
    arabic, english = _STRINGS[key]
    return arabic if lang == "ar" and arabic else english
