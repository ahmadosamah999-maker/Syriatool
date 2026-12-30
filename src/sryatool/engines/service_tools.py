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


def _send_mtp_url_windows_wpd(
    url: str,
    emit: Callable[[str], None] = lambda _s: None,
) -> tuple[bool, str]:
    """Send MTP Browser URL through Windows native WPD (PortableDeviceApi) COM.

    Works directly over the active Windows MTP driver without needing WinUSB/UsbDk.
    Returns ``(ok, detail)`` where detail is device name or ``rejected:<name>`` or ``none``.
    """
    import subprocess
    import sys

    if sys.platform != "win32":
        return False, "not_win32"

    safe_url = url.replace("'", "").replace('"', "").strip()
    ps_script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$wpd = @(Get-PnpDevice -PresentOnly -Class 'WPD' -Status 'OK' | Where-Object { $_.InstanceId -like 'USB\VID_*' })
if ($wpd.Count -eq 0) {
    Write-Output 'WPD_NONE'
    exit 0
}
$devName = [string]$wpd[0].FriendlyName
$code = @"
using System;
using System.Runtime.InteropServices;
using System.Text;

public static class WpdMtpPush {
    [ComImport, Guid("a1567595-4c2f-4574-a6fa-ecef917b9a40"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPortableDeviceManager {
        void GetDevices([In, Out, MarshalAs(UnmanagedType.LPArray, ArraySubType = UnmanagedType.LPWStr)] string[] ids, ref uint count);
        void RefreshDeviceList();
    }
    [ComImport, Guid("0af10cec-2ecd-4b92-9581-34f6ae0637f3")]
    class PortableDeviceManager {}

    [ComImport, Guid("625e2df8-6392-4cf0-9ad1-3cfa5f17775c"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPortableDevice {
        void Open([MarshalAs(UnmanagedType.LPWStr)] string deviceId, IPortableDeviceValues clientInfo);
        void SendCommand(uint flags, IPortableDeviceValues parameters, out IPortableDeviceValues results);
    }
    [ComImport, Guid("f7c0039a-4762-488a-b4b3-760ef9a1ba9b")]
    class PortableDevice {}

    [ComImport, Guid("6848f6f2-3155-4f86-b6f5-263eeeab3143"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPortableDeviceValues {
        void GetCount(ref uint count);
        void GetAt(uint index, ref PropertyKey key, IntPtr value);
        void SetValue(ref PropertyKey key, IntPtr value);
        void GetValue(ref PropertyKey key, IntPtr value);
        void SetStringValue(ref PropertyKey key, [MarshalAs(UnmanagedType.LPWStr)] string val);
        void GetStringValue(ref PropertyKey key, [MarshalAs(UnmanagedType.LPWStr)] out string val);
        void SetUnsignedIntegerValue(ref PropertyKey key, uint val);
        void GetUnsignedIntegerValue(ref PropertyKey key, out uint val);
        void SetSignedIntegerValue(ref PropertyKey key, int val);
        void GetSignedIntegerValue(ref PropertyKey key, out int val);
        void SetUnsignedLargeIntegerValue(ref PropertyKey key, ulong val);
        void GetUnsignedLargeIntegerValue(ref PropertyKey key, out ulong val);
        void SetSignedLargeIntegerValue(ref PropertyKey key, long val);
        void GetSignedLargeIntegerValue(ref PropertyKey key, out long val);
        void SetFloatValue(ref PropertyKey key, float val);
        void GetFloatValue(ref PropertyKey key, out float val);
        void SetErrorValue(ref PropertyKey key, int val);
        void GetErrorValue(ref PropertyKey key, out int val);
        void SetKeyValue(ref PropertyKey key, ref PropertyKey val);
        void GetKeyValue(ref PropertyKey key, out PropertyKey val);
        void SetBoolValue(ref PropertyKey key, int val);
        void GetBoolValue(ref PropertyKey key, out int val);
        void SetIUnknownValue(ref PropertyKey key, [MarshalAs(UnmanagedType.IUnknown)] object val);
        void GetIUnknownValue(ref PropertyKey key, [MarshalAs(UnmanagedType.IUnknown)] out object val);
        void SetGuidValue(ref PropertyKey key, ref Guid val);
        void GetGuidValue(ref PropertyKey key, out Guid val);
        void SetBufferValue(ref PropertyKey key, [MarshalAs(UnmanagedType.LPArray)] byte[] val, uint cb);
    }
    [ComImport, Guid("0c15d503-d017-47ce-9016-7b3f978721cc")]
    class PortableDeviceValues {}

    [StructLayout(LayoutKind.Sequential)]
    public struct PropertyKey { public Guid fmtid; public uint pid; }

    public static string TryPushUrl(string url) {
        var mgr = (IPortableDeviceManager)new PortableDeviceManager();
        uint count = 0;
        mgr.GetDevices(null, ref count);
        if (count == 0) return "NO_WPD_COM";
        var ids = new string[count];
        mgr.GetDevices(ids, ref count);
        var dev = (IPortableDevice)new PortableDevice();
        var clientInfo = (IPortableDeviceValues)new PortableDeviceValues();
        dev.Open(ids[0], clientInfo);

        // Standard WPD_COMMAND_MTP_EXT_EXECUTE_COMMAND_WITH_DATA_TO_WRITE
        var cmdParams = (IPortableDeviceValues)new PortableDeviceValues();
        var catKey = new PropertyKey { fmtid = new Guid("2d8a6512-a74c-448e-ba8a-f4ac07c49399"), pid = 2 };
        var idKey  = new PropertyKey { fmtid = new Guid("2d8a6512-a74c-448e-ba8a-f4ac07c49399"), pid = 3 };
        var mtpCat = new Guid("4d545058-1a2e-4106-a357-771e0819fc56");
        cmdParams.SetGuidValue(ref catKey, ref mtpCat);
        cmdParams.SetUnsignedIntegerValue(ref idKey, 13);

        var opKey = new PropertyKey { fmtid = new Guid("4d545058-1a2e-4106-a357-771e0819fc56"), pid = 1001 };
        var dataKey = new PropertyKey { fmtid = new Guid("4d545058-1a2e-4106-a357-771e0819fc56"), pid = 1004 };
        byte[] payload = Encoding.Unicode.GetBytes(url + "\0");
        cmdParams.SetUnsignedIntegerValue(ref opKey, 0x9805);
        cmdParams.SetBufferValue(ref dataKey, payload, (uint)payload.Length);

        IPortableDeviceValues res;
        dev.SendCommand(0, cmdParams, out res);
        int hr = 0;
        var resKey = new PropertyKey { fmtid = new Guid("2d8a6512-a74c-448e-ba8a-f4ac07c49399"), pid = 5 };
        try { res.GetErrorValue(ref resKey, out hr); } catch { hr = -1; }
        return hr >= 0 ? "OK" : ("REJECTED:" + hr.ToString("X"));
    }
}
"@
Add-Type -TypeDefinition $code -Language CSharp | Out-Null
$status = [WpdMtpPush]::TryPushUrl('__URL__')
Write-Output ("WPD_DEV=" + $devName)
Write-Output ("WPD_STATUS=" + $status)
""".replace("__URL__", safe_url)

    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as exc:
        return False, f"error:{exc}"

    out = (proc.stdout or "").strip()
    if "WPD_NONE" in out:
        return False, "none"
    dev_name = ""
    status = ""
    for line in out.splitlines():
        if line.startswith("WPD_DEV="):
            dev_name = line.partition("=")[2].strip()
        elif line.startswith("WPD_STATUS="):
            status = line.partition("=")[2].strip()
    if dev_name:
        emit(f"تم اكتشاف هاتف بوضع MTP (Windows WPD): {dev_name}")
    if status == "OK":
        return True, dev_name or "MTP"
    if dev_name:
        return False, f"rejected:{dev_name}"
    return False, "none"


def open_youtube_or_chrome(
    url: str = YOUTUBE_URL,
    adb_engine: AdbEngine | None = None,
    on_line: Callable[[str], None] = lambda _s: None,
    mtp_send_fn: Callable[[str], bool] | None = None,
    wpd_send_fn: Callable[[str, Callable[[str], None]], tuple[bool, str]] | None = None,
) -> ServiceToolResult:
    """Open YouTube or Chrome via ADB (if active), Windows WPD MTP, or pyusb MTP."""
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
                emit(f"جارٍ فتح {label} عبر ADB…")
                task = AdbTask(
                    f"Open {label}",
                    target_url,
                    (("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", target_url),),
                )
                res = adb_engine.run_task(task, emit)
                if res.ok:
                    msg = f"✔ تم فتح {label} على الهاتف عبر ADB بنجاح."
                    emit(msg)
                    return ServiceToolResult(True, msg, lines)
        except Exception as exc:
            emit(f"تنبيه ADB: {exc}")

    # 2. Windows Native WPD MTP path (works without replacing Windows MTP driver!)
    rejected_device = ""
    wpd_fn = wpd_send_fn or _send_mtp_url_windows_wpd
    if mtp_send_fn is None or wpd_send_fn is not None:
        try:
            emit(f"جارٍ فحص الهاتف في وضع MTP (WPD) لفتح {label}…")
            wpd_ok, detail = wpd_fn(target_url, emit)
            if wpd_ok:
                msg = f"✔ تم إرسال رابط {label} عبر MTP ({detail}). اضغط «عرض / View» على شاشة الهاتف."
                emit(msg)
                return ServiceToolResult(True, msg, lines)
            if detail.startswith("rejected:"):
                rejected_device = detail.partition(":")[2]
        except Exception as exc:
            emit(f"تنبيه WPD: {exc}")

    # 3. Raw USB MTP fallback (libusb / UsbDk)
    sender = mtp_send_fn or _send_mtp_url_usb
    try:
        sent = sender(target_url)
    except Exception:
        sent = False

    if sent:
        msg = f"✔ تم إرسال أمر فتح {label} عبر MTP بنجاح. اضغط «عرض / View» على شاشة الهاتف."
        emit(msg)
        return ServiceToolResult(True, msg, lines)

    if rejected_device:
        err = (
            f"✖ الهاتف ({rejected_device}) متصل بوضع MTP لكن حماية النظام ترفض فتح المتصفح عبر MTP. "
            "لأجهزة سامسونج استخدم «تفعيل ADB (*#0*#)»، ولأجهزة Infinix/Tecno/Itel استخدم وضع SPD أو MTK / Meta Mode."
        )
        emit(err)
        return ServiceToolResult(False, err, lines)

    err = (
        f"✖ لم يُعثر على هاتف في وضع MTP أو ADB لفتح {label}. "
        "صِل الهاتف بوضع نقل الملفات (MTP) أو فعّل تصحيح USB."
    )
    emit(err)
    return ServiceToolResult(False, err, lines)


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
