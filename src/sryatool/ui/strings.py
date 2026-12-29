"""UI strings: Arabic first, English as the fallback."""

_STRINGS: dict[str, tuple[str, str]] = {
    # key: (Arabic, English)
    "connect": ("الاتصال", "Connection"),
    "device_info": ("معلومات الجهاز", "Device info"),
    "backup": ("النسخ الاحتياطي", "Backup"),
    "mtk_flash": ("تفليش", "Flash"),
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
    "stop": ("إيقاف", "STOP"),
    "auto": ("تلقائي", "AUTO"),
    "scan_done": ("منفذ", "Port"),
    "port_detected": ("تم كشف منفذ", "Port detected"),
    "scanning_adb": ("جارٍ البحث عن هواتف ADB… وافق على رسالة تصحيح USB على الهاتف إن ظهرت.",
                     "Scanning ADB… approve the USB debugging prompt on the phone if it shows."),
    "scanning_ports": ("جارٍ فحص منافذ COM…", "Scanning COM ports…"),
    "no_port": ('لا يوجد هاتف على منفذ COM [E109]\nالحل: صِل هاتف MediaTek أو SPD وهو مطفأ. إن لم يظهر فثبّت تعريفه.',
        '[E109] No phone on a COM port\nFix: connect a MediaTek or SPD phone while it is powered off. If it still does not show, install its driver.'),
    "cannot_stop": ("لا يمكن إيقاف هذه العملية الآن. انتظر انتهاءها ولا تفصل الهاتف.",
                    "This operation can't be stopped now. Let it finish and keep the phone "
                    "connected."),
    "connect_title": ("وصّل هاتفك", "Connect Your Device"),
    "connect_steps": ("بانتظار توصيل الهاتف…\nفعّل تصحيح USB من خيارات المطوّر\n"
                      "المدعوم: ADB / MTP / Fastboot / MediaTek / SPD",
                      "Waiting for device connection…\nPlease enable USB debugging mode\n"
                      "Supported: ADB / MTP / Fastboot / MediaTek / SPD"),
    "console": ("سجل العمليات", "Operation Console"),
    "clear_log": ("مسح السجل", "Clear Log"),
    "yes": ("نعم", "Yes"),
    "no": ("لا", "No"),
    "ask_reboot": ("سيُعاد تشغيل الهاتف. هل تتابع؟", "The phone will restart. Continue?"),
    "ask_recovery": ("سيُعاد تشغيل الهاتف إلى وضع Recovery. هل تتابع؟",
                     "The phone will restart to recovery mode. Continue?"),
    "driver": ("التعريف", "Driver"),
    "driver_missing": ('تعريف ويندوز ناقص أو لا يعمل [E108]',
        '[E108] Windows driver missing or not working'),
    "driver_unknown": ('ويندوز لا يعرض تعريفًا لهذا الجهاز [E112]\nالحل: افصل الكابل وأعد توصيله، ثم ثبّت تعريف الهاتف إن تكرر ذلك.',
        "[E112] Windows shows no driver for this device\nFix: reconnect the cable, and install the phone's driver if this repeats."),
    "driver_error": ('تعذّر فحص تعريفات ويندوز [E111]\nالحل: يمكنك المتابعة. إن لم يتصل الهاتف فافتح «إدارة الأجهزة» وتأكد من تعريفه.',
        '[E111] Could not check the Windows drivers\nFix: you can go on. If the phone does not connect, check its driver in Device Manager.'),
    # Connection
    "device_connected": ("تم توصيل جهاز", "Device connected"),
    "device_disconnected": ("تم فصل جهاز", "Device disconnected"),
    "unrecognized_mode": ('جهاز USB موصول دون وضع معروف',
        'USB device with no known mode'),
    "mode_adb": ("وضع ADB", "ADB mode"),
    "mode_fastboot": ("وضع Fastboot", "Fastboot mode"),
    "mode_mtk_brom": ("ميدياتك BROM", "MediaTek BROM"),
    "mode_mtk_preloader": ("ميدياتك Preloader", "MediaTek Preloader"),
    "mode_spd_download": ("وضع تنزيل SPD", "SPD download mode"),
    "mode_qualcomm_edl": ("وضع Qualcomm EDL", "Qualcomm EDL"),
    "mode_mtp": ('الهاتف يعمل (نقل الملفات، تصحيح USB مغلق)',
        'Phone on (file transfer, USB debugging off)'),
    "mode_samsung_download": ("وضع تنزيل سامسونج", "Samsung download mode"),
    "usb_error": ('تعذّر فحص منافذ USB [E110]\nالحل: أعد تشغيل البرنامج. إن تكرر الخطأ فأرسل تقرير الدعم.',
        '[E110] Could not scan the USB ports\nFix: restart the program. If it happens again, send the support report.'),
    "auto_connect": ("اتصال تلقائي: اقرأ معلومات الهاتف فور توصيله",
                     "Auto-connect: read the phone as soon as it is plugged in"),
    "auto_hint": ("هاتف ميدياتك المطفأ يدخل وضع BROM أو Preloader، ويبقى فيه بعد القراءة. "
                  "لإعادته إلى أندرويد اضغط زر التشغيل مطولًا.",
                  "A powered-off MediaTek phone enters BROM or Preloader mode and stays "
                  "there after the read. Hold the power key to start Android again."),
    "waiting_phone": ("بانتظار توصيل الهاتف…", "Waiting for device…"),
    "auto_mtk_reading": (
        "جارٍ قراءة المعالج… إن لم يستجب الهاتف فافصل الكابل وأعد توصيله، والبرنامج ينتظره.",
        "Reading the chip… If the phone does not answer, unplug it and plug it in again; "
        "the program is waiting for it."),
    "hwcode": ("رمز المعالج", "HW code"),
    "loader_files": ("ملفات التوافق المختارة", "Loader files chosen"),
    "loader_error": ("ملفات التوافق", "Loader files"),
    "loader_none": ('لا يوجد ملف DA لمعالج هذا الهاتف [E401]\nالحل: استورد ملف DA المناسب من الإعدادات.',
        "[E401] No DA file for this phone's chip\nFix: import a matching DA file in the settings."),
    "loader_index": ('ملف الفهرس compatibility.json فيه خطأ [E402]\nالحل: صحّح الملف في مجلد loaders، أو احذفه واستورد ملفات DA من جديد.',
        '[E402] compatibility.json is not valid\nFix: correct it in the loaders folder, or delete it and import the DA files again.'),
    "loader_ambiguous": ('لهذا المعالج ملفات لأكثر من موديل [E403]\nالحل: اختر الملف المناسب يدويًا من الإعدادات.',
        '[E403] Files for several models fit this chip\nFix: pick the right file in the settings.'),
    "loader_damaged": ('ملفات DA ناقصة أو تالفة [E404]\nالحل: استورد الملفات من جديد من الإعدادات.',
        '[E404] The DA files are missing or damaged\nFix: import them again in the settings.'),
    "loader_unsupported": ('ملف DA المختار لا يدعم هذا المعالج [E405]\nالحل: اختر ملف DA آخر من الإعدادات.',
        '[E405] The chosen DA does not support this chip\nFix: choose another DA file in the settings.'),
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
    "importing": ("جارٍ الاستيراد…", "Importing…"),
    "already_running": ("البرنامج مفتوح بالفعل. أغلق النافذة الأخرى أولًا، فلا يمكن لنسختين "
                        "استخدام الهاتف معًا.",
                        "Syriatool is already open. Close the other window first: two copies "
                        "can't share the phone."),
    "import_failed": ("تعذّر الاستيراد", "Import failed"),
    "da_file": ("ملف DA", "DA file"),
    "preloader_file": ("ملف preloader", "Preloader file"),
    "pick_file": ("اختيار يدوي…", "Pick manually…"),
    "clear_file": ("إزالة", "Clear"),
    "file_not_set": ("تلقائي حسب معالج الهاتف", "Automatic, by the phone's chip"),
    "clear_unset": ("لم يُختر بعد", "Not chosen yet"),
    "file_missing": ("الملف غير موجود", "file not found"),
    "language": ("اللغة", "Language"),
    "language_hint": ("تتغير اللغة عند تشغيل البرنامج من جديد.",
                      "The language changes the next time the program starts."),
    "drivers": ("التعريفات", "Drivers"),
    "drivers_hint": ("نزّل التعريفات من مواقعها الرسمية. تحتاج أيضًا تعريف MediaTek VCOM "
                     "إن ظهرت علامة تعجب في إدارة الأجهزة.",
                     "Get the drivers from their official sites. You also need the MediaTek "
                     "VCOM driver if Device Manager shows a warning sign."),
    "driver_usbdk": ("تعريف UsbDk لهواتف ميدياتك المطفأة (BROM)",
                     "UsbDk — for powered-off MediaTek phones (BROM)"),
    "driver_google": ("تعريف Google USB لوضع ADB", "Google USB — for ADB mode"),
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
    "unexpected_error": ('خطأ داخلي في البرنامج [E900]\nالحل: احفظ تقرير الدعم من السجل وأرسله، ثم أعد تشغيل البرنامج.',
        '[E900] Internal program error\nFix: save the support report from Logs and send it, then restart the program.'),
    # Device information
    "read_info": ("قراءة المعلومات (ADB)", "Read Info (ADB)"),
    "read_mtp": ("قراءة المعلومات (MTP)", "Read Info (MTP)"),
    "wait_mtk": ("قراءة المعالج (هاتف مطفأ)", "Read Info (MTK, phone off)"),
    "battery_info": ("معلومات البطارية", "Battery Info"),
    "reboot_system": ("إعادة تشغيل النظام", "Reboot System"),
    "reboot_recovery": ("إعادة التشغيل إلى Recovery", "Reboot Recovery"),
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
    "read_title": ("قراءة المعلومات", "Read Information"),
    "read_done": ("✔ تمت القراءة", "✔ Read"),
    "read_time": ("مدة العملية", "Operation time"),
    "product": ("المنتج", "Product"),
    "board": ("اللوحة", "Board"),
    "hardware": ("العتاد", "Hardware"),
    "platform": ("المنصة", "Platform"),
    "soc_maker": ("صانع المعالج", "SoC manufacturer"),
    "soc_model": ("طراز المعالج", "SoC model"),
    "cpu": ("المعمارية", "CPU"),
    "serial": ("الرقم التسلسلي", "Serial number"),
    "sdk": ("SDK", "SDK version"),
    "firmware": ("إصدار السوفتوير", "Software version"),
    "csc": ("CSC", "CSC"),
    "timezone": ("المنطقة الزمنية", "Time zone"),
    "crypto": ("تشفير البيانات", "Encryption"),
    "frp": ("FRP", "FRP partition"),
    "bootloader": ("البوتلودر", "Bootloader"),
    "selinux": ("SELinux", "SELinux"),
    "kernel": ("إصدار النواة", "Kernel"),
    "uptime": ("مدة التشغيل", "Time since boot"),
    "root": ("الروت", "Root"),
    "root_none": ("لم يظهر ملف su", "no su file seen"),
    "wifi_mac": ("WiFi MAC", "WiFi MAC"),
    "bt_mac": ("Bluetooth MAC", "Bluetooth MAC"),
    "imei2": ("IMEI 2", "IMEI 2"),
    "pick_phone": ("اختر الهاتف", "Choose the phone"),
    "no_adb_phone": ("لا يوجد هاتف ADB", "No ADB phone"),
    "no_com_port": ("لا يوجد منفذ COM", "No COM port"),
    "phones_found": ("هواتف ADB", "ADB phones"),
    "state_unauthorized": ("بانتظار السماح", "waiting for Allow"),
    "state_offline": ("لا يستجيب", "not responding"),
    "no_driver": ("بلا تعريف", "no driver"),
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
    "status_unauthorized": ('الهاتف لم يسمح لهذا الكمبيوتر بعد [E103]\nالحل: افتح شاشة الهاتف واضغط «السماح» على رسالة تصحيح USB، ثم أعد العملية.',
        '[E103] The phone has not allowed this computer yet\nFix: unlock the phone, tap Allow on the USB debugging prompt, then try again.'),
    "status_offline": ('الهاتف متصل لكنه لا يستجيب [E104]\nالحل: افصل الكابل وأعد توصيله، وجرّب منفذ USB آخر.',
        '[E104] The phone is connected but not responding\nFix: unplug the cable and plug it in again, or use another USB port.'),
    "status_none": ('لا يوجد هاتف متصل عبر ADB [E101]\nالحل: شغّل الهاتف وصِله بكابل ينقل البيانات، وفعّل «تصحيح USB» من خيارات المطوّر.',
        '[E101] No phone found over ADB\nFix: connect a running phone with a data cable and turn on USB debugging in Developer options.'),
    "status_several": ('أكثر من هاتف متصل عبر ADB [E105]\nالحل: اختر الهاتف من المربع بجانب Scan ADB.',
        '[E105] Several phones are connected over ADB\nFix: choose one in the box next to Scan ADB.'),
    "status_mtp_none": ('لا يوجد هاتف بوضع نقل الملفات (MTP) [E113]\nالحل: افتح قفل الشاشة واختر «نقل الملفات» من إشعار USB.',
        '[E113] No phone in file transfer (MTP) mode\nFix: unlock the screen and choose File transfer in the USB notification.'),
    "status_mtp_several": ('أكثر من جهاز بوضع MTP [E114]\nالحل: اترك هاتفًا واحدًا فقط.',
        '[E114] Several devices are in MTP mode\nFix: leave only one connected.'),
    "status_cancelled": ("أُلغي الانتظار.", "Waiting was cancelled."),
    "status_stopped": ("أوقفها الفني. ما اكتمل قبلها محفوظ.",
                       "Stopped by the technician. What had finished is kept."),
    "status_timeout": ('الهاتف لم يستجب في الوقت المحدد [E106]\nالحل: افصل الكابل وأعد توصيله، ثم أعد العملية.',
        '[E106] The phone did not answer in time\nFix: reconnect the cable, then try again.'),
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
    # Quick Service
    "quick_empty": ('لا توجد أزرار إضافية لهذا القسم في quick_tools.json.',
        'quick_tools.json adds no buttons here.'),
    "quick_error": ("تعذّرت قراءة quick_tools.json", "Could not read quick_tools.json"),
    "quick_left_out": ("زر مرفوض في quick_tools.json", "Button left out of quick_tools.json"),
    "quick_reload": ("تحديث الأزرار", "Reload buttons"),
    "quick_files": ("اختيار الملفات…", "Choose files…"),
    "stop_task": ("إيقاف العملية", "Stop"),
    "running_can_stop": ("العملية جارية، ويمكنك إيقافها.", "Working; you can stop it."),
    "task_text": ("أدخل القيمة:", "Enter the value:"),
    # SPD files
    "spd_files": ("ملفات SPD / Unisoc", "SPD / Unisoc files"),
    "spd_files_hint": (
        "للنسخ الاحتياطي من هواتف SPD بوضع التنزيل. جهّز spd_dump (إصدار TomKing062) وملفي "
        "FDL لمعالج الهاتف مع عنوان كل ملف. البرنامج لا يتضمنها.",
        "For backing up SPD phones in download mode. Supply spd_dump (the TomKing062 "
        "version) and the FDL files of the phone's chip with their addresses. None are "
        "included."),
    "spd_dump_file": ("أداة spd_dump", "spd_dump tool"),
    "fdl1_file": ("ملف FDL1", "FDL1 file"),
    "fdl2_file": ("ملف FDL2", "FDL2 file"),
    "fdl1_addr": ("عنوان FDL1", "FDL1 address"),
    "fdl2_addr": ("عنوان FDL2", "FDL2 address"),
    "spd_pick_first": ("اختر أولًا من الإعدادات", "Set this in the settings first"),
    "spd_wait": ("أطفئ الهاتف ثم صِله مع الضغط على زر خفض الصوت.",
                 "Power the phone off, then connect it while holding volume down."),
    "spd_incomplete": ("لم تكتمل قراءة", "Not read completely"),
    "google_files": ("أدوات ADB و Fastboot", "ADB and Fastboot tools"),
    "adb_file": ("برنامج adb", "adb program"),
    "fastboot_file": ("برنامج fastboot", "fastboot program"),
    "tool_default": ("المرفق مع البرنامج", "The bundled one"),
    # System maintenance
    "platform_mtk": ("MTK", "MTK"),
    "platform_spd": ("SPD / Unisoc", "SPD / Unisoc"),
    "platform_adb": ("ADB", "ADB"),
    "platform_fastboot": ("Fastboot", "Fastboot"),
    "spd_no_engine": ("محرك SPD غير متوفر في هذه النسخة.",
                      "The SPD engine is not available in this build."),
    "engine_missing": ("محرك هذا الوضع غير متوفر في هذه النسخة.",
                       "The engine for this mode is not available in this build."),
    "waiting_device": ("بانتظار الجهاز", "Waiting for device"),
    "status_no_spd": ('لم يظهر هاتف SPD بوضع التنزيل [E301]\nالحل: أطفئ الهاتف، واضغط خفض الصوت مطولًا ثم صِل الكابل. إن تكرر فثبّت تعريف SPD.',
        '[E301] No SPD phone appeared in download mode\nFix: power the phone off, hold volume down and plug the cable in. If this repeats, install the SPD driver.'),
    "status_fastboot_none": ('لا يوجد هاتف بوضع Fastboot [E201]\nالحل: أدخل الهاتف في وضع Fastboot ثم صِله. إن لم يظهر فثبّت تعريفه.',
        '[E201] No phone in Fastboot mode\nFix: start the phone in Fastboot mode, then connect it. If it does not show, install its driver.'),
    "status_fastboot_several": ('أكثر من هاتف بوضع Fastboot [E202]\nالحل: اترك هاتفًا واحدًا فقط.',
        '[E202] Several phones are in Fastboot mode\nFix: leave only one connected.'),
    "task_input": ("المفتاح أو الرمز (Token) المطلوب لهذا الأمر:",
                   "The key or token this command needs:"),
    # Problems: a code and a title, then what to do
    "status_adb_off": ('الهاتف موصول، لكن تصحيح USB غير مفعّل [E102]\nالحل: فعّل «تصحيح USB» من خيارات المطوّر، ثم وافق على الرسالة التي تظهر على الهاتف.',
        '[E102] The phone is connected, but USB debugging is off\nFix: turn on USB debugging in Developer options, then accept the prompt on the phone.'),
    "status_adb_driver": ('الهاتف بوضع ADB، لكن ويندوز لا يستطيع فتحه [E107]\nالحل: ثبّت تعريف USB الخاص بشركة الهاتف، ثم أعد توصيل الكابل.',
        "[E107] The phone is in ADB mode, but Windows can't open it\nFix: install the phone maker's USB driver, then reconnect the cable."),
    "fix_driver_samsung": ('الحل: ثبّت تعريف Samsung USB ثم أعد توصيل الكابل.',
        'Fix: install the Samsung USB driver, then reconnect the cable.'),
    "fix_driver_mtk": ('الحل: ثبّت تعريف MediaTek VCOM و UsbDk ثم أعد توصيل الكابل.',
        'Fix: install the MediaTek VCOM driver and UsbDk, then reconnect the cable.'),
    "fix_driver_spd": ('الحل: ثبّت تعريف SPD / Unisoc ثم أعد توصيل الكابل.',
        'Fix: install the SPD / Unisoc driver, then reconnect the cable.'),
    "fix_driver_other": ('الحل: ثبّت تعريف USB الخاص بشركة الهاتف ثم أعد توصيل الكابل.',
        "Fix: install the phone maker's USB driver, then reconnect the cable."),
    "err_spd_lost": ('توقّف الاتصال بهاتف SPD [E302]\nالحل: تأكد أن ملفي FDL وعنوانيهما لمعالج هذا الهاتف، ثم أعد المحاولة.',
        "[E302] The connection to the SPD phone stopped\nFix: check that both FDL files and their addresses are for this phone's chip, then try again."),
    "err_mtk_wait": ('لم يظهر هاتف MediaTek بوضع BROM أو Preloader [E410]\nالحل: أطفئ الهاتف وافصل الكابل، ثم اضغط الزر من جديد وصِل الهاتف مع رفع الصوت + خفض الصوت.',
        '[E410] No MediaTek phone appeared in BROM or Preloader mode\nFix: power the phone off and unplug it, press the button again, then plug it in while holding volume up + down.'),
    "err_mtk_lost": ('انقطع الاتصال بهاتف MediaTek قبل اكتمال العملية [E411]\nالحل: افصل الهاتف وأعد تشغيله مطفأً في الوضع نفسه. إن تكرر فجرّب ملف DA أو كابلًا آخر.',
        '[E411] The connection to the MediaTek phone ended early\nFix: unplug the phone and enter the same mode again. If this repeats, try another DA file or cable.'),
    "err_da_mismatch": ('ملف DA لا يطابق معالج هذا الهاتف (فشلت تهيئة الذاكرة) [E415]\nالحل: استورد ملف DA الصحيح لهذا الموديل من الإعدادات، ثم أعد المحاولة.',
        '[E415] The DA file does not match this phone\'s chip (memory init failed)\nFix: import the correct DA file for this model in the settings, then try again.'),
    "err_mtk_table": ('تعذّرت قراءة جدول أقسام الهاتف [E412]\nالحل: أعد المحاولة. إن تكرر فجرّب ملف DA آخر.',
        "[E412] Could not read the phone's partition table\nFix: try again. If this repeats, use another DA file."),
    "err_mtk_protected": ('حماية الهاتف رفضت الاتصال [E413]\nالحل: استخدم ملف DA الرسمي الموقّع لهذا الموديل.',
        "[E413] The phone's protection refused the connection\nFix: use the official signed DA for this model."),
    "err_mtk_usb": ('ويندوز لا يسمح بالوصول إلى الهاتف عبر USB [E414]\nالحل: ثبّت UsbDk ثم أعد تشغيل الكمبيوتر.',
        '[E414] Windows gives no USB access to the phone\nFix: install UsbDk, then restart the computer.'),
    "err_read_short": ('لم تكتمل قراءة القسم [E420]\nالحل: لا تعتمد على هذه النسخة. أعد القراءة بكابل أو منفذ USB آخر.',
        '[E420] A partition was not read completely\nFix: do not rely on this backup. Read again with another cable or USB port.'),
    "err_no_partition": ('القسم غير موجود في هذا الهاتف [E421]\nالحل: لا يلزم شيء. هذا الموديل لا يحتوي القسم.',
        '[E421] This phone does not have the partition\nFix: nothing to do; this model has no such partition.'),
    "err_verify": ('التحقق بعد الكتابة أو المسح لم ينجح [E422]\nالحل: لا تسلّم الهاتف. أعد العملية وتأكد من ملف الفيرموير.',
        '[E422] The check after writing or erasing failed\nFix: do not hand the phone over. Repeat the operation and check the firmware file.'),
    "err_firmware": ('ملف الفيرموير لا يطابق أقسام هذا الهاتف [E423]\nالحل: استخدم الفيرموير الرسمي لهذا الموديل نفسه.',
        "[E423] The firmware does not match this phone's partitions\nFix: use the official firmware for this exact model."),
    "err_disk": ('المساحة الحرة على الكمبيوتر لا تكفي [E501]\nالحل: أفرغ مساحة أو اختر قرصًا آخر.',
        '[E501] Not enough free space on the computer\nFix: free some space or choose another drive.'),
    "err_file_gone": ('ملف محدد في الإعدادات لم يعد موجودًا [E502]\nالحل: اختره من جديد من الإعدادات.',
        '[E502] A file chosen in the settings is gone\nFix: pick it again in the settings.'),
    "err_access": ('ويندوز منع الوصول إلى ملف أو جهاز [E503]\nالحل: أغلق برامج الصيانة الأخرى، ثم أعد المحاولة.',
        '[E503] Windows denied access to a file or device\nFix: close other servicing programs, then try again.'),
    "err_json": ('خطأ كتابة في ملف JSON [E504]\nالحل: صحّح السطر المذكور، ثم اضغط «تحديث الأزرار».',
        '[E504] The JSON file has a typing mistake\nFix: correct the line named above, then press Reload buttons.'),
    "err_tool_missing": ('أداة مطلوبة غير موجودة [E601]\nالحل: أعد تثبيت البرنامج، أو اختر الأداة من الإعدادات.',
        '[E601] A required tool is missing\nFix: reinstall the program, or choose the tool in the settings.'),
    "err_command": ('أمر غير مسموح [E602]\nالحل: استخدم أحد الأوامر المذكورة في دليل الفني.',
        '[E602] This command is not allowed\nFix: use one of the commands listed in the guide.'),
    "err_input": ('القيمة المدخلة غير صالحة [E603]\nالحل: استخدم حروفًا إنجليزية وأرقامًا فقط، دون مسافات.',
        '[E603] The value entered is not valid\nFix: use English letters and digits only, without spaces.'),
    "err_refused": ('الهاتف رفض الأمر [E604]\nالحل: قد لا يدعمه هذا الموديل أو إصدار أندرويد.',
        '[E604] The phone refused the command\nFix: this model or Android version may not support it.'),
    "err_unknown": ('لم تكتمل العملية بسبب خطأ غير معروف [E999]\nالحل: احفظ تقرير الدعم من السجل وأرسله.',
        '[E999] The operation failed for an unknown reason\nFix: save the support report from Logs and send it.'),
    "step_backup": ('لم يُنسخ القسم {name}',
        'Partition {name} was not backed up'),
    "step_write": ('لم تكتمل كتابة القسم {name}، وقد يكون مكتوبًا جزئيًا',
        'Writing {name} did not finish; it may be partly written'),
    "step_erase": ('لم يكتمل مسح القسم {name}، وقد يكون ممسوحًا جزئيًا',
        'Erasing {name} did not finish; it may be partly erased'),
    "section_adb_hint": ('صِل الهاتف وهو يعمل. عمليات ADB تحتاج تفعيل «تصحيح USB»، أما MTP فلا يحتاجه.',
        'Connect the phone while it is on. ADB needs USB debugging; MTP does not.'),
    "section_fastboot_hint": ('أدخل الهاتف في وضع Fastboot ثم صِله.',
        'Start the phone in Fastboot mode, then connect it.'),
    "section_mtk_hint": ('اضغط الزر أولًا، ثم صِل الهاتف وهو مطفأ مع الضغط على رفع الصوت + خفض الصوت.',
        'Press the button first, then plug the powered-off phone in while holding volume up + down.'),
    "section_spd_hint": ('اضغط الزر أولًا، ثم صِل الهاتف وهو مطفأ مع الضغط على خفض الصوت. «وضع Diag» لا يحتاج أي زر على الهاتف ولا ملفات FDL.',
        'Press the button first, then plug the powered-off phone in while holding volume down. Diag Mode needs no key on the phone and no FDL files.'),
    # Program updates
    "updates": ("تحديثات البرنامج", "Program updates"),
    "current_version": ("الإصدار الحالي", "Current version"),
    "check_update": ("التحقق من وجود تحديث", "Check for updates"),
    "checking_update": ("جارٍ التحقق…", "Checking…"),
    "update_available": ("يتوفّر إصدار أحدث: {version}", "A newer version is available: {version}"),
    "download_update": ("تنزيل التحديث", "Download the update"),
    "update_current": ("لديك أحدث إصدار من البرنامج.", "You have the latest version."),
    "update_none": ("لا توجد إصدارات منشورة بعد.", "No releases have been published yet."),
    "update_offline": ("تعذّر الاتصال بالإنترنت للتحقق من التحديثات.",
                       "Could not reach the internet to check for updates."),
    "update_error": ("تعذّر التحقق من التحديثات. حاول لاحقًا.",
                     "Could not check for updates. Try again later."),
    # Branches, the SPD section and the chips reference
    "sections_mediatek_tip": ("هواتف Infinix و Itel و Tecno", "Infinix, Itel and Tecno phones"),
    "spd_diag": ("وضع Diag", "Diag Mode"),
    "spd_read": ("قراءة المعلومات (SPD)", "Read Info (SPD)"),
    "spd_diag_wait": (
        "البرنامج ينتظر الهاتف (حتى ٣ دقائق)… أطفئ الهاتف ثم صِل الكابل دون ضغط أي زر.",
        "Waiting for the phone (up to 3 minutes)… Power it off, then plug the cable in "
        "without pressing any key."),
    "spd_diag_done": (
        "الهاتف الآن بوضع التنزيل. للخروج منه اضغط زر التشغيل مع رفع الصوت 10 ثوانٍ.",
        "The phone is in download mode now. To leave it, hold power + volume up for 10 "
        "seconds."),
    "spd_boot_rom": ("إصدار Boot ROM", "Boot ROM"),
    "spd_slot": ("الفتحة النشطة", "Active slot"),
    "spd_part_count": ("عدد الأقسام", "Partitions"),
    "spd_part_names": ("أسماء الأقسام", "Partition names"),
    "mtk_restarted": (
        "افصل الكابل. إن لم يُقلع الهاتف وحده فاضغط زر التشغيل مطولًا.",
        "Unplug the cable. If the phone does not start by itself, hold the power key."),
    "print_report": ("طباعة…", "Print…"),
    "fastboot_flash": ("تفليش", "Flash"),
    "fastboot_flash_title": ("تفليش Fastboot", "Fastboot flash"),
    "fastboot_flash_hint": (
        "اختر القسم وصورته من الفيرموير الرسمي لهذا الموديل نفسه. Fastboot لا يتحقق أن الصورة "
        "لهذا الهاتف، ويرفض الكتابة إن كان البوتلودر مقفلًا.",
        "Pick a partition and its image from the official firmware of this very model. "
        "Fastboot does not check that the image is for this phone, and it refuses to write "
        "while the bootloader is locked."),
    "fastboot_partition": ("القسم", "Partition"),
    "pick_image": ("اختيار الصورة…", "Pick image…"),
    "image_filter": ("صورة قسم (*.img *.bin)", "Partition image (*.img *.bin)"),
    "no_image_picked": ("لم تُختر صورة بعد", "No image chosen yet"),
    "fastboot_flash_go": ("تفليش الصورة", "Flash image"),
    "fastboot_confirm": (
        "ستُكتب هذه الصورة على الهاتف. تأكد أنها لهذا الموديل نفسه، فالصورة الخاطئة قد تمنع "
        "الإقلاع. لا تفصل الكابل حتى تنتهي.",
        "This image will be written to the phone. Make sure it is for this very model: a "
        "wrong one can stop it from starting. Keep the cable in until it ends."),
    "err_fastboot_image": (
        "الملف ليس صورة صالحة لهذا القسم [E427]\nالحل: اختر صورة القسم نفسه من الفيرموير الرسمي لهذا الموديل.",
        "[E427] The file is not a valid image of this partition\nFix: pick the image of that "
        "partition from this model's official firmware."),
    "chips_hint": (
        "أسماء المعالجات التي يعرفها البرنامج، للمراجعة فقط. لم تُجرَّب هذه المعالجات على هواتف "
        "حقيقية بعد. كل معالج يحتاج ملفاته: DA في MediaTek، وFDL1 وFDL2 في SPD.",
        "The chips the program knows, for reference only. They have not been tried on real "
        "phones yet. Each needs its own files: a DA for MediaTek, FDL1 and FDL2 for SPD."),
    "chips_search": ("ابحث عن معالج، مثل 6765 أو T606", "Find a chip, e.g. 6765 or T606"),
    "chips_kind": ("المحرّك", "Engine"),
    "chips_have": ("عندك ملف؟", "Have the file?"),
    "chips_yes": ("موجود", "have"),
    "chips_no": ("ناقص", "missing"),
    "chips_via_settings": ("عبر الإعدادات", "Via Settings"),
    "chips_no_dir": ("مجلد loaders غير محدد.", "The loaders folder is not set."),
    "chips_have_summary": ("عندك ملف DA لـ {have} من {total} معالج ميدياتك.",
                           "You have a DA for {have} of {total} MediaTek chips."),
    "chips_names": ("المعالج وأسماؤه", "Chip and its names"),
    "service": ('القراءة والصيانة',
        'Read & Service'),
    "spd_step_connect": ('✓ تم الاتصال بالهاتف',
        '✓ Phone connected'),
    "spd_step_ready": ('✓ الهاتف جاهز للقراءة',
        '✓ Phone ready for reading'),
    "spd_step_read": ('✓ تمت قراءة القسم',
        '✓ Partition read'),
    "err_protected": ("قسم محمي لا يُكتب ولا يُمسح [E605]\nالحل: اختر أقسامًا أخرى. الحماية تمنع تلف هوية الهاتف وإقلاعه.",
        "[E605] Protected partition; it can't be written or erased\nFix: choose other partitions. This keeps the phone's identity and boot intact."),
    "err_together": ("يجب مسح userdata و metadata معًا [E606]\nالحل: أضف القسمين إلى الزر نفسه.",
        "[E606] userdata and metadata must be erased together\nFix: put both in the same button."),
    "err_image": ("صورة ناقصة أو غير صالحة في مجلد الفيرموير [E424]\nالحل: فك ضغط الفيرموير كاملًا من جديد، ثم اختر ملف scatter منه.",
        "[E424] A firmware image is missing or not valid\nFix: extract the whole firmware again, then pick its scatter file."),
    "err_selection": ("الأقسام المحددة لا تصلح للتفليش [E425]\nالحل: حدد قسمًا واحدًا على الأقل من الأقسام المتاحة في القائمة.",
        "[E425] The selected partitions can't be flashed\nFix: select at least one of the partitions available in the list."),
    # Flashing
    "pick_scatter": ("اختيار ملف scatter…", "Pick scatter file…"),
    "scatter_error": ("ملف scatter غير صالح [E426]\nالحل: اختر ملف scatter من مجلد فيرموير رسمي كامل.",
        "[E426] The scatter file is not valid\nFix: pick the scatter file of a complete official firmware."),
    "select_all": ("تحديد الكل", "Select all"),
    "select_none": ("إلغاء التحديد", "Select none"),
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
    # WhatsApp
    "whatsapp": ("واتساب", "WhatsApp"),
    "wa_hint": (
        "نقل واتساب بين هاتفين بدون روت: ثبّت نسخة واتساب القديمة، اعمل نسخة احتياطية من "
        "الهاتف المصدر، ثم استعِدها على الهاتف الهدف وحدّثها لآخر نسخة.\n"
        "• ملفات APK توفّرها أنت (البرنامج لا يحمّل واتساب).\n"
        "• وافق على رسالة واتساب على شاشة الهاتف نفسه، واترك كلمة مرور النسخة فارغة.\n"
        "• تنجح الطريقة غالبًا على أندرويد ١١ فأقل؛ أندرويد ١٢ فأعلى قد يمنع النسخ.",
        "Move WhatsApp between phones without root: install the old WhatsApp version, back "
        "up the source phone, then restore onto the target phone and update it.\n"
        "• You supply the APK files (the program ships none).\n"
        "• Approve WhatsApp's prompt on the phone's own screen, and leave the backup "
        "password empty.\n"
        "• This usually works on Android 11 and older; Android 12+ may block the backup."),
    "wa_target": ("التطبيق", "App"),
    "wa_pkg_normal": ("واتساب", "WhatsApp"),
    "wa_pkg_business": ("واتساب للأعمال", "WhatsApp Business"),
    "wa_read": ("قراءة معلومات واتساب", "Read WhatsApp Info"),
    "wa_backup": ("نسخ بيانات واتساب احتياطيًا", "Back up WhatsApp Data"),
    "wa_restore": ("استعادة بيانات واتساب", "Restore WhatsApp Data"),
    "wa_install": ("تثبيت نسخة واتساب", "Install WhatsApp Version"),
    "wa_uninstall_keep": ("إزالة واتساب (إبقاء البيانات)", "Uninstall (keep data)"),
    "wa_uninstall_full": ("إزالة واتساب كاملة", "Full Uninstall"),
    "wa_install_any": ("تثبيت تطبيق آخر (APK)", "Install Another App"),
    "wa_pick_apk": ("اختر ملف APK", "Pick an APK file"),
    "wa_pick_backup": ("اختر ملف النسخة (.ab)", "Pick a backup file (.ab)"),
    "wa_save_backup": ("حفظ النسخة الاحتياطية…", "Save the backup…"),
    "wa_backup_filter": ("نسخة واتساب (*.ab)", "WhatsApp backup (*.ab)"),
    "wa_apk_filter": ("تطبيق أندرويد (*.apk)", "Android app (*.apk)"),
    "wa_tap_phone": ("انظر إلى شاشة الهاتف واضغط «نسخ احتياطي» أو «استعادة»، واترك كلمة المرور فارغة.",
                     "Look at the phone's screen and tap Back up or Restore; leave the password empty."),
    "wa_installed": ("النسخة المثبتة", "Installed version"),
    "wa_not_installed": ("واتساب غير مثبت على هذا الهاتف.", "WhatsApp is not installed on this phone."),
    "wa_confirm_uninstall": (
        "ستُزال واتساب وكل بياناتها من هذا الهاتف نهائيًا. تأكد من وجود نسخة احتياطية أولًا.",
        "WhatsApp and all its data will be removed from this phone for good. Make sure you "
        "have a backup first."),
    "wa_uninstall_go": ("إزالة", "Uninstall"),
    "wa_confirm_restore": (
        "ستُستبدل بيانات واتساب الحالية على هذا الهاتف ببيانات النسخة. هل تتابع؟",
        "This replaces the current WhatsApp data on this phone with the backup. Continue?"),
    "wa_restore_go": ("استعادة", "Restore"),
    "wa_bad_apk": ('الملف ليس APK صالحًا [E701]\nالحل: اختر ملف تطبيق بامتداد .apk.',
                   '[E701] Not a valid APK file\nFix: pick an app file ending in .apk.'),
    "wa_bad_backup": ('الملف ليس نسخة .ab صالحة [E702]\nالحل: اختر ملف نسخة احتياطية بامتداد .ab.',
                      '[E702] Not a valid .ab backup\nFix: pick a backup file ending in .ab.'),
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
