"""Turn successive USB snapshots into connect and disconnect events."""

from collections.abc import Callable
from dataclasses import dataclass

from sryatool.core.types import DeviceMode
from sryatool.detect.usb_ids import identify_mode


@dataclass(frozen=True)
class Connected:
    """A device appeared, or a present one changed mode.

    ``mode`` is UNKNOWN if neither its ids nor its interfaces are recognized.
    """

    mode: DeviceMode
    vid: int
    pid: int
    usb_class: int | None = None
    interfaces: tuple[tuple[int, int, int], ...] = ()


@dataclass(frozen=True)
class Disconnected:
    """A previously seen device is gone."""

    vid: int
    pid: int


Event = Connected | Disconnected


class UsbMonitor:
    """Diff the devices returned by ``enumerate_fn`` between polls.

    ``enumerate_fn`` returns ``(vid, pid, usb_class)`` tuples, optionally with a
    fourth item: the ``(class, subclass, protocol)`` of each interface. The real
    pyusb/libusb backend is supplied by the app at wiring time. Devices are
    keyed by ``(vid, pid)``, so two identical devices count as one.
    """

    def __init__(
        self,
        enumerate_fn: Callable[[], list[tuple]],
        identify: Callable[..., DeviceMode] = identify_mode,
    ) -> None:
        self._enumerate = enumerate_fn
        self._identify = identify
        self._present: dict[tuple[int, int], DeviceMode] = {}

    def poll(self) -> list[Event]:
        """Return the changes since the last poll, disconnections first.

        A present device is reported as Connected again if its interfaces now
        identify another mode under the same ids. If ``enumerate_fn`` raises,
        the error propagates and the previous snapshot is kept.
        """
        current = {
            (vid, pid): (usb_class, tuple(rest[0]) if rest else ())
            for vid, pid, usb_class, *rest in self._enumerate()
        }
        events: list[Event] = [
            Disconnected(vid, pid)
            for vid, pid in sorted(self._present.keys() - current.keys())
        ]
        present = {}
        for (vid, pid), (usb_class, interfaces) in current.items():
            mode = self._identify(vid, pid, usb_class, interfaces)
            before = self._present.get((vid, pid))
            # No interfaces on a known device means they couldn't be read.
            if before is not None and (mode is before or not interfaces):
                present[(vid, pid)] = before
                continue
            present[(vid, pid)] = mode
            events.append(Connected(mode, vid, pid, usb_class, interfaces))
        self._present = present
        return events
