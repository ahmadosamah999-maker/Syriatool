"""Quick Service Tools: Samsung *#0*# ADB Enabler, MTK/Infinix Meta Mode ADB,
MTP/ADB YouTube & Chrome Browser Launcher, and Google FRP Reset helper.

Pure Python (no Qt). Uses ``pyserial`` for AT/Meta COM communication and
``pyusb`` (MTP) / ``AdbEngine`` for browser launching, with injectable
transports for full unit testing without hardware.
"""

from __future__ import annotations

import struct
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from sryatool.engines.adb_engine import AdbEngine, AdbTask, FRP_RESET_COMMANDS

YOUTUBE_URL = "https://www.youtube.com"
CHROME_URL = "https://www.google.com"

# Verified Samsung *#0*# Test Mode AT sequence to trigger USB Debugging prompt
SAMSUNG_TESTMODE_AT_COMMANDS: tuple[str, ...] = (
    "AT",
    "AT+DEVCONINFO",
    "AT+KSTRINGB=0,3",
    "AT+DUMPCTRL=1,0",
    "AT+DEBUGLVC=0,5",
    "AT+SWATD=0",
    "AT+ACTIVATE=0,0,0",
    "AT+SWATD=1",
    "AT+DEBUGLVC=0,5",
)

# MediaTek / Infinix / Tecno / Itel Meta Mode AT sequences
MTK_META_INFO_COMMANDS: tuple[str, ...] = (
    "AT",
    "AT+CGMI",
    "AT+CGMM",
    "AT+CGMR",
    "AT+DEVCONINFO",
)
MTK_META_ADB_COMMANDS: tuple[str, ...] = (
    "AT",
    "AT+EADB=1",
    "AT+EMETACFG=1",
    "AT+ESUO=4",
    "AT+EMETA=1",
)
MTK_META_FACTORY_RESET_COMMANDS: tuple[str, ...] = (
    "AT",
    "AT+EMETAFACTORY=1",
    "AT+EFACTORY=1",
)
MTK_META_REBOOT_COMMANDS: tuple[str, ...] = (
    "AT",
    "AT+CFUN=1,1",
    "AT+EMETAREBOOT=1",
)

_SAMSUNG_VIDS = frozenset({0x04E8})
_MTK_META_VIDS = frozenset({0x0E8D, 0x2B4C})


@dataclass
class ServiceToolResult:
    ok: bool
    summary: str
    lines: list[str] = field(default_factory=list)
    port: str | None = None


def _list_serial_ports():
    try:
        from serial.tools import list_ports
    except ImportError as exc:
        raise RuntimeError("pyserial is not installed") from exc
    return list(list_ports.comports())


def _open_serial(port: str, baudrate: int = 115200, timeout: float = 2.0):
    try:
        import serial
    except ImportError as exc:
        raise RuntimeError("pyserial is not installed") from exc
    return serial.Serial(port=port, baudrate=baudrate, timeout=timeout, write_timeout=timeout)


def find_samsung_modem_port(list_ports_fn: Callable | None = None) -> str | None:
    """Find the active Samsung Mobile USB Modem COM port (VID 0x04E8)."""
    ports = (list_ports_fn or _list_serial_ports)()
    for port in ports:
        desc = f"{getattr(port, 'description', '') or ''} {getattr(port, 'manufacturer', '') or ''}".lower()
        vid = getattr(port, "vid", None)
        if vid in _SAMSUNG_VIDS or ("samsung" in desc and ("modem" in desc or "usb" in desc)):
            return port.device
    return None


def find_mtk_meta_port(list_ports_fn: Callable | None = None) -> str | None:
    """Find the active MediaTek / Infinix / Tecno Meta VCOM COM port."""
    ports = (list_ports_fn or _list_serial_ports)()
    for port in ports:
        desc = f"{getattr(port, 'description', '') or ''} {getattr(port, 'manufacturer', '') or ''}".lower()
        vid = getattr(port, "vid", None)
        if vid in _MTK_META_VIDS or any(
            tok in desc for tok in ("mediatek", "preloader", "vcom", "meta", "infinix", "tecno", "cdc")
        ):
            return port.device
    return None


def _send_at(ser, cmd: str, wait_s: float = 0.25) -> str:
    ser.write((cmd + "\r\n").encode("ascii", errors="ignore"))
    ser.flush()
    if wait_s > 0:
        time.sleep(wait_s)
    raw = ser.read(1024)
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace").strip()
    return str(raw).strip()


def samsung_testmode_enable_adb(
    on_line: Callable[[str], None] = lambda _s: None,
    port: str | None = None,
    list_ports_fn: Callable | None = None,
    open_serial_fn: Callable | None = None,
    wait_s: float = 0.25,
) -> ServiceToolResult:
    """Enable ADB on Samsung devices in *#0*# Test Mode via Modem AT commands."""
    lines: list[str] = []

    def emit(msg: str) -> None:
        lines.append(msg)
        on_line(msg)

    try:
        target_port = port or find_samsung_modem_port(list_ports_fn)
    except Exception as exc:
        err = f"تعذّر فحص منافذ COM: {exc}"
        emit(err)
        return ServiceToolResult(False, err, lines)

    if not target_port:
        err = (
            "لم يُعثر على منفذ Samsung Modem. تأكد من إدخال *#0*# في مكالمة الطوارئ "
            "وتثبيت تعريف Samsung Mobile USB."
        )
        emit(err)
        return ServiceToolResult(False, err, lines)

    emit(f"تم اكتشاف منفذ سامسونج: {target_port}")
    opener = open_serial_fn or _open_serial
    responded = False
    try:
        with opener(target_port, 115200, 2.0) as ser:
            for cmd in SAMSUNG_TESTMODE_AT_COMMANDS:
                resp = _send_at(ser, cmd, wait_s=wait_s)
                if resp:
                    responded = True
                emit(f">>> {cmd}  |  <<< {resp or '(no reply)'}")
    except Exception as exc:
        err = f"فشل الاتصال بمنفذ {target_port}: {exc}"
        emit(err)
        return ServiceToolResult(False, err, lines, port=target_port)

    if not responded:
        err = f"المنفذ {target_port} لم يستجب لأوامر AT. تأكد أن شاشة الاختبار *#0*# مفتوحة."
        emit(err)
        return ServiceToolResult(False, err, lines, port=target_port)

    ok_msg = (
        "✔ تم إرسال أوامر تفعيل ADB بنجاح. وافق على رسالة «السماح بتصحيح USB» على شاشة الهاتف "
        "ثم اضغط «تخطي FRP (ADB)»."
    )
    emit(ok_msg)
    return ServiceToolResult(True, ok_msg, lines, port=target_port)


def mtk_meta_enable_adb(
    on_line: Callable[[str], None] = lambda _s: None,
    port: str | None = None,
    list_ports_fn: Callable | None = None,
    open_serial_fn: Callable | None = None,
    wait_s: float = 0.25,
) -> ServiceToolResult:
    """Enable ADB on MediaTek / Infinix / Tecno devices connected in Meta Mode."""
    lines: list[str] = []

    def emit(msg: str) -> None:
        lines.append(msg)
        on_line(msg)

    try:
        target_port = port or find_mtk_meta_port(list_ports_fn)
    except Exception as exc:
        err = f"تعذّر فحص منافذ MediaTek Meta: {exc}"
        emit(err)
        return ServiceToolResult(False, err, lines)

    if not target_port:
        err = (
            "لم يُعثر على منفذ MediaTek / Infinix Meta VCOM. أدخل الهاتف في وضع Meta Mode "
            "وتأكد من تعريف MediaTek USB VCOM."
        )
        emit(err)
        return ServiceToolResult(False, err, lines)

    emit(f"تم اكتشاف منفذ MediaTek Meta: {target_port}")
    opener = open_serial_fn or _open_serial
    responded = False
    try:
        with opener(target_port, 115200, 2.0) as ser:
            for cmd in MTK_META_ADB_COMMANDS:
                resp = _send_at(ser, cmd, wait_s=wait_s)
                if resp:
                    responded = True
                emit(f">>> {cmd}  |  <<< {resp or '(no reply)'}")
    except Exception as exc:
        err = f"فشل الاتصال بمنفذ {target_port}: {exc}"
        emit(err)
        return ServiceToolResult(False, err, lines, port=target_port)

    if not responded:
        err = f"المنفذ {target_port} لم يستجب لأوامر Meta AT. أعد إدخال الهاتف في وضع Meta Mode."
        emit(err)
        return ServiceToolResult(False, err, lines, port=target_port)

    ok_msg = (
        "✔ تم إرسال أوامر تفعيل ADB عبر وضع Meta Mode بنجاح. أعد تشغيل الهاتف ثم وافق على "
        "تصحيح USB لتنفيذ تخطي FRP."
    )
    emit(ok_msg)
    return ServiceToolResult(True, ok_msg, lines, port=target_port)


def _run_mtk_meta_sequence(
    commands: tuple[str, ...],
    success_msg: str,
    on_line: Callable[[str], None] = lambda _s: None,
    port: str | None = None,
    list_ports_fn: Callable | None = None,
    open_serial_fn: Callable | None = None,
    wait_s: float = 0.25,
) -> ServiceToolResult:
    lines: list[str] = []

    def emit(msg: str) -> None:
        lines.append(msg)
        on_line(msg)

    try:
        target_port = port or find_mtk_meta_port(list_ports_fn)
    except Exception as exc:
        err = f"تعذّر فحص منافذ MediaTek Meta: {exc}"
        emit(err)
        return ServiceToolResult(False, err, lines)

    if not target_port:
        err = (
            "لم يُعثر على منفذ MediaTek / Infinix / Tecno Meta VCOM. "
            "أدخل الهاتف في وضع Meta Mode وتأكد من تعريف MediaTek USB VCOM."
        )
        emit(err)
        return ServiceToolResult(False, err, lines)

    emit(f"تم اكتشاف منفذ Meta Mode: {target_port}")
    opener = open_serial_fn or _open_serial
    responded = False
    try:
        with opener(target_port, 115200, 2.0) as ser:
            for cmd in commands:
                resp = _send_at(ser, cmd, wait_s=wait_s)
                if resp:
                    responded = True
                emit(f">>> {cmd}  |  <<< {resp or '(no reply)'}")
    except Exception as exc:
        err = f"فشل الاتصال بمنفذ {target_port}: {exc}"
        emit(err)
        return ServiceToolResult(False, err, lines, port=target_port)

    if not responded:
        err = f"المنفذ {target_port} لم يستجب لأوامر Meta AT. أعد إدخال الهاتف في وضع Meta Mode."
        emit(err)
        return ServiceToolResult(False, err, lines, port=target_port)

    emit(success_msg)
    return ServiceToolResult(True, success_msg, lines, port=target_port)


def mtk_meta_read_info(
    on_line: Callable[[str], None] = lambda _s: None,
    port: str | None = None,
    list_ports_fn: Callable | None = None,
    open_serial_fn: Callable | None = None,
    wait_s: float = 0.25,
) -> ServiceToolResult:
    """Read device model and firmware version over MediaTek Meta VCOM AT."""
    return _run_mtk_meta_sequence(
        MTK_META_INFO_COMMANDS,
        "✔ تمت قراءة معلومات الجهاز في وضع Meta Mode بنجاح.",
        on_line, port, list_ports_fn, open_serial_fn, wait_s,
    )


def mtk_meta_factory_reset(
    on_line: Callable[[str], None] = lambda _s: None,
    port: str | None = None,
    list_ports_fn: Callable | None = None,
    open_serial_fn: Callable | None = None,
    wait_s: float = 0.25,
) -> ServiceToolResult:
    """Perform factory reset over MediaTek / Infinix / Tecno / Itel Meta Mode."""
    return _run_mtk_meta_sequence(
        MTK_META_FACTORY_RESET_COMMANDS,
        "✔ تم إرسال أمر ضبط المصنع (Factory Reset) في وضع Meta Mode بنجاح.",
        on_line, port, list_ports_fn, open_serial_fn, wait_s,
    )


def mtk_meta_reboot_normal(
    on_line: Callable[[str], None] = lambda _s: None,
    port: str | None = None,
    list_ports_fn: Callable | None = None,
    open_serial_fn: Callable | None = None,
    wait_s: float = 0.25,
) -> ServiceToolResult:
    """Exit Meta Mode and reboot the phone into normal Android OS."""
    return _run_mtk_meta_sequence(
        MTK_META_REBOOT_COMMANDS,
        "✔ تم الخروج من وضع Meta Mode وإعادة تشغيل الهاتف بنجاح.",
        on_line, port, list_ports_fn, open_serial_fn, wait_s,
    )


def build_mtp_open_session_packet(session_id: int = 1, tx_id: int = 0) -> bytes:
    """Build standard USB MTP/PTP OpenSession (0x1002) command container."""
    return struct.pack("<IHHI I", 16, 1, 0x1002, tx_id, session_id)


def build_mtp_browser_url_payload(url: str) -> bytes:
    """Build an MTP Data Container carrying an HTTPS URL (UTF-16-LE null-terminated)."""
    clean = url.strip()
    encoded = (clean + "\x00").encode("utf-16-le")
    body = struct.pack("<B", len(clean) + 1) + encoded
    # Standard 12-byte MTP Data Container header (type=2 Data, code=0x100C SendObjectInfo, tx_id=1)
    return struct.pack("<IHHI", 12 + len(body), 2, 0x100C, 1) + body


def open_youtube_or_chrome(
    url: str = YOUTUBE_URL,
    adb_engine: AdbEngine | None = None,
    on_line: Callable[[str], None] = lambda _s: None,
    mtp_send_fn: Callable[[str], bool] | None = None,
) -> ServiceToolResult:
    """Open YouTube or Chrome on the connected phone via ADB (if active) or USB MTP."""
    lines: list[str] = []

    def emit(msg: str) -> None:
        lines.append(msg)
        on_line(msg)

    target_url = url if url in (YOUTUBE_URL, CHROME_URL) else YOUTUBE_URL
    label = "YouTube" if target_url == YOUTUBE_URL else "Chrome"

    # 1. If ADB is authorized, launch directly via am start VIEW
    if adb_engine is not None:
        try:
            if adb_engine.status() == "device":
                emit(f"جارٍ فتح {label} عبر ADB ({target_url})…")
                task = AdbTask(
                    f"Open {label}",
                    target_url,
                    (("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", target_url),),
                )
                res = adb_engine.run_task(task, emit)
                if res.ok:
                    msg = f"✔ تم فتح {label} على الهاتف عبر ADB."
                    emit(msg)
                    return ServiceToolResult(True, msg, lines)
        except Exception as exc:
            emit(f"تنبيه ADB: {exc}")

    # 2. MTP USB path (when USB debugging is off)
    sender = mtp_send_fn or _send_mtp_url_usb
    try:
        emit(f"جارٍ إرسال رابط {label} عبر وضع MTP ({target_url})…")
        sent = sender(target_url)
    except Exception as exc:
        err = f"تعذّر فتح {label} عبر MTP: {exc}"
        emit(err)
        return ServiceToolResult(False, err, lines)

    if not sent:
        err = (
            f"لم يُعثر على هاتف في وضع MTP أو ADB لفتح {label}. "
            "صِل الهاتف بوضع نقل الملفات (MTP) أو فعّل تصحيح USB."
        )
        emit(err)
        return ServiceToolResult(False, err, lines)

    msg = f"✔ تم إرسال أمر فتح {label} عبر MTP بنجاح. اضغط «عرض / View» على شاشة الهاتف."
    emit(msg)
    return ServiceToolResult(True, msg, lines)


def _send_mtp_url_usb(url: str) -> bool:
    """Attempt to send MTP OpenSession + URL object trigger over pyusb MTP bulk endpoints."""
    try:
        import usb.core
        import usb.util
    except ImportError as exc:
        raise RuntimeError("pyusb is not installed") from exc

    backend = None
    try:
        import libusb_package
        backend = libusb_package.get_libusb1_backend()
    except Exception:
        backend = None

    for dev in usb.core.find(find_all=True, backend=backend):
        try:
            cfg = dev.get_active_configuration()
        except Exception:
            continue
        for intf in cfg:
            # Standard Still Image / MTP interface (0x06/0x01/0x01)
            if (intf.bInterfaceClass, intf.bInterfaceSubClass) != (0x06, 0x01):
                continue
            ep_out = usb.util.find_descriptor(
                intf,
                custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress)
                == usb.util.ENDPOINT_OUT
                and usb.util.endpoint_type(e.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK,
            )
            if ep_out is None:
                continue
            ep_out.write(build_mtp_open_session_packet(1, 0), timeout=3000)
            ep_out.write(build_mtp_browser_url_payload(url), timeout=3000)
            return True
    return False


def reset_frp_google_adb(
    adb_engine: AdbEngine | None,
    on_line: Callable[[str], None] = lambda _s: None,
) -> ServiceToolResult:
    """Run the full Google FRP / setup-wizard reset sequence over authorized ADB."""
    lines: list[str] = []

    def emit(msg: str) -> None:
        lines.append(msg)
        on_line(msg)

    if adb_engine is None:
        err = "محرك ADB غير متوفر."
        emit(err)
        return ServiceToolResult(False, err, lines)
    task = AdbTask("Reset FRP Google", "ADB FRP Reset", FRP_RESET_COMMANDS, timeout=30)
    res = adb_engine.run_task(task, emit)
    if res.ok:
        msg = "✔ تم تخطي قفل FRP Google وفتح الشاشة الرئيسية بنجاح."
        emit(msg)
        return ServiceToolResult(True, msg, lines)
    err = f"✖ فشل تخطي FRP عبر ADB: {res.error or res.status or 'error'}"
    emit(err)
    return ServiceToolResult(False, err, lines)
