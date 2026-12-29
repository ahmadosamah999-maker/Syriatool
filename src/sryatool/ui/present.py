"""UI decisions and texts that need no Qt, so they are unit-testable."""

import os
import re
import time
from datetime import datetime

from sryatool.core.types import DeviceInfo, DeviceMode, Partition
from sryatool.detect.monitor import Connected, Disconnected, Event
from sryatool.scatter.parser import is_protected
from sryatool.ui.problems import explain
from sryatool.ui.strings import tr

MTK_MODES = (DeviceMode.MTK_BROM, DeviceMode.MTK_PRELOADER)
SERIAL_MODES = (DeviceMode.MTK_BROM, DeviceMode.MTK_PRELOADER,
                DeviceMode.SPD_DOWNLOAD, DeviceMode.QUALCOMM_EDL,
                DeviceMode.SAMSUNG_DOWNLOAD)
# Audio, HID, printer, storage, hub, smart card, video, wireless: never a phone
# we serve unless its ids or another interface say so.
_PERIPHERAL_CLASSES = frozenset({0x01, 0x03, 0x07, 0x08, 0x09, 0x0B, 0x0E, 0xE0})


def mode_text(mode: DeviceMode) -> str:
    if mode is DeviceMode.UNKNOWN:
        return tr("unrecognized_mode")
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
        if mode is DeviceMode.MTP:
            return changed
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
    if mode is DeviceMode.MTP:
        return getattr(engines, "mtp", None)
    return None


def _driver_problem(device, name: str) -> str:
    """The missing driver, and which one to install."""
    fix = {"04E8": "samsung", "0E8D": "mtk", "1782": "spd"}.get(device.ids[:4], "other")
    return (f"{tr('driver_missing')}: {name} (USB {device.ids})\n"
            f"{tr(f'fix_driver_{fix}')}")


def driver_lines(devices) -> list[tuple[bool, str]]:
    """(working, text) for each driver of a phone that was just connected."""
    lines = []
    for device in devices:
        name = device.name or device.kind or device.ids
        if device.working:
            text = f"{tr('driver')}: {name} — {device.provider} {device.version}"
            line = (True, text.rstrip(" —"))
        else:
            line = (False, _driver_problem(device, name))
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
            lines.append((False, _driver_problem(device, name)))
    return lines


def info_lines(info: DeviceInfo, seen: DeviceMode | None = None) -> list[str]:
    """The lines to show for ``info``; only fields its mode can expose.

    ``seen`` is the mode in which USB shows the phone. It tells a phone with USB
    debugging off, or without a driver, from no phone at all.
    """
    status = info.extra.get("status")
    if status:
        if status == "none" and seen in (DeviceMode.MTP, DeviceMode.UNKNOWN):
            status = "adb_off"
        elif status == "none" and seen is DeviceMode.ADB:
            status = "adb_driver"
        if status == "error":
            return [explain(str(info.extra.get("error") or ""))]
        return [tr(f"status_{status}")]
    seconds = info.extra.get("seconds")
    ending = [] if seconds is None else [
        f"{tr('read_time')}: {int(seconds) // 60:02}:{int(seconds) % 60:02}"]
    return [_read_title(info.mode), *_fields(info), *ending]


def _read_title(mode: DeviceMode) -> str:
    kind = {DeviceMode.ADB: "ADB", DeviceMode.MTP: "MTP",
            DeviceMode.SPD_DOWNLOAD: "SPD"}.get(mode, "MTK")
    return f"{tr('read_title')} [{kind}]"


def _fields(info: DeviceInfo) -> list[str]:
    if info.mode is DeviceMode.ADB:
        return _adb_fields(info)
    if info.mode is DeviceMode.MTP:
        fields = [("brand", info.brand), ("model", info.model), ("usb", info.extra.get("usb"))]
        return [f"{tr(key)}: {value or '—'}" for key, value in fields]
    if info.mode is DeviceMode.SPD_DOWNLOAD:
        fields = [("storage", info.storage), *(
            (f"spd_{key}", info.extra.get(key))
            for key in ("boot_rom", "slot", "part_count", "part_names"))]
        return [f"{tr(key)}: {value}" for key, value in fields if value]
    lines = [f"{tr('chipset')}: {info.chipset or '—'}",
             f"{tr('storage')}: {info.storage or '—'}"]
    labels = {key: tr(key) for key in ("hwcode", "loader_files", "loader_error")}
    return lines + [f"{labels.get(key, key)}: {value}"
                    for key, value in info.extra.items() if key != "seconds"]


def _adb_fields(info: DeviceInfo) -> list[str]:
    """The usual details always; the others only if this phone gave them."""
    more = dict(info.extra.get("details") or {})
    if more.get("uptime"):
        minutes = int(more["uptime"]) // 60
        days, hours = minutes // 1440, minutes // 60 % 24
        more["uptime"] = f"{days}d {hours:02}:{minutes % 60:02}"
    if more.get("root") == "no":
        more["root"] = tr("root_none")
    for name in ("hardware", "platform"):  # "mt6765" is written MT6765 elsewhere
        if re.fullmatch(r"mt\d+\w*", more.get(name) or ""):
            more[name] = more[name].upper()
    usual = {
        "brand": info.brand, "model": info.model,
        "android_version": info.android_version, "build": info.build,
        "security_patch": info.security_patch,
        "battery": None if info.battery is None else f"{info.battery}%",
        "imei": info.imei}
    order = ("brand", "model", "product", "board", "hardware", "platform", "soc_maker",
             "soc_model", "cpu", "serial", "imei", "imei2", "wifi_mac", "bt_mac",
             "android_version", "sdk", "security_patch", "firmware", "build", "csc",
             "timezone", "battery", "uptime", "kernel", "selinux", "crypto",
             "bootloader", "root", "frp")
    return [f"{tr(key)}: {usual.get(key) or more.get(key) or '—'}"
            for key in order if key in usual or more.get(key)]


def phone_label(phone) -> str:
    """An AdbDevice as the technician picks it: SM-A125F[a12nnxx]:SERIAL."""
    name = f"{phone.model}[{phone.product}]:{phone.serial}" if phone.model else phone.serial
    if phone.ready:
        return name
    known = phone.state in ("unauthorized", "offline")
    return f"{name} — {tr(f'state_{phone.state}') if known else phone.state}"


def port_labels(devices) -> list[str]:
    """The COM ports for the port box, a MediaTek or SPD phone first."""
    ports = [d for d in devices if d.kind == "Ports" or not (d.kind or d.working)]
    ports.sort(key=lambda d: not d.ids.startswith(("0E8D:", "1782:")))
    return [d.name or d.ids if d.working else f"{d.name or d.ids} — {tr('no_driver')}"
            for d in ports]


_COM = re.compile(r"\bCOM(\d+)\b", re.IGNORECASE)
# Names Windows gives a MediaTek/SPD serial port even when its ids are not the
# well-known ones (a vendor VCOM driver, a DA port, the Unisoc diagnostic port).
_FLASH_PORT = re.compile(
    r"mediatek|preloader|\bda\b|vcom|spreadtrum|unisoc|\bsprd\b", re.IGNORECASE)


def com_port(name: str) -> str:
    """The COMn in a Windows port name: 'MediaTek USB Port (COM5)' -> 'COM5'; else ''."""
    match = _COM.search(name or "")
    return f"COM{match.group(1)}" if match else ""


def is_flash_port(device) -> bool:
    """A MediaTek/SPD serial port worth auto-detecting (preloader, BROM, DA, diag)."""
    if device.kind != "Ports":
        return False
    return (device.ids.startswith(("0E8D:", "1782:"))
            or bool(_FLASH_PORT.search(device.name or ""))
            or bool(_FLASH_PORT.search(device.maker or "")))


class PortWatch:
    """Remembers the COM ports seen, to report the flash ports that newly appear.

    The MediaTek preloader port shows for only a few seconds, so the window polls
    often; this keeps a repeat poll from announcing the same port again, while a
    port that comes back after unplugging is announced afresh.
    """

    def __init__(self):
        self._seen: set[tuple[str, str]] = set()

    def new_flash_ports(self, devices) -> list:
        """Flash ports present now that were absent at the previous call."""
        current = {(device.ids, device.name): device for device in devices}
        fresh = [device for key, device in current.items()
                 if key not in self._seen and is_flash_port(device)]
        self._seen = set(current)
        return fresh


def key_lines(info: DeviceInfo) -> list[str]:
    """A short summary for the console: the fields a technician reads first."""
    details = info.extra.get("details") or {}
    if info.mode is DeviceMode.ADB:
        chip = details.get("soc_model") or details.get("hardware") or details.get("platform")
        if chip and re.fullmatch(r"mt\d+\w*", chip):
            chip = chip.upper()
        pairs = [("brand", info.brand), ("chipset", chip),
                 ("android_version", info.android_version),
                 ("serial", details.get("serial")), ("imei", info.imei)]
    elif info.mode is DeviceMode.MTP:
        pairs = [("brand", info.brand), ("usb", info.extra.get("usb"))]
    elif info.mode is DeviceMode.SPD_DOWNLOAD:
        pairs = [("storage", info.storage), ("spd_boot_rom", info.extra.get("boot_rom"))]
    else:
        pairs = [("chipset", info.chipset), ("storage", info.storage)]
    return [f"{tr(key)}: {value}" for key, value in pairs if value]


def device_report(lines: list[str], now: datetime) -> str:
    """The shown details as a text to copy, print or keep with the repair."""
    return "\n".join([f"Syriatool — {tr('device_info')}", f"{now:%Y-%m-%d %H:%M}",
                      "", *lines, ""])


def report_file_name(info: DeviceInfo, now: datetime) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", info.model or info.chipset or "")
    return f"Syriatool-{name.strip('-.') or 'device'}-{now:%Y%m%d-%H%M}.txt"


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
    return "" if getattr(engine, "writing_enabled", True) else tr("writing_locked")


def lock_mark(text: str, locked: bool) -> str:
    """A name with a lock on it: the operation is there, but not open yet."""
    return f"{text} 🔒" if locked else text


def is_selectable(partition: Partition) -> bool:
    """Whether the technician may tick this partition for flashing."""
    return (partition.is_download and bool(partition.file_name)
            and not is_protected(partition.name))


def is_backup_default(name: str) -> bool:
    """Tick all but the customer's own data: huge, private and usually encrypted."""
    return name.lower() not in ("userdata", "cache")


def size_text(size: int) -> str:
    if size >= 1024 ** 3:
        return f"{size / 1024 ** 3:.1f} GB"
    if size >= 1024 ** 2:
        return f"{size / 1024 ** 2:.1f} MB"
    return f"{-(-size // 1024)} KB"


def backup_result_lines(result) -> list[str]:
    """Outcome, then how many partitions were saved and where."""
    lines = [tr("backup_ok") if result.ok
             else f"{tr('backup_error')}: {explain(result.error)}"]
    if result.saved:
        lines.append(f"{tr('backup_count')}: {len(result.saved)} — "
                     f"{os.path.dirname(result.saved[0])}")
    return lines


def task_result_text(result) -> str:
    """One line for a finished adb task."""
    if result.ok:
        return tr("task_ok")
    reason = tr(f"status_{result.status}") if result.status else explain(result.error)
    return f"{tr('task_failed')}: {reason}"


def wipe_result_lines(result) -> list[str]:
    """Outcome, then what was erased and what the phone does not have."""
    lines = [tr("wipe_ok") if result.ok else f"{tr('wipe_failed')}: {explain(result.error)}"]
    if result.erased:
        lines.append(f"{tr('wipe_erased')}: {', '.join(result.erased)}")
    if result.skipped:
        lines.append(f"{tr('wipe_skipped')}: {', '.join(result.skipped)}")
    return lines


def result_lines(result) -> list[str]:
    """Outcome, then what was written and what was skipped."""
    lines = [tr("flash_ok") if result.ok
             else f"{tr('flash_failed')}: {explain(result.error)}"]
    if result.written:
        lines.append(f"{tr('flash_written')}: {', '.join(result.written)}")
    if result.skipped:
        lines.append(f"{tr('flash_skipped')}: {', '.join(result.skipped)}")
    return lines
