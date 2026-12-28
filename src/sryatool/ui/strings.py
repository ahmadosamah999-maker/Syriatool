"""UI strings: Arabic first, English as the fallback."""

_STRINGS: dict[str, tuple[str, str]] = {
    # key: (Arabic, English)
    "connect": ("الاتصال", "Connect"),
    "device_info": ("معلومات الجهاز", "Device info"),
    "backup": ("النسخ الاحتياطي", "Backup"),
    "mtk_flash": ("تفليش MTK", "MTK flash"),
    "logs": ("السجل", "Logs"),
    "connect_hint": ("وصّل الهاتف بكابل USB.", "Connect the phone with a USB cable."),
    "device_info_hint": ("لا توجد معلومات للجهاز بعد.", "No device information yet."),
    "mtk_flash_hint": ("اختر ملف scatter من مجلد الفيرموير.",
                       "Pick the scatter file in the firmware folder."),
    # Connection
    "device_connected": ("تم توصيل جهاز", "Device connected"),
    "device_disconnected": ("تم فصل جهاز", "Device disconnected"),
    "unrecognized_mode": ("الوضع غير معروف", "unrecognized mode"),
    "mode_adb": ("وضع ADB", "ADB mode"),
    "mode_fastboot": ("وضع Fastboot", "Fastboot mode"),
    "mode_mtk_brom": ("ميدياتك BROM", "MediaTek BROM"),
    "mode_mtk_preloader": ("ميدياتك Preloader", "MediaTek Preloader"),
    "mode_spd_download": ("وضع تنزيل SPD", "SPD download mode"),
    "mode_qualcomm_edl": ("وضع Qualcomm EDL", "Qualcomm EDL"),
    "mode_samsung_download": ("وضع تنزيل سامسونج", "Samsung download mode"),
    "usb_error": ("تعذّر فحص منافذ USB", "Could not scan USB"),
    # Settings
    "settings": ("الإعدادات", "Settings"),
    "mtk_files": ("ملفات ميدياتك", "MediaTek files"),
    "files_hint": ("جهّز هذه الملفات بنفسك، فالبرنامج لا يتضمنها. ملف preloader اختياري، "
                   "ويلزم غالبًا في وضع BROM.",
                   "Supply these yourself; the program does not include them. The "
                   "preloader is optional, but BROM mode often needs it."),
    "da_file": ("ملف DA", "DA file"),
    "preloader_file": ("ملف preloader", "Preloader file"),
    "pick_file": ("اختيار…", "Pick…"),
    "clear_file": ("إزالة", "Clear"),
    "file_not_set": ("لم يُحدَّد", "Not set"),
    "file_missing": ("الملف غير موجود", "file not found"),
    "language": ("اللغة", "Language"),
    "language_hint": ("تتغير اللغة عند تشغيل البرنامج من جديد.",
                      "The language changes the next time the program starts."),
    "drivers": ("التعريفات", "Drivers"),
    "drivers_hint": ("نزّل التعريفات من مواقعها الرسمية. تحتاج أيضًا تعريف MediaTek VCOM "
                     "إن ظهرت علامة تعجب في إدارة الأجهزة.",
                     "Get the drivers from their official sites. You also need the MediaTek "
                     "VCOM driver if Device Manager shows a warning sign."),
    "driver_usbdk": ("UsbDk — لهواتف ميدياتك المطفأة (BROM)",
                     "UsbDk — for powered-off MediaTek phones (BROM)"),
    "driver_google": ("Google USB — لوضع ADB", "Google USB — for ADB mode"),
    # Reports
    "save_support": ("حفظ تقرير للدعم الفني…", "Save a report for support…"),
    "support_hint": ("عند أي خطأ احفظ التقرير وأرسله للدعم. لا يحتوي IMEI ولا اسم المستخدم.",
                     "After any error, save the report and send it to support. "
                     "It holds no IMEI or user name."),
    "copy_report": ("نسخ", "Copy"),
    "save_report": ("حفظ التقرير…", "Save report…"),
    "copied": ("نُسخت معلومات الجهاز", "Device details copied"),
    "saved_to": ("حُفظ الملف في", "Saved to"),
    "save_failed": ("تعذّر حفظ الملف", "Could not save the file"),
    "unexpected_error": ("خطأ غير متوقع (التفاصيل في تقرير الدعم)",
                         "Unexpected error (details are in the support report)"),
    # Device information
    "read_info": ("قراءة المعلومات", "Read device info"),
    "wait_mtk": ("انتظار هاتف ميدياتك مطفأ", "Wait for a powered-off MediaTek phone"),
    "wait_hint": ("البرنامج ينتظر الهاتف (حتى ٣ دقائق)…\n"
                  "١. أطفئ الهاتف وافصل الكابل.\n"
                  "٢. اضغط مطولًا رفع الصوت + خفض الصوت.\n"
                  "٣. صِل الكابل، واترك الأزرار عند ظهور الجهاز.",
                  "Waiting for the phone (up to 3 minutes)…\n"
                  "1. Power the phone off and unplug the cable.\n"
                  "2. Hold volume up + volume down.\n"
                  "3. Plug the cable in; let go once the device shows up."),
    "cancel": ("إلغاء", "Cancel"),
    "reading": ("جارٍ القراءة…", "Reading…"),
    "detected_mode": ("الوضع", "Mode"),
    "brand": ("الشركة", "Brand"),
    "model": ("الطراز", "Model"),
    "android_version": ("إصدار أندرويد", "Android version"),
    "build": ("رقم البناء", "Build"),
    "security_patch": ("تحديث الأمان", "Security patch"),
    "battery": ("البطارية", "Battery"),
    "imei": ("IMEI", "IMEI"),
    "chipset": ("المعالج", "Chip"),
    "storage": ("التخزين", "Storage"),
    "status_unauthorized": ("وافق على تصحيح USB من شاشة الهاتف ثم أعد القراءة.",
                            "Authorize USB debugging on the phone, then read again."),
    "status_offline": ("الجهاز غير متصل (offline). أعد توصيل الكابل.",
                       "Device is offline. Reconnect the cable."),
    "status_none": ("لا يوجد جهاز ADB.", "No ADB device."),
    "status_error": ("تعذّرت قراءة معلومات الجهاز.", "Could not read the device."),
    "status_cancelled": ("أُلغي الانتظار.", "Waiting was cancelled."),
    "status_timeout": ("انتهت مهلة الاتصال بالجهاز.", "The device did not answer in time."),
    "no_engine": ("هذا الوضع غير مدعوم في هذه النسخة.",
                  "This mode is not supported in this build."),
    # Backup
    "backup_hint": ("يحفظ أقسام هاتف ميدياتك على الكمبيوتر، ولا يكتب شيئًا على الهاتف. "
                    "لا يشمل preloader.",
                    "Saves a MediaTek phone's partitions to this computer and writes "
                    "nothing to the phone. The preloader is not included."),
    "read_partitions": ("قراءة أقسام الهاتف", "Read the phone's partitions"),
    "list_failed": ("تعذّرت قراءة أقسام الهاتف", "Could not read the partitions"),
    "backup_choose": ("اختر الأقسام ثم ابدأ النسخ. بيانات المستخدم غير محددة لأنها كبيرة "
                      "وخاصة بالزبون. إن بدّلت الهاتف فاقرأ أقسامه من جديد.",
                      "Tick the partitions, then start. User data is not ticked: it is "
                      "large and private to the customer. For another phone, read its "
                      "partitions again."),
    "select_default": ("التحديد المقترح", "Suggested selection"),
    "total_size": ("الحجم", "Size"),
    "pick_folder": ("مجلد الحفظ…", "Save folder…"),
    "open_folder": ("فتح المجلد", "Open folder"),
    "backup_selected": ("نسخ المحدد احتياطيًا", "Back up selected"),
    "backup_ok": ("✔ اكتمل النسخ الاحتياطي", "✔ Backup complete"),
    "backup_error": ("✖ فشل النسخ الاحتياطي", "✖ Backup failed"),
    "backup_count": ("الأقسام المحفوظة", "Partitions saved"),
    "disk_full": ("المساحة الحرة لا تكفي (المطلوب / المتاح)",
                  "Not enough free space (needed / available)"),
    # Flashing
    "pick_scatter": ("اختيار ملف scatter…", "Pick scatter file…"),
    "scatter_error": ("تعذّرت قراءة ملف scatter", "Could not read the scatter file"),
    "select_all": ("تحديد الكل", "Select all"),
    "select_none": ("إلغاء التحديد", "Select none"),
    "dead_boot": ("إحياء ميت (السماح بالأقسام المحمية — خطر)",
                  "Dead-boot (allow protected partitions — dangerous)"),
    "protected_mark": ("⚠ محمي", "⚠ protected"),
    "not_download_mark": ("غير قابل للتفليش", "not downloadable"),
    "no_image_mark": ("لا توجد صورة", "no image"),
    "backup_first": ("نسخة احتياطية قبل التفليش", "Back up before flashing"),
    "flash_selected": ("تفليش المحدد", "Flash selected"),
    "flash_no_engine": ("محرك التفليش غير متوفر في هذه النسخة.",
                        "The flash engine is not available in this build."),
    "flash_skipped": ("أقسام محمية لن تُكتب", "Protected partitions not written"),
    "backup_started": ("جارٍ النسخ الاحتياطي", "Backing up"),
    "backup_saved": ("حُفظت النسخة", "Backup saved"),
    "backup_failed": ("فشل النسخ الاحتياطي ولم يُكتب أي شيء",
                      "Backup failed; nothing was flashed"),
    "flash_started": ("جارٍ التفليش", "Flashing"),
    "flash_written": ("الأقسام المكتوبة", "Written"),
    "flash_ok": ("✔ تم التفليش بنجاح", "✔ Flash succeeded"),
    "flash_failed": ("✖ فشلت العملية", "✖ Failed"),
    "flash_crashed": ("توقف التفليش بخطأ، وقد تكون أقسام كُتبت جزئيًا",
                      "Flashing stopped on an error; partitions may be partly written"),
    "flash_not_started": ("تعذّر بدء التفليش ولم يُكتب أي شيء",
                          "Flashing could not start; nothing was written"),
    "busy_close": ("انتظر حتى تنتهي العملية ولا تفصل الهاتف.",
                   "Wait for the operation to finish; keep the phone connected."),
}


_language = "ar"


def set_language(lang: str) -> None:
    """Call before building the window; texts already shown don't change."""
    global _language
    _language = lang


def is_rtl() -> bool:
    return _language == "ar"


def tr(key: str, lang: str | None = None) -> str:
    """The text for ``key``; English if the language is not Arabic or has none."""
    arabic, english = _STRINGS[key]
    lang = lang or _language
    return arabic if lang == "ar" and arabic else english
