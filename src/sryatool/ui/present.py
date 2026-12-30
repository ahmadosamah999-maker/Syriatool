"""UI decisions and texts that need no Qt, so they are unit-testable."""

import os
import re
import time
from dataclasses import dataclass
from dataclasses import dataclass
from datetime import datetime

from sryatool.core.types import DeviceInfo, DeviceMode, Partition
from sryatool.detect.monitor import Connected, Disconnected, Event
from sryatool.scatter.parser import is_protected
from sryatool.ui.strings import tr

MTK_MODES = (DeviceMode.MTK_BROM, DeviceMode.MTK_PRELOADER)
SERIAL_MODES = (DeviceMode.MTK_BROM, DeviceMode.MTK_PRELOADER,
                DeviceMode.SPD_DOWNLOAD, DeviceMode.QUALCOMM_EDL,
                DeviceMode.SAMSUNG_DOWNLOAD)
BRANDS = ("Samsung", "Xiaomi", "OPPO", "Vivo", "Honor", "Tecno", "Infinix", "Itel", "Realme", "Motorola")


@dataclass(frozen=True)
class BrandProfile:
    name: str
    chips: tuple[str, ...]
    default_chip: str
    default_branch: str = "brom"
    samsung_mode: bool = False
    meta_mode: bool = False
    summary_ar: str = ""
    summary_en: str = ""

    def summary(self) -> str:
        from sryatool.ui.strings import is_rtl
        return self.summary_ar if is_rtl() else self.summary_en


BRAND_PROFILES: dict[str, BrandProfile] = {
    "Samsung": BrandProfile(
        "Samsung", ("mtk", "qcom", "spd"), "mtk", default_branch="samsung", samsung_mode=True, meta_mode=False,
        summary_ar="وضعيات سامسونج: *#0*# / Download Mode + MTK + Qualcomm EDL + SPD",
        summary_en="Samsung Modes: *#0*# / Download Mode + MTK + Qualcomm EDL + SPD",
    ),
    "Infinix": BrandProfile(
        "Infinix", ("mtk", "spd"), "mtk", samsung_mode=False, meta_mode=True,
        summary_ar="وضعيات Infinix: أقسام MTK الثلاثة (BROM / Preloader-V6 / Meta) + SPD Unisoc",
        summary_en="Infinix Modes: 3 MTK Sections (BROM / Preloader-V6 / Meta) + SPD Unisoc",
    ),
    "Tecno": BrandProfile(
        "Tecno", ("mtk", "spd"), "mtk", samsung_mode=False, meta_mode=True,
        summary_ar="وضعيات Tecno: أقسام MTK الثلاثة (BROM / Preloader-V6 / Meta) + SPD Unisoc",
        summary_en="Tecno Modes: 3 MTK Sections (BROM / Preloader-V6 / Meta) + SPD Unisoc",
    ),
    "Itel": BrandProfile(
        "Itel", ("spd", "mtk"), "spd", default_branch="spd", samsung_mode=False, meta_mode=True,
        summary_ar="وضعيات Itel: وضع SPD / Unisoc (الأساسي) + أقسام MTK الثلاثة (BROM / Preloader / Meta)",
        summary_en="Itel Modes: SPD / Unisoc (Primary) + 3 MTK Sections (BROM / Preloader / Meta)",
    ),
    "Xiaomi": BrandProfile(
        "Xiaomi", ("mtk", "qcom", "spd"), "mtk", samsung_mode=False, meta_mode=False,
        summary_ar="وضعيات Xiaomi / Redmi / Poco: MTK (BROM/HyperOS V6) + Qualcomm EDL + Fastboot + SPD",
        summary_en="Xiaomi / Redmi / Poco Modes: MTK (BROM/HyperOS V6) + Qualcomm EDL + Fastboot + SPD",
    ),
    "Honor": BrandProfile(
        "Honor", ("mtk", "qcom"), "mtk", default_branch="preloader", samsung_mode=False, meta_mode=False,
        summary_ar="وضعيات Honor: MTK (BROM/Preloader-V6) + Qualcomm EDL + Fastboot / ADB",
        summary_en="Honor Modes: MTK (BROM/Preloader-V6) + Qualcomm EDL + Fastboot / ADB",
    ),
    "OPPO": BrandProfile(
        "OPPO", ("mtk", "qcom"), "mtk", default_branch="preloader", samsung_mode=False, meta_mode=False,
        summary_ar="وضعيات OPPO: MTK (BROM/Preloader) + Qualcomm EDL + ADB / MTP",
        summary_en="OPPO Modes: MTK (BROM/Preloader) + Qualcomm EDL + ADB / MTP",
    ),
    "Vivo": BrandProfile(
        "Vivo", ("mtk", "qcom"), "mtk", default_branch="preloader", samsung_mode=False, meta_mode=False,
        summary_ar="وضعيات Vivo: MTK (BROM/Preloader) + Qualcomm EDL + ADB / MTP",
        summary_en="Vivo Modes: MTK (BROM/Preloader) + Qualcomm EDL + ADB / MTP",
    ),
    "Realme": BrandProfile(
        "Realme", ("spd", "mtk", "qcom"), "spd", default_branch="spd", samsung_mode=False, meta_mode=False,
        summary_ar="وضعيات Realme: SPD Unisoc (سلسلة C/Note) + MTK + Qualcomm EDL",
        summary_en="Realme Modes: SPD Unisoc (C/Note Series) + MTK + Qualcomm EDL",
    ),
    "Motorola": BrandProfile(
        "Motorola", ("spd", "mtk"), "spd", default_branch="spd", samsung_mode=False, meta_mode=False,
        summary_ar="وضعيات Motorola: SPD Unisoc (Moto E) + MTK (Moto G) + Fastboot (Config/FRP)",
        summary_en="Motorola Modes: SPD Unisoc (Moto E) + MTK (Moto G) + Fastboot (Config/FRP)",
    ),
}


def brand_profile(brand: str) -> BrandProfile:
    return BRAND_PROFILES.get(brand, BRAND_PROFILES["Samsung"])


def format_soc_display(raw_soc: str | None) -> str:
    """Attach a clear human-readable chipset family to raw SoC codenames (e.g. ums9230 -> Unisoc / SPD)."""
    soc = (raw_soc or "").strip()
    if not soc:
        return ""
    low = soc.lower()
    if any(t in low for t in ("ums", "sp98", "sc98", "sc77", "ud710", "sprd", "unisoc", "tiger", "t603", "t606", "t612")):
        return f"{soc} (Unisoc / SPD)"
    if any(t in low for t in ("mt6", "mt8", "helio", "dimensity", "mediatek")):
        return f"{soc} (MediaTek)"
    if any(t in low for t in ("qcom", "msm", "sdm", "sm6", "sm7", "sm8", "sm4", "bengal", "trinket", "holi", "lahaina")):
        return f"{soc} (Qualcomm)"
    return soc


def platform_from_adb_info(info: DeviceInfo) -> str | None:
    """Infer chip platform (mtk / spd / qcom) from ADB getprop SoC string."""
    raw = f"{info.extra.get('soc_platform', '')} {info.chipset or ''}".lower()
    if any(tok in raw for tok in ("ums", "sp98", "sc98", "sc77", "ud710", "sprd", "unisoc", "tiger", "t603", "t606", "t612")):
        return "spd"
    if any(tok in raw for tok in ("mt6", "mt8", "helio", "dimensity", "mediatek")):
        return "mtk"
    if any(tok in raw for tok in ("qcom", "msm", "sdm", "sm6", "sm7", "sm8", "sm4", "bengal", "trinket", "holi", "lahaina", "taro", "kalama", "kona")):
        return "qcom"
    return None


def format_work_line(line: str) -> str | None:
    """Translate noisy raw CLI lines into clean technician-friendly output for Connection box."""
    text = (line or "").strip()
    if not text:
        return None
    low = text.lower()
    if low.startswith("starting: intent"):
        if "youtube" in low:
            return "• جارٍ تشغيل YouTube على شاشة الهاتف…"
        if "google.com" in low:
            return "• جارٍ تشغيل Chrome على شاشة الهاتف…"
        if "settings" in low:
            return "• جارٍ فتح إعدادات الهاتف…"
        return None
    if "warning: activity not started" in low:
        return "• الشاشة الرئيسية مفتوحة بالفعل على الهاتف."
    m = re.match(r"^(\[\d+/\d+\])\s+adb\s+(.+)$", text)
    if m:
        step, cmd = m.group(1), m.group(2)
        if "setup_wizard_has_run" in cmd:
            return f"• {step} تفعيل حالة إكمال معالج الإعداد الأولي…"
        if "content insert" in cmd and "user_setup_complete" in cmd:
            return f"• {step} تثبيت حالة اكتمال الإعداد في النظام…"
        if "user_setup_complete" in cmd:
            return f"• {step} تفعيل اكتمال إعداد المستخدم…"
        if "device_provisioned" in cmd:
            return f"• {step} تفعيل تهيئة الجهاز (Device Provisioned)…"
        if "android.intent.category.HOME" in cmd:
            return f"• {step} فتح الشاشة الرئيسية للهاتف…"
        if "youtube.com" in cmd:
            return f"• {step} إرسال أمر فتح YouTube…"
        if "google.com" in cmd:
            return f"• {step} إرسال أمر فتح Chrome…"
        if cmd == "reboot":
            return f"• {step} إعادة تشغيل النظام…"
        if cmd == "reboot recovery":
            return f"• {step} إعادة التشغيل إلى وضع Recovery…"
        if cmd == "reboot edl":
            return f"• {step} إعادة التشغيل إلى وضع Qualcomm EDL 9008…"
        if cmd == "reboot download":
            return f"• {step} إعادة التشغيل إلى وضع Samsung Download…"
        if cmd == "shell dumpsys battery":
            return f"• {step} قراءة حالة البطارية…"
    return line


@dataclass(frozen=True)
class BrandProfile:
    name: str
    chips: tuple[str, ...]
    default_chip: str
    samsung_mode: bool = False
    meta_mode: bool = False
    summary_ar: str = ""
    summary_en: str = ""

    def summary(self) -> str:
        from sryatool.ui.strings import is_rtl
        return self.summary_ar if is_rtl() else self.summary_en


BRAND_PROFILES: dict[str, BrandProfile] = {
    "Samsung": BrandProfile(
        "Samsung", ("mtk", "qcom", "spd"), "mtk", samsung_mode=True, meta_mode=False,
        summary_ar="وضعيات سامسونج: *#0*# / Download Mode + MTK + Qualcomm EDL + SPD",
        summary_en="Samsung Modes: *#0*# / Download Mode + MTK + Qualcomm EDL + SPD",
    ),
    "Infinix": BrandProfile(
        "Infinix", ("mtk", "spd"), "mtk", samsung_mode=False, meta_mode=True,
        summary_ar="وضعيات Infinix: أقسام MTK الثلاثة (BROM / Preloader-V6 / Meta) + SPD Unisoc",
        summary_en="Infinix Modes: 3 MTK Sections (BROM / Preloader-V6 / Meta) + SPD Unisoc",
    ),
    "Tecno": BrandProfile(
        "Tecno", ("mtk", "spd"), "mtk", samsung_mode=False, meta_mode=True,
        summary_ar="وضعيات Tecno: أقسام MTK الثلاثة (BROM / Preloader-V6 / Meta) + SPD Unisoc",
        summary_en="Tecno Modes: 3 MTK Sections (BROM / Preloader-V6 / Meta) + SPD Unisoc",
    ),
    "Itel": BrandProfile(
        "Itel", ("spd", "mtk"), "spd", samsung_mode=False, meta_mode=True,
        summary_ar="وضعيات Itel: وضع SPD / Unisoc (الأساسي) + أقسام MTK الثلاثة (BROM / Preloader / Meta)",
        summary_en="Itel Modes: SPD / Unisoc (Primary) + 3 MTK Sections (BROM / Preloader / Meta)",
    ),
    "Xiaomi": BrandProfile(
        "Xiaomi", ("mtk", "qcom", "spd"), "mtk", samsung_mode=False, meta_mode=False,
        summary_ar="وضعيات Xiaomi / Redmi / Poco: MTK (BROM/HyperOS V6) + Qualcomm EDL + Fastboot + SPD",
        summary_en="Xiaomi / Redmi / Poco Modes: MTK (BROM/HyperOS V6) + Qualcomm EDL + Fastboot + SPD",
    ),
    "Honor": BrandProfile(
        "Honor", ("mtk", "qcom"), "mtk", samsung_mode=False, meta_mode=False,
        summary_ar="وضعيات Honor: MTK (BROM/Preloader-V6) + Qualcomm EDL + Fastboot / ADB",
        summary_en="Honor Modes: MTK (BROM/Preloader-V6) + Qualcomm EDL + Fastboot / ADB",
    ),
    "OPPO": BrandProfile(
        "OPPO", ("mtk", "qcom"), "mtk", samsung_mode=False, meta_mode=False,
        summary_ar="وضعيات OPPO: MTK (BROM/Preloader) + Qualcomm EDL + ADB / MTP",
        summary_en="OPPO Modes: MTK (BROM/Preloader) + Qualcomm EDL + ADB / MTP",
    ),
    "Vivo": BrandProfile(
        "Vivo", ("mtk", "qcom"), "mtk", samsung_mode=False, meta_mode=False,
        summary_ar="وضعيات Vivo: MTK (BROM/Preloader) + Qualcomm EDL + ADB / MTP",
        summary_en="Vivo Modes: MTK (BROM/Preloader) + Qualcomm EDL + ADB / MTP",
    ),
    "Realme": BrandProfile(
        "Realme", ("spd", "mtk", "qcom"), "spd", samsung_mode=False, meta_mode=False,
        summary_ar="وضعيات Realme: SPD Unisoc (سلسلة C/Note) + MTK + Qualcomm EDL",
        summary_en="Realme Modes: SPD Unisoc (C/Note Series) + MTK + Qualcomm EDL",
    ),
    "Motorola": BrandProfile(
        "Motorola", ("spd", "mtk"), "spd", samsung_mode=False, meta_mode=False,
        summary_ar="وضعيات Motorola: SPD Unisoc (Moto E) + MTK (Moto G) + Fastboot (Config/FRP)",
        summary_en="Motorola Modes: SPD Unisoc (Moto E) + MTK (Moto G) + Fastboot (Config/FRP)",
    ),
}


def brand_profile(brand: str) -> BrandProfile:
    return BRAND_PROFILES.get(brand, BRAND_PROFILES["Samsung"])


def platform_from_adb_info(info: DeviceInfo) -> str | None:
    """Infer chip platform (mtk / spd / qcom) from ADB getprop SoC string."""
    raw = f"{info.extra.get('soc_platform', '')} {info.chipset or ''}".lower()
    if any(tok in raw for tok in ("ums", "sp98", "sc98", "sc77", "ud710", "sprd", "unisoc", "tiger", "t603", "t606", "t612")):
        return "spd"
    if any(tok in raw for tok in ("mt6", "mt8", "helio", "dimensity", "mediatek")):
        return "mtk"
    if any(tok in raw for tok in ("qcom", "msm", "sdm", "sm6", "sm7", "sm8", "sm4", "bengal", "trinket", "holi", "lahaina", "taro", "kalama", "kona")):
        return "qcom"
    return None


def format_work_line(line: str) -> str | None:
    """Translate noisy raw CLI lines into clean technician-friendly output for Connection box."""
    text = (line or "").strip()
    if not text:
        return None
    low = text.lower()
    if low.startswith("starting: intent"):
        if "youtube" in low:
            return "• جارٍ تشغيل YouTube على شاشة الهاتف…"
        if "google.com" in low:
            return "• جارٍ تشغيل Chrome على شاشة الهاتف…"
        if "settings" in low:
            return "• جارٍ فتح إعدادات الهاتف…"
        return None
    if "warning: activity not started" in low:
        return "• الشاشة الرئيسية مفتوحة بالفعل على الهاتف."
    m = re.match(r"^(\[\d+/\d+\])\s+adb\s+(.+)$", text)
    if m:
        step, cmd = m.group(1), m.group(2)
        if "setup_wizard_has_run" in cmd:
            return f"• {step} تفعيل حالة إكمال معالج الإعداد الأولي…"
        if "content insert" in cmd and "user_setup_complete" in cmd:
            return f"• {step} تثبيت حالة اكتمال الإعداد في النظام…"
        if "user_setup_complete" in cmd:
            return f"• {step} تفعيل اكتمال إعداد المستخدم…"
        if "device_provisioned" in cmd:
            return f"• {step} تفعيل تهيئة الجهاز (Device Provisioned)…"
        if "android.intent.category.HOME" in cmd:
            return f"• {step} فتح الشاشة الرئيسية للهاتف…"
        if "youtube.com" in cmd:
            return f"• {step} إرسال أمر فتح YouTube…"
        if "google.com" in cmd:
            return f"• {step} إرسال أمر فتح Chrome…"
        if cmd == "reboot":
            return f"• {step} إعادة تشغيل النظام…"
        if cmd == "reboot recovery":
            return f"• {step} إعادة التشغيل إلى وضع Recovery…"
        if cmd == "reboot edl":
            return f"• {step} إعادة التشغيل إلى وضع Qualcomm EDL 9008…"
        if cmd == "reboot download":
            return f"• {step} إعادة التشغيل إلى وضع Samsung Download…"
        if cmd == "shell dumpsys battery":
            return f"• {step} قراءة حالة البطارية…"
    return line
# Audio, HID, printer, storage, hub, smart card, video, wireless: never a phone
# we serve unless its ids or another interface say so.
_PERIPHERAL_CLASSES = frozenset({0x01, 0x03, 0x07, 0x08, 0x09, 0x0B, 0x0E, 0xE0})


def mode_text(mode: DeviceMode) -> str:
    if mode is DeviceMode.UNKNOWN:
        return f"{tr('unrecognized_mode')} / {tr('unrecognized_mode', 'en')}"
    return tr(f"mode_{mode.name.lower()}")


def describe_event(event: Event) -> str:
    """One readable line for a connect or disconnect event."""
    ids = f"{event.vid:04X}:{event.pid:04X}"
    if isinstance(event, Connected):
        return f"{tr('device_connected')}: {mode_text(event.mode)} (USB {ids})"
    return f"{tr('device_disconnected')} (USB {ids})"


def is_peripheral(event: Connected) -> bool:
    """True for an unrecognized mouse, drive, hub and the like."""
    if event.mode is not DeviceMode.UNKNOWN:
        return False
    classes = {triple[0] for triple in event.interfaces}
    if event.usb_class not in (None, 0x00, 0xEF):  # those defer to interfaces
        classes.add(event.usb_class)
    return bool(classes) and classes <= _PERIPHERAL_CLASSES


class DevicePresence:
    """The device to show, given every connect and disconnect seen so far."""

    def __init__(self):
        self._devices: dict[tuple[int, int], DeviceMode] = {}

    def update(self, event: Event) -> bool:
        """Apply ``event``; True if the effective device or its mode changed.

        Pages keep what they show, including a read in progress, on False.
        """
        before = self.target
        key = (event.vid, event.pid)
        if isinstance(event, Connected) and not is_peripheral(event):
            self._devices[key] = event.mode
        else:
            self._devices.pop(key, None)
        return self.target != before

    @property
    def target(self) -> tuple[DeviceMode, int, int] | None:
        """(mode, vid, pid): the latest recognized device, else the latest one."""
        devices = [(mode, *key) for key, mode in self._devices.items()]
        known = [d for d in devices if d[0] is not DeviceMode.UNKNOWN]
        return (known or devices or [None])[-1]

    @property
    def mode(self) -> DeviceMode | None:
        target = self.target
        return None if target is None else target[0]


class AutoConnect:
    """Decides when to read a phone without being asked. Knows time, not Qt."""

    RETRY_AFTER = 3  # seconds, while the phone shows its "Allow USB debugging?" box
    MAX_RETRIES = 20
    SETTLE = 15  # after a read the phone runs the DA and may reappear with other ids

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self.enabled = False
        self._retry_at: float | None = None
        self._retries = 0
        self._quiet_until = 0.0

    def should_read(self, mode: DeviceMode | None, changed: bool) -> bool:
        """``changed``: the phone just appeared or switched mode. Ask regularly."""
        if changed:
            self._retry_at, self._retries = None, 0
        if not self.enabled:
            return False
        if mode in MTK_MODES:
            return changed and self._clock() >= self._quiet_until
        if mode is DeviceMode.ADB:
            return changed or (self._retry_at is not None
                               and self._clock() >= self._retry_at)
        return False

    def finished(self, info: DeviceInfo) -> None:
        """Tell the outcome of a read."""
        status = info.extra.get("status")
        self._retry_at = None
        if status in ("unauthorized", "offline"):
            if self._retries < self.MAX_RETRIES:
                self._retries += 1
                self._retry_at = self._clock() + self.RETRY_AFTER
        elif status is None and info.mode in MTK_MODES:
            self._quiet_until = self._clock() + self.SETTLE


class EventFilter:
    """Keep devices the UI should not mention out of the monitor's events.

    The first batch is what was attached at launch: only recognized phones pass,
    since internal hardware is often unrecognized too. Later, peripherals are
    dropped. A dropped device's disconnection is dropped with it.
    """

    def __init__(self):
        self._startup = True
        self._shown: set[tuple[int, int]] = set()

    def __call__(self, events: list[Event]) -> list[Event]:
        visible: list[Event] = []
        for event in events:
            key = (event.vid, event.pid)
            if isinstance(event, Connected):
                hidden = (event.mode is DeviceMode.UNKNOWN if self._startup
                          else is_peripheral(event))
                if not hidden:
                    self._shown.add(key)
                    visible.append(event)
                    continue
            if key in self._shown:  # gone, or turned into something hidden
                self._shown.remove(key)
                visible.append(Disconnected(*key))
        self._startup = False
        return visible


def engine_for(mode: DeviceMode | None, engines):
    """The engine that can read a device in ``mode``, or None.

    A phone's interfaces can't always be read, so an unknown or absent mode
    asks adb too, which only reads.
    """
    if mode in MTK_MODES:
        return engines.mtk
    if mode in (None, DeviceMode.UNKNOWN, DeviceMode.ADB):
        return engines.adb
    return None


def driver_lines(devices) -> list[tuple[bool, str]]:
    """(working, text) for each driver of a phone that was just connected."""
    lines = []
    for device in devices:
        name = device.name or device.kind or device.ids
        if device.working:
            text = f"{tr('driver')}: {name} — {device.provider} {device.version}"
            line = (True, text.rstrip(" —"))
        else:
            line = (False, f"{tr('driver_missing')}: {name} (USB {device.ids})")
        if line not in lines:
            lines.append(line)
    return lines or [(False, tr("driver_unknown"))]


def port_lines(devices) -> list[tuple[bool, str]]:
    """(working, text) for each COM-port device a scan found; one line if none."""
    if not devices:
        return [(False, tr("no_port"))]
    lines = []
    for device in devices:
        name = device.name or device.kind or device.ids
        if device.working:
            lines.append((True, f"{tr('scan_done')}: {name}"))
        else:
            lines.append((False, f"{tr('driver_missing')}: {name} (USB {device.ids})"))
    return lines


def brand_of(info: DeviceInfo) -> str | None:
    """Which of ``BRANDS`` made the phone, or None."""
    text = f"{info.brand or ''} {info.model or ''}".lower()
    if "redmi" in text or "poco" in text:
        return "Xiaomi"
    if "huawei" in text:
        return "Honor"
    if "moto" in text or "lenovo" in text:
        return "Motorola"
    return next((brand for brand in BRANDS if brand.lower() in text), None)


def info_lines(info: DeviceInfo) -> list[str]:
    """The lines to show for ``info``; only fields its mode can expose."""
    status = info.extra.get("status")
    if status:
        detail = info.extra.get("error")
        return [tr(f"status_{status}")] + ([str(detail)] if detail else [])
    if info.mode is DeviceMode.ADB:
        battery = None if info.battery is None else f"{info.battery}%"
        fields = [
            ("brand", info.brand), ("model", info.model),
            ("android_version", info.android_version), ("build", info.build),
            ("security_patch", info.security_patch), ("battery", battery),
            ("imei", info.imei),
        ]
        lines = [f"{tr(key)}: {value or '—'}" for key, value in fields]
        if info.extra.get("soc_platform"):
            lines.append(f"{tr('soc_platform')}: {format_soc_display(info.extra['soc_platform'])}")
        if info.extra.get("serial_no"):
            lines.append(f"{tr('serial_no')}: {info.extra['serial_no']}")
        if info.extra.get("bootloader_state"):
            bl = tr("bl_locked" if info.extra["bootloader_state"] == "locked" else "bl_unlocked")
            lines.append(f"{tr('bootloader_state')}: {bl}")
        return lines
    if info.mode is DeviceMode.MTP:
        fields = [("brand", info.brand), ("model", info.model), ("usb", info.extra.get("usb"))]
        lines = [f"{tr(key)}: {value or '—'}" for key, value in fields]
        if info.extra.get("soc_platform"):
            lines.append(f"{tr('soc_platform')}: {info.extra['soc_platform']}")
        if info.extra.get("serial_no"):
            lines.append(f"{tr('serial_no')}: {info.extra['serial_no']}")
        if info.extra.get("bootloader_state"):
            bl = tr("bl_locked" if info.extra["bootloader_state"] == "locked" else "bl_unlocked")
            lines.append(f"{tr('bootloader_state')}: {bl}")
        return lines
    lines = [f"{tr('chipset')}: {info.chipset or '—'}",
             f"{tr('storage')}: {info.storage or '—'}"]
    labels = {key: tr(key) for key in ("hwcode", "hwid", "pk_hash", "loader_files", "loader_error")}
    return lines + [f"{labels.get(key, key)}: {value}"
                    for key, value in info.extra.items()]


def device_report(lines: list[str], now: datetime) -> str:
    """The shown details as a text to copy, print or keep with the repair."""
    return "\n".join([f"SryaTool — {tr('device_info')}", f"{now:%Y-%m-%d %H:%M}",
                      "", *lines, ""])


def report_file_name(info: DeviceInfo, now: datetime) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", info.model or info.chipset or "")
    return f"SryaTool-{name.strip('-.') or 'device'}-{now:%Y%m%d-%H%M}.txt"


def import_summary(result) -> str:
    """One readable block describing a DA-folder import; see loaders.import_da_folder."""
    if not (result.added or result.skipped or result.unidentified):
        return tr("import_none")
    lines = []
    if result.added:
        chips = ", ".join(sorted({platform for _, platform in result.added}))
        lines.append(f"{tr('import_added')}: {chips} ({len(result.added)})")
    if result.skipped:
        lines.append(f"{len(result.skipped)} {tr('import_skipped')}")
    if result.unidentified:
        shown = ", ".join(result.unidentified[:6])
        more = " …" if len(result.unidentified) > 6 else ""
        lines.append(f"{len(result.unidentified)} {tr('import_unmatched')}: {shown}{more}")
    return "\n".join(lines)


def why_locked(engine) -> str:
    """Why this phone engine can't write, for the pages that do; "" if it can."""
    if engine is None:
        return tr("flash_no_engine")
    return "" if getattr(engine, "writing_enabled", False) else tr("writing_locked")


def is_selectable(partition: Partition) -> bool:
    """Whether the technician may tick this partition for flashing."""
    return (partition.is_download and bool(partition.file_name)
            and not is_protected(partition.name))


def is_backup_default(name: str) -> bool:
    """Tick all but the customer's own data: huge, private and usually encrypted."""
    return name.lower() not in ("userdata", "cache")


_NV_TOKENS = {
    "mtk": ("nvram", "nvdata", "protect", "nvcfg", "proinfo", "seccfg"),
    "spd": ("fixnv", "runtimenv", "prodnv"),
    "qcom": ("modemst", "fsg", "fsc", "persist", "efs"),
}


def is_nv_identity(name: str, platform: str = "mtk") -> bool:
    """True for critical network/IMEI/calibration partitions worth one-click safety backup."""
    base = name.strip().lower()
    for suffix in ("_a", "_b", "_c"):
        if base.endswith(suffix):
            base = base[:-2]
            break
    tokens = _NV_TOKENS.get(platform, _NV_TOKENS["mtk"])
    return any(tok in base for tok in tokens)


_NV_TOKENS = {
    "mtk": ("nvram", "nvdata", "protect", "nvcfg", "proinfo", "seccfg"),
    "spd": ("fixnv", "runtimenv", "prodnv"),
    "qcom": ("modemst", "fsg", "fsc", "persist", "efs"),
}


def is_nv_identity(name: str, platform: str = "mtk") -> bool:
    """True for critical network/IMEI/calibration partitions worth one-click safety backup."""
    base = name.strip().lower()
    for suffix in ("_a", "_b", "_c"):
        if base.endswith(suffix):
            base = base[:-2]
            break
    tokens = _NV_TOKENS.get(platform, _NV_TOKENS["mtk"])
    return any(tok in base for tok in tokens)


def size_text(size: int) -> str:
    if size >= 1024 ** 3:
        return f"{size / 1024 ** 3:.1f} GB"
    if size >= 1024 ** 2:
        return f"{size / 1024 ** 2:.1f} MB"
    return f"{-(-size // 1024)} KB"


def backup_result_lines(result) -> list[str]:
    """Outcome, then how many partitions were saved and where."""
    lines = [tr("backup_ok") if result.ok
             else f"{tr('backup_error')}: {result.error}"]
    if result.saved:
        lines.append(f"{tr('backup_count')}: {len(result.saved)} — "
                     f"{os.path.dirname(result.saved[0])}")
    return lines


def task_result_text(result) -> str:
    """One line for a finished adb task."""
    if result.ok:
        return tr("task_ok")
    reason = tr(f"status_{result.status}") if result.status else result.error
    return f"{tr('task_failed')}: {reason}"


def wipe_result_lines(result) -> list[str]:
    """Outcome, then what was erased and what the phone does not have."""
    lines = [tr("wipe_ok") if result.ok else f"{tr('wipe_failed')}: {result.error}"]
    if result.erased:
        lines.append(f"{tr('wipe_erased')}: {', '.join(result.erased)}")
    if result.skipped:
        lines.append(f"{tr('wipe_skipped')}: {', '.join(result.skipped)}")
    return lines


def result_lines(result) -> list[str]:
    """Outcome, then what was written and what was skipped."""
    lines = [tr("flash_ok") if result.ok
             else f"{tr('flash_failed')}: {result.error}"]
    if result.written:
        lines.append(f"{tr('flash_written')}: {', '.join(result.written)}")
    if result.skipped:
        lines.append(f"{tr('flash_skipped')}: {', '.join(result.skipped)}")
    return lines
