"""Turn successive USB snapshots into connect and disconnect events."""

from collections.abc import Callable
from dataclasses import dataclass

from sryatool.core.types import DeviceMode
from sryatool.detect.usb_ids import identify_mode


@dataclass(frozen=True)
class Connected:
    """A device appeared; ``mode`` is UNKNOWN if its ids are not listed."""

    mode: DeviceMode
    vid: int
    pid: int


@dataclass(frozen=True)
class Disconnected:
    """A previously seen device is gone."""

    vid: int
    pid: int


Event = Connected | Disconnected


class UsbMonitor:
    """Diff the devices returned by ``enumerate_fn`` between polls.

    ``enumerate_fn`` returns ``(vid, pid, usb_class)`` tuples. The real
    pyusb/libusb backend is supplied by the app at wiring time. Devices are
    keyed by ``(vid, pid)``, so two identical devices count as one.
    """

    def __init__(
        self,
        enumerate_fn: Callable[[], list[tuple[int, int, int | None]]],
        identify: Callable[[int, int, int | None], DeviceMode] = identify_mode,
    ) -> None:
        self._enumerate = enumerate_fn
        self._identify = identify
        self._present: set[tuple[int, int]] = set()

    def poll(self) -> list[Event]:
        """Return the changes since the last poll, disconnections first.

        If ``enumerate_fn`` raises, the error propagates and the previous
        snapshot is kept.
        """
        current = {(vid, pid): usb_class for vid, pid, usb_class in self._enumerate()}
        events: list[Event] = [
            Disconnected(vid, pid)
            for vid, pid in sorted(self._present - current.keys())
        ]
        events += [
            Connected(self._identify(vid, pid, usb_class), vid, pid)
            for (vid, pid), usb_class in current.items()
            if (vid, pid) not in self._present
        ]
        self._present = set(current)
        return events
