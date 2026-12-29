"""UI strings: Arabic first, English as the fallback."""

_STRINGS: dict[str, tuple[str, str]] = {
    # key: (Arabic, English)
    "connect": ("الاتصال", "Connection"),
    "device_info": ("معلومات الجهاز", "Device info"),
    "backup": ("النسخ الاحتياطي", "Backup"),
    "mtk_flash": ("تفليش MTK", "MTK flash"),
    "logs": ("السجل", "Logs"),
    "connect_hint": ("وصّل الهاتف بكابل USB.", "Connect the phone with a USB cable."),
    "device_info_hint": ("لا توجد معلومات للجهاز بعد.", "No device information yet."),
    "mtk_flash_hint": ("اختر ملف scatter من مجلد الفيرموير.",
                       "Pick the scatter file in the firmware folder."),
    # Window
    "app_subtitle": ("أداة صيانة الهواتف الاحترافية", "Professional Mobile Service Tool"),
    "ready": ("جاهز للعمل", "Ready to Serve"),
    "working": ("عملية جارية…", "Working…"),
    "version": ("الإصدار", "Version"),
    "tools": ("الأدوات", "Tools"),
    "stop": ("إيقاف", "STOP"),
    "auto": ("تلقائي", "AUTO"),
    "scan_done": ("منفذ", "Port"),
    "scanning_adb": ("جارٍ فحص ADB… وافق على رسالة تصحيح USB على الهاتف إن ظهرت.",
                     "Scanning ADB… approve the USB debugging prompt on the phone if it shows."),
    "scanning_ports": ("جارٍ فحص منافذ COM…", "Scanning COM ports…"),
    "no_port": ("لا يوجد جهاز على منفذ COM. وصّل هاتف MediaTek مطفأ أو هاتف SPD، أو ثبّت التعريف.",
                "No device on a COM port. Connect a powered-off MediaTek or an SPD phone, or install the driver."),
    "cannot_stop": ("لا يمكن إيقاف هذه العملية الآن. انتظر انتهاءها ولا تفصل الهاتف.",
                    "This operation can't be stopped now. Let it finish and keep the phone "
                    "connected."),
    "connect_title": ("وصّل هاتفك", "Connect Your Device"),
    "connect_steps": ("بانتظار توصيل الهاتف…\nفعّل تصحيح USB من خيارات المطوّر\n"
                      "المدعوم: ADB / MTP / Fastboot / MediaTek",
                      "Waiting for device connection…\nPlease enable USB debugging mode\n"
                      "Supported: ADB / MTP / Fastboot / MediaTek"),
    "console": ("سجل العمليات", "Operation Console"),
    "clear_log": ("مسح السجل", "Clear Log"),
    "yes": ("نعم", "Yes"),
    "no": ("لا", "No"),
    "ask_reboot": ("سيُعاد تشغيل الهاتف. هل تتابع؟", "The phone will restart. Continue?"),
    "ask_recovery": ("سيُعاد تشغيل الهاتف إلى وضع Recovery. هل تتابع؟",
                     "The phone will restart to recovery mode. Continue?"),
    "ask_frp_adb": ("سيتم تنفيذ تخطي FRP وإكمال الإعداد عبر ADB. هل تتابع؟",
                    "Run ADB FRP reset and setup completion?"),
    "declined": ("أُلغيت", "Cancelled"),
    "driver": ("التعريف", "Driver"),
    "driver_missing": ("تعريف ناقص أو لا يعمل", "Driver missing or not working"),
    "driver_unknown": ("لم يتعرف ويندوز على تعريف هذا الجهاز",
                       "Windows reports no driver for this device"),
    "driver_error": ("تعذّر فحص التعريف", "Could not check the driver"),
    "spd_selected": ("SPD: تعمل أدوات ADB وMTP وFastboot. النسخ والتفليش بوضع التنزيل غير "
                     "متوفرين بعد.",
                     "SPD: the ADB, MTP and Fastboot tools work. Backup and flashing in "
                     "download mode are not available yet."),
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
    "mode_mtp": ("وضع MTP", "MTP mode"),
    "mode_samsung_download": ("وضع تنزيل سامسونج", "Samsung download mode"),
    "usb_error": ("تعذّر فحص منافذ USB", "Could not scan USB"),
    "auto_connect": ("اتصال تلقائي: اقرأ معلومات الهاتف فور توصيله",
                     "Auto-connect: read the phone as soon as it is plugged in"),
    "auto_hint": ("هاتف ميدياتك المطفأ يدخل وضع BROM أو Preloader، ويبقى فيه بعد القراءة. "
                  "لإعادته إلى أندرويد اضغط زر التشغيل مطولًا.",
                  "A powered-off MediaTek phone enters BROM or Preloader mode and stays "
                  "there after the read. Hold the power key to start Android again."),
    "waiting_device": ("بانتظار توصيل الهاتف…", "Waiting for device…"),
    "auto_mtk_reading": (
        "جارٍ قراءة المعالج… إن لم يستجب الهاتف فافصل الكابل وأعد توصيله، والبرنامج ينتظره.",
        "Reading the chip… If the phone does not answer, unplug it and plug it in again; "
        "the program is waiting for it."),
    "hwcode": ("رمز المعالج", "HW code"),
    "loader_files": ("ملفات التوافق المختارة", "Loader files chosen"),
    "loader_error": ("ملفات التوافق", "Loader files"),
    "loader_none": ("لا يوجد ملف DA لهذا المعالج. أضفه إلى مجلد loaders أو اختره يدويًا "
                    "من الإعدادات",
                    "No DA file for this chip. Add it to the loaders folder or pick it in "
                    "the settings"),
    "loader_index": ("ملف الفهرس compatibility.json فيه خطأ",
                     "compatibility.json is not valid"),
    "loader_ambiguous": ("لهذا المعالج ملفات لأكثر من موديل. اختر الملف يدويًا من الإعدادات",
                         "Files for several models fit this chip. Pick them in the settings"),
    "loader_damaged": ("ملفات التوافق ناقصة أو تالفة", "Loader files are missing or damaged"),
    "loader_unsupported": ("ملف DA لا يدعم هذا المعالج", "The DA does not support this chip"),
    # Settings
    "settings": ("الإعدادات", "Settings"),
    "mtk_files": ("ملفات ميدياتك", "MediaTek files"),
    "files_hint": ("اتركها على «تلقائي» ليختار البرنامج الملف حسب معالج الهاتف من مجلد "
                   "loaders. الاختيار اليدوي يتجاوز ذلك لكل هاتف حتى تزيله. جهّز الملفات "
                   "بنفسك، فالبرنامج لا يتضمنها.",
                   "Leave these on automatic to have the file chosen by the phone's chip "
                   "from the loaders folder. A manual choice overrides that for every phone "
                   "until you clear it. Supply the files yourself; none are included."),
    "open_loaders": ("فتح مجلد loaders", "Open the loaders folder"),
    "import_da": ("استيراد ملفات DA…", "Import DA files…"),
    "import_da_hint": ("اختر مجلد ملفات DA، فيُنسخ كل ملف إلى مجلد معالجه ويُسجَّل تلقائيًا. "
                       "يُعرف المعالج من اسم المجلد أو الملف.",
                       "Pick a folder of DA files; each is copied into its chip's folder and "
                       "registered. The chip is read from the folder or file name."),
    "import_none": ("لم يُعثر على ملفات DA في المجلد.", "No DA files were found in the folder."),
    "import_added": ("أُضيفت ملفات DA للمعالجات", "Added DA files for"),
    "import_skipped": ("معالجات لها ملف DA مسبقًا (تُركت)", "chips already had a DA (kept)"),
    "import_unmatched": ("ملفات تعذّر معرفة معالجها — ضع كل ملف في مجلد باسم معالجه مثل MT6765",
                         "files whose chip could not be read — put each in a folder named "
                         "after its chip, e.g. MT6765"),
    "import_failed": ("تعذّر الاستيراد", "Import failed"),
    "download_loaders": ("تنزيل ملفات DA و Preloader تلقائيًا (أونلاين)",
                         "Download DA & Preloader pack automatically (online)"),
    "downloading_loaders": ("جارٍ تنزيل وفحص ملفات DA و Preloader من GitHub…",
                            "Downloading and verifying DA & Preloader pack from GitHub…"),
    "download_loaders_failed": ("تعذّر تنزيل ملفات اللودر", "Loader download failed"),
    "preloaders_added": ("ملفات Preloader المضافة", "Preloaders added"),
    "mtk_transport": ("وضع اتصال ميدياتك (MTK)", "MediaTek connection mode"),
    "transport_auto": ("تلقائي (USB مباشر + بديل COM عند الخطأ)",
                       "Automatic (USB direct + COM VCOM fallback)"),
    "transport_serial": ("منفذ COM فقط (MediaTek VCOM — بدون UsbDk)",
                         "Serial COM only (MediaTek VCOM — no UsbDk)"),
    "transport_usb": ("USB مباشر فقط (UsbDk / libusb)",
                      "Direct USB only (UsbDk / libusb)"),
    "da_file": ("ملف DA", "DA file"),
    "preloader_file": ("ملف preloader", "Preloader file"),
    "pick_file": ("اختيار يدوي…", "Pick manually…"),
    "clear_file": ("إزالة", "Clear"),
    "file_not_set": ("تلقائي حسب معالج الهاتف", "Automatic, by the phone's chip"),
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
    "open_drivers": ("فتح مجلد التعريفات", "Open drivers folder"),
    "install_drivers": ("تثبيت التعريفات المحلية (.inf)", "Install local drivers (.inf)"),
    "drivers_installed": ("تم تثبيت التعريفات", "Drivers installed"),
    "drivers_failed": ("تعذّر تثبيت التعريفات", "Driver installation failed"),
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
    "read_info": ("قراءة المعلومات (ADB)", "Read Info (ADB)"),
    "read_mtp": ("قراءة المعلومات (MTP)", "Read Info (MTP)"),
    "wait_mtk": ("قراءة المعالج (هاتف مطفأ)", "Read Info (MTK, phone off)"),
    "wait_spd": ("قراءة المعالج (SPD مطفأ)", "Read Info (SPD, phone off)"),
    "wait_qcom": ("قراءة المعالج (EDL 9008)", "Read Info (Qualcomm EDL 9008)"),
    "battery_info": ("معلومات البطارية", "Battery Info"),
    "reboot_system": ("إعادة تشغيل النظام", "Reboot System"),
    "reboot_recovery": ("إعادة التشغيل إلى Recovery", "Reboot Recovery (ADB)"),
    "reboot_edl": ("إعادة التشغيل إلى EDL 9008", "Reboot EDL 9008 (ADB)"),
    "reboot_download": ("إعادة التشغيل إلى Download", "Reboot Download Mode (ADB)"),
    "reset_frp_adb": ("تخطي FRP Google (ADB)", "Reset FRP Google (ADB)"),
    "open_youtube": ("فتح YouTube (MTP/ADB)", "Open YouTube (MTP/ADB)"),
    "open_chrome": ("فتح Chrome (MTP/ADB)", "Open Chrome (MTP/ADB)"),
    "samsung_testmode_adb": ("تفعيل ADB سامسونج (*#0*#)", "Samsung Enable ADB (*#0*#)"),
    "mtk_meta_adb": ("تفعيل ADB وضع Meta (MTK/Infinix)", "MTK/Infinix Meta Mode Enable ADB"),
    "reset_frp_mtk": ("إزالة FRP (MTK مطفأ)", "Reset FRP (MTK)"),
    "format_data_mtk": ("فورمات / إصلاح الشعار (MTK)", "Format Data (MTK)"),
    "reset_frp_spd": ("إزالة FRP (SPD مطفأ)", "Reset FRP (SPD)"),
    "format_data_spd": ("فورمات / إعادة ضبط (SPD)", "Reset Data (SPD)"),
    "reset_frp_qcom": ("إزالة FRP (Qualcomm EDL)", "Reset FRP (Qualcomm EDL)"),
    "format_data_qcom": ("فورمات / إعادة ضبط (EDL 9008)", "Reset Data (Qualcomm EDL)"),
    "spd_files": ("ملفات SPD / Unisoc (FDL1 / FDL2)", "SPD / Unisoc files (FDL1 / FDL2)"),
    "spd_files_hint": ("اختر ملفَي FDL1 و FDL2 وعناوينهما لمعالجات Unisoc/SPD (مثل Itel A70 و Tecno و Infinix). تحتاج أيضًا spd_dump.exe في مجلد vendor/spd أو في PATH.",
                       "Pick FDL1 and FDL2 binaries and their load addresses for Unisoc/SPD devices. Also requires spd_dump.exe in vendor/spd or on PATH."),
    "fdl1_file": ("ملف FDL1", "FDL1 file"),
    "fdl2_file": ("ملف FDL2", "FDL2 file"),
    "fdl1_addr": ("عنوان FDL1 (Hex)", "FDL1 address (Hex)"),
    "fdl2_addr": ("عنوان FDL2 (Hex)", "FDL2 address (Hex)"),
    "spd_preset": ("ملف معالج SPD جاهز", "SPD chip preset"),
    "spd_preset_custom": ("يدوي / مخصص", "Custom / manual"),
    "extract_pac_fdl": ("استخراج FDL1/FDL2 من فلاشة .pac…", "Extract FDL1/FDL2 from .pac firmware…"),
    "extract_pac_ok": ("تم استخراج وتعيين ملفات FDL بنجاح", "Extracted and configured FDL files"),
    "extract_pac_failed": ("تعذّر استخراج FDL من ملف .pac", "Failed to extract FDL from .pac"),
    "extract_pac_missing": ("لم يُعثر على FDL1/FDL2 داخل ملف .pac", "No FDL1/FDL2 found inside the .pac file"),
    "write_mode": ("عمليات الكتابة والصيانة", "Write & Service Operations"),
    "enable_write": ("تفعيل التفليش وعمليات FRP والمسح (وضع القراءة فقط افتراضيًا)",
                     "Enable flashing, FRP reset and erase operations (read-only by default)"),
    "enable_write_confirm_title": ("تفعيل وضع الكتابة والتفليش", "Enable Write & Flash Mode"),
    "enable_write_confirm_text": (
        "تنبيه أمان: سيؤدي هذا إلى فتح عمليات التفليش ومسح الأقسام وFRP على الهاتف المتصل.\n"
        "تأكد من أخذ نسخة احتياطية كاملة للأقسام الحساسة قبل أي كتابة. الأقسام المحمية (preloader/nvram/fixnv) تبقى مقفلة دائمًا.\n\n"
        "هل تريد تفعيل وضع الكتابة الآن؟",
        "Security warning: this enables flashing, partition erase, and FRP operations on connected devices.\n"
        "Always back up critical partitions first. Identity/boot partitions (preloader/nvram/fixnv) remain strictly protected.\n\n"
        "Enable write mode now?",
    ),
    "enable_write_confirm_action": ("تفعيل الكتابة", "Enable Writing"),
    "write_mode_hint": ("الأقسام الحساسة (preloader و nvram و proinfo) تبقى محمية دائمًا ولا تُمسح أبدًا.",
                        "Identity and boot partitions (preloader, nvram, proinfo) always stay strictly protected."),
    "command_confirm_title": ("تأكيد تنفيذ العملية", "Confirm Operation"),
    "command_confirm": ("ستُنفَّذ هذه العملية مباشرة على الهاتف:",
                        "This operation will run directly on the connected phone:"),
    "run_now": ("تنفيذ الآن", "Run now"),
    "tools_hint": ("تظهر النتائج في مربع الاتصال. إعادة التشغيل تعمل في وضع ADB وFastboot.",
                   "Results appear in the Connection box. The reboots work in ADB and "
                   "Fastboot mode."),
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
    "usb": ("معرّف USB", "USB ID"),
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
    "status_several": ("أكثر من جهاز ADB متصل. اترك هاتفًا واحدًا فقط.",
                       "Several ADB devices are connected. Leave only one."),
    "status_mtp_none": (
        "لا يوجد هاتف بوضع MTP. افتح قفل الشاشة واختر «نقل الملفات» من إشعار USB.",
        "No phone in MTP mode. Unlock the screen and choose File transfer in the USB "
        "notification."),
    "status_mtp_several": ("أكثر من جهاز MTP متصل. اترك هاتفًا واحدًا فقط.",
                           "Several MTP devices are connected. Leave only one."),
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
    "col_name": ("القسم", "Partition"),
    "col_size": ("الحجم", "Size"),
    "col_start": ("العنوان", "Address"),
    # Tasks
    "task_started": ("جارٍ تنفيذ المهمة", "Running task"),
    "task_ok": ("✔ اكتملت المهمة", "✔ Task finished"),
    "task_failed": ("✖ فشلت المهمة", "✖ Task failed"),
    # Erasing
    "wipe_start": ("مسح…", "Erase…"),
    "wipe_confirm_title": ("تأكيد المسح", "Confirm erasing"),
    "wipe_confirm": ("ستُمسح هذه الأقسام من الهاتف نهائيًا ولا يمكن التراجع:",
                     "These partitions will be erased from the phone for good:"),
    "wipe_confirm_data": (
        "سيفقد الزبون كل صوره ورسائله وتطبيقاته. وبعد الإقلاع قد يطلب الهاتف حساب Google "
        "السابق، فتأكد أن الزبون يعرف حسابه وكلمة مروره.",
        "The customer loses all photos, messages and apps. Afterwards the phone may ask "
        "for its previous Google account, so check that the customer knows it."),
    "wipe_started": ("جارٍ المسح", "Erasing"),
    "wipe_ok": ("✔ اكتمل المسح. أول إقلاع قد يطول عدة دقائق.",
                "✔ Erased. The first start may take several minutes."),
    "wipe_failed": ("✖ فشل المسح", "✖ Erasing failed"),
    "wipe_erased": ("الأقسام الممسوحة", "Erased"),
    "wipe_skipped": ("غير موجودة في هذا الهاتف", "Not on this phone"),
    # System maintenance
    "system_maintenance": ("Fastboot والصيانة", "Fastboot & Service"),
    "system_maintenance_hint": (
        "اختر العملية ثم صِل الهاتف، والبرنامج ينتظره. يدعم إزالة FRP وفتح/إغلاق البوتلودر "
        "ومسح الكاش والبيانات، مع حماية صارمة لأقسام الهوية والإقلاع (nvram و preloader).",
        "Pick an operation, then connect the phone; the program waits for it. Supports FRP "
        "reset, bootloader unlock/lock, cache and data wipe while keeping identity and boot "
        "partitions strictly protected."),
    "filter_all": ("الكل", "All"),
    "platform_mtk": ("MTK", "MTK"),
    "platform_spd": ("SPD / Unisoc", "SPD / Unisoc"),
    "platform_adb": ("ADB", "ADB"),
    "platform_fastboot": ("Fastboot", "Fastboot"),
    "detected_now": ("الجهاز المكتشف", "Detected device"),
    "detected_none": ("لا يوجد", "none"),
    "profiles_error": ("تعذّرت قراءة ملف مهام الصيانة",
                       "Could not read the maintenance tasks file"),
    "spd_no_engine": ("محرك SPD غير متوفر في هذه النسخة.",
                      "The SPD engine is not available in this build."),
    "engine_missing": ("محرك هذا الوضع غير متوفر في هذه النسخة.",
                       "The engine for this mode is not available in this build."),
    "waiting_device": ("بانتظار الجهاز", "Waiting for device"),
    "status_no_spd": ("لا يوجد هاتف SPD بوضع التنزيل.", "No SPD phone in download mode."),
    "status_fastboot_none": ("لا يوجد جهاز Fastboot.", "No Fastboot device."),
    "status_fastboot_several": ("أكثر من جهاز Fastboot متصل. اترك هاتفًا واحدًا فقط.",
                                "Several Fastboot devices are connected. Leave only one."),
    "task_input": ("المفتاح أو الرمز (Token) المطلوب لهذا الأمر:",
                   "The key or token this command needs:"),
    # Flashing
    "pick_scatter": ("اختيار ملف scatter…", "Pick scatter file…"),
    "scatter_error": ("تعذّرت قراءة ملف scatter", "Could not read the scatter file"),
    "select_all": ("تحديد الكل", "Select all"),
    "select_none": ("إلغاء التحديد", "Select none"),
    "select_nv": ("أقسام الشبكة والهوية (NV/EFS)", "Network / Identity (NV/EFS)"),
    "protected_mark": ("⚠ محمي", "⚠ protected"),
    "not_download_mark": ("غير قابل للتفليش", "not downloadable"),
    "no_image_mark": ("لا توجد صورة", "no image"),
    "backup_first": ("نسخة احتياطية قبل التفليش", "Back up before flashing"),
    "flash_selected": ("تفليش المحدد", "Flash selected"),
    "writing_locked": (
        "الكتابة على الهاتف مقفلة في هذه النسخة حتى تنجح اختبارات العتاد. "
        "القراءة والنسخ الاحتياطي يعملان.",
        "Writing to the phone is locked in this build until the hardware tests pass. "
        "Reading and backup work."),
    "firmware_platform": ("معالج الفيرموير", "Firmware chip"),
    "platform_missing": (
        "ملف scatter لا يذكر المعالج، فلا يمكن التأكد أنه لهذا الهاتف. التفليش ممنوع.",
        "The scatter does not name its chip, so it can't be checked against the phone. "
        "Flashing is blocked."),
    "chip_unknown": ("تعذّر التعرف على معالج الهاتف. التفليش ممنوع",
                     "The phone's chip was not recognized. Flashing is blocked"),
    "chip_mismatch": (
        "⛔ الفيرموير ليس لهذا الهاتف! معالج الملف {firmware} ومعالج الهاتف {phone}. "
        "التفليش ممنوع لأنه قد يتلف الجهاز.",
        "⛔ Wrong firmware for this phone! It is for {firmware}, the phone has {phone}. "
        "Flashing is blocked because it could brick the phone."),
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
    "models": ("الموديلات والحمايات", "Models & Security"),
    "models_search_hint": ("ابحث باسم الموديل أو الكود أو المعالج (مثل A145، A70، T603، Redmi 12)…",
                           "Search by model, code or chipset (e.g. A145, A70, T603, Redmi 12)…"),
    "models_pick_hint": ("اختر موديلًا من القائمة لعرض الحماية وعملياته المخصصة",
                         "Select a model from the list to inspect security and tailored operations"),
    "models_no_match": ("لا توجد موديلات مطابقة للبحث", "No matching models found"),
    "security_box": ("كاشف الحماية ومستوى التوافق", "Security & Compatibility Inspector"),
    "connect_guide_box": ("طريقة إدخال الهاتف في وضع الصيانة", "Connection Instructions"),
    "loader_box": ("إعدادات اللودر / FDL الموصى بها", "Recommended Loader / FDL Config"),
    "model_ops_box": ("العمليات المخصصة لهذا الموديل", "Model-Specific Operations"),
    "apply_model_config": ("تطبيق إعدادات هذا الموديل تلقائيًا", "Apply Model Configuration"),
    "model_applied": ("تم ضبط الأداة للموديل", "Configured tool for model"),
    "op_read_info": ("قراءة معلومات الموديل (مطفأ)", "Read Model Info (Phone Off)"),
    "op_wipe_cache": ("مسح الكاش فقط", "Wipe Cache Only"),
    "op_unlock_bl": ("فتح البوتلودر", "Unlock Bootloader"),
    "op_lock_bl": ("إغلاق البوتلودر", "Relock Bootloader"),
    "op_fb_frp": ("مسح FRP (Fastboot)", "Erase FRP (Fastboot)"),
    "op_fb_config": ("مسح FRP Config (Fastboot)", "Erase FRP Config (Fastboot)"),
    "ota_box": ("التحديث السحابي OTA (قاعدة الموديلات واللودرات)", "Cloud OTA Updates (Models DB & Loaders)"),
    "ota_hint": ("يجلب أحدث قاعدة موديلات models_db.json وعناوين SPD واللودرات الموثّقة تلقائيًا مع تحقق صارم ببصمة SHA-256 دون الحاجة لإعادة تثبيت البرنامج.",
                 "Fetches the latest models_db.json, SPD profiles and verified loaders with strict SHA-256 verification without reinstalling."),
    "ota_url_label": ("رابط بيان التحديث (HTTPS)", "Manifest URL (HTTPS)"),
    "ota_update_now": ("التحقق وتحديث الموديلات واللودرات (OTA)", "Check & Update Models & Loaders (OTA)"),
    "ota_short": ("تحديث OTA", "OTA Update"),
    "ota_checking": ("جارٍ التحقق من التحديثات السحابية وفحص البصمة SHA-256…",
                     "Checking cloud OTA updates and verifying SHA-256…"),
    "platform_qcom": ("كوالكوم (Qualcomm EDL 9008)", "Qualcomm (EDL 9008)"),
    "qcom_selected": ("وضع Qualcomm EDL 9008 يحتاج أداة edl (في vendor/qcom أو PATH) وملف Firehose المطابق.",
                      "Qualcomm EDL 9008 requires the edl tool (in vendor/qcom or PATH) and a matching Firehose loader."),
    "qcom_no_engine": ("محرك Qualcomm EDL (edl) غير متوفر. ضع edl.exe في vendor/qcom أو ثبّت edlclient.",
                       "Qualcomm EDL engine (edl) is not available. Place edl.exe in vendor/qcom or install edlclient."),
    "status_no_qcom": ("لا يوجد هاتف في وضع Qualcomm EDL 9008 (VID 05C6:9008). أدخل الجهاز عبر Test Point أو كابل EDL.",
                       "No phone in Qualcomm EDL 9008 mode (05C6:9008). Enter EDL via Test Point or EDL cable."),
    "hwid": ("معرّف المعالج (HWID)", "Qualcomm HWID"),
    "pk_hash": ("بصمة المفتاح (PK_HASH)", "OEM PK_HASH"),
    "qcom_files": ("ملفات Qualcomm EDL 9008 (Firehose)", "Qualcomm EDL 9008 (Firehose)"),
    "qcom_files_hint": ("اختر ملف Firehose (.elf/.mbn) يدويًا أو استورد مجلدًا لفهرسة ملفات Firehose تلقائيًا حسب HWID وPK_HASH دون تخمين.",
                        "Pick a Firehose programmer (.elf/.mbn) manually or import a folder to auto-index by HWID & PK_HASH without guessing."),
    "qcom_firehose_file": ("ملف Firehose (يدوي)", "Firehose file (manual)"),
    "qcom_memory": ("نوع الذاكرة (EDL)", "Storage memory (EDL)"),
    "qcom_mem_auto": ("تلقائي (Auto)", "Auto"),
    "import_firehose": ("استيراد مجلد Firehose…", "Import Firehose folder…"),
    "import_firehose_ok": ("تمت فهرسة ملفات Firehose", "Indexed Firehose loaders"),
    "import_firehose_none": ("لم يُعثر على ملفات Firehose صالحة (.elf/.mbn)", "No valid Firehose (.elf/.mbn) files found"),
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
