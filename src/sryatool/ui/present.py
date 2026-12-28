"""UI decisions and texts that need no Qt, so they are unit-testable."""

from sryatool.core.types import DeviceInfo, DeviceMode, Partition
from sryatool.detect.monitor import Connected, Event
from sryatool.scatter.parser import is_protected
from sryatool.ui.strings import tr

MTK_MODES = (DeviceMode.MTK_BROM, DeviceMode.MTK_PRELOADER)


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


class DevicePresence:
    """The mode to show, given every connect and disconnect seen so far."""

    def __init__(self):
        self._devices: dict[tuple[int, int], DeviceMode] = {}

    def update(self, event: Event) -> None:
        key = (event.vid, event.pid)
        if isinstance(event, Connected):
            self._devices[key] = event.mode
        else:
            self._devices.pop(key, None)

    @property
    def mode(self) -> DeviceMode | None:
        """A recognized mode wins over UNKNOWN; None if nothing is present."""
        known = [m for m in self._devices.values() if m is not DeviceMode.UNKNOWN]
        if known:
            return known[-1]
        return DeviceMode.UNKNOWN if self._devices else None


def engine_for(mode: DeviceMode | None, engines):
    """The engine that can read a device in ``mode``, or None.

    USB ids don't identify ADB phones yet, so an unknown or absent mode asks
    adb, which only reads.
    """
    if mode in MTK_MODES:
        return engines.mtk
    if mode in (None, DeviceMode.UNKNOWN, DeviceMode.ADB):
        return engines.adb
    return None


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
    lines = [f"{tr('chipset')}: {info.chipset or '—'}",
             f"{tr('storage')}: {info.storage or '—'}"]
    return lines + [f"{key}: {value}" for key, value in info.extra.items()]


def is_selectable(partition: Partition, dead_boot: bool) -> bool:
    """Whether the technician may tick this partition for flashing."""
    if not partition.is_download or not partition.file_name:
        return False
    return dead_boot or not is_protected(partition.name)


def is_default_selected(partition: Partition) -> bool:
    """What "select all" ticks: never a protected partition."""
    return is_selectable(partition, dead_boot=False)


def without_startup_noise(events: list[Event]) -> list[Event]:
    """Drop unrecognized devices found by the first poll: mice, hubs and so on."""
    return [e for e in events
            if not (isinstance(e, Connected) and e.mode is DeviceMode.UNKNOWN)]
