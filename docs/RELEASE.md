# Syriatool — المثبّت والإصدارات

> **الحالة:** نجح البناء الآلي وصنع المثبّت على GitHub Actions يوم 2026-12-28. لم يُجرَّب
> المثبّت على جهاز ويندوز ولا مع هاتف بعد. دليل الفني: [USER-GUIDE-AR.md](USER-GUIDE-AR.md).

## ⚠️ رخصة GPLv3 — اقرأ قبل توزيع أو بيع أي نسخة

المثبّت **يتضمّن mtkclient المرخّص بـ GPLv3**. توزيع هذا المثبّت (بيعًا أو مجانًا)
**يُلزمك بتوفير الشيفرة المصدرية المقابلة** لمن يستلمه، وفق شروط الرخصة، ولا يجوز منعه
من إعادة توزيعها. يشمل ذلك الـ commit المضمَّن من mtkclient بالضبط، وقد يشمل شيفرة
Syriatool نفسها. **خذ استشارة قانونية قبل البيع.**

وانتبه أيضًا إلى:
- **adb من Google:** رخصة Android SDK تقيّد إعادة التوزيع (البند 3.4)، مع استثناء
  للمكوّنات مفتوحة المصدر (3.5). تأكّد قانونيًا من حقّك في تضمين `adb.exe` وملفّي DLL.
- **PySide6 (LGPL)** و**libusb (LGPL)** لهما التزامات خاصة.
- المستودع الخاص أو رابط الـ Release الخاص **لا يُعدّ** توفيرًا للمصدر لزبائنك.

## 🔒 الكتابة على الأجهزة مقفلة

المثبّت يُشحن و**الكتابة معطّلة**. تبقى خلف `SRYATOOL_ENABLE_WRITE` حتى ينجح
**اختبار مقاطعة الكتابة الإلزامي** على العتاد (انظر `packaging/README-drivers.md`، القسم 6).
لا تضبط هذا المتغيّر في المثبّت ولا في أجهزة الزبائن قبل ذلك.

## المثبّت بنقرة واحدة

`Syriatool-Setup-0.1.0.exe`: نقرة مزدوجة، ثم يثبّت البرنامج في Program Files (يطلب صلاحية
المسؤول)، ويضيف اختصارًا في قائمة ابدأ، واختصار سطح مكتب اختياريًا، ومزيل تثبيت. اللغتان
العربية والإنجليزية.

**لا يثبّت** تعريفات USB ولا ملفات DA/preloader؛ على الفني تجهيزها
(`packaging/README-drivers.md`). الملف غير موقَّع رقميًا، فقد يعرض SmartScreen تحذيرًا.

## تراخيص المكوّنات

يعرض المثبّت `packaging/THIRD-PARTY-NOTICES.txt` في صفحة الترخيص، ويضعه مع نصوص GPL و
LGPL في مجلد التثبيت. **املأ خانات `REPLACE`** (اسم البائع وبريده) قبل أي توزيع، وحدّث
رقم commit الخاص بـ mtkclient فيه كلما غيّرته.

## libusb وadb

لم تعد هناك حاجة لملء بصمة libusb: المكتبة تأتي الآن من حزمة pip المثبّتة
`libusb-package==1.0.30.1` (من PyPI) عبر `requirements.txt`.
بصمة platform-tools مأخوذة من فهارس طرف ثالث (Scoop و winget) ولم نحسبها بأنفسنا.

## البناء الآلي (GitHub Actions)

الملف `.github/workflows/build-windows.yml` يعمل عند: الدفع إلى `main`، ووسم `v*`،
أو يدويًا (**Actions ← build-windows ← Run workflow**). يشغّل الاختبارات، ويجلب adb
(وتأتي libusb مع تبعيات pip)، ويبني بـ PyInstaller، ثم يصنع المثبّت بـ Inno Setup.

**أين تجد المثبّت:**
- من التشغيل: **Actions ← اختر التشغيل ← Artifacts ← Syriatool-Setup** (ملف zip بداخله المثبّت).
- من الإصدار: **Releases** (يُنشأ عند دفع وسم `v*` فقط).

## إنشاء المستودع والدفع لأول مرة

1. على GitHub: **New repository** ← اسم مثل `sryatool` ← اختر **Private** مبدئيًا ←
   **لا تضف** README ولا `.gitignore` ولا رخصة (يجب أن يكون فارغًا).
2. من مجلد المشروع (استبدل `USERNAME`):

```bat
git remote add origin https://github.com/USERNAME/sryatool.git
git push -u origin phase1:main
```

3. افتح تبويب **Actions** وتابع التشغيل.

الدفعات التالية: `git push origin phase1:main`.

## إصدار جديد

1. غيّر `AppVersion` في `packaging/installer.iss` (والرقم في `pyproject.toml` و`src/sryatool/__init__.py`) ثم أودِع وادفع.
2. بعد نجاح البناء:

```bat
git tag v0.1.0
git push origin v0.1.0
```

الوسم يجب أن يطابق `AppVersion` وإلا فشل البناء.

## بناء محلي على ويندوز

ثبّت Inno Setup 6.5 أو أحدث (يتطلّبه ملف اللغة العربية)، وضع ملفات `vendor\adb\`، ثم شغّل `packaging\build-installer.bat`.
الناتج في `dist\installer\`.

## قبل أي إصدار للبيع

- ثبّت commit لـ mtkclient اجتاز التحقق على العتاد (الحالي مؤقّت).
- استبدل اسم الناشر المؤقّت في `installer.iss`. لا تغيّر `AppId` بعد أول إصدار.
- أكمل قائمة التحقق على العتاد في `packaging/README-drivers.md`.
