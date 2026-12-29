"""UI decisions and texts that need no Qt, so they are unit-testable."""

import os
import re
import time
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
        return [f"{tr(key)}: {value or '—'}" for key, value in fields]
    if info.mode is DeviceMode.MTP:
        fields = [("brand", info.brand), ("model", info.model), ("usb", info.extra.get("usb"))]
        return [f"{tr(key)}: {value or '—'}" for key, value in fields]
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
