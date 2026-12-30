"""Samsung Odin flash flow (pure Python, no Qt).

Turns the proven Samsung engine primitives into one technician flow:
pick the BL/AP/CP/CSC archives -> ``plan_flash`` (EFS-safe; refuses a BIT
downgrade or a bad MD5 and excludes protected partitions) -> report which
partitions would be written and which protected ones are held back.

This object NEVER writes to a phone. Running the Heimdall command is the only
device-write step; it stays behind every gate here: a valid plan, the owner's
confirmation, writing-enabled, a license token, and Heimdall actually present.
Because that last step can only be proven on real hardware, it is deliberately
left to a worker the technician runs on a device, not fabricated blind.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from sryatool.engines.samsung_engine import SamsungFlashPlan, default_heimdall_command

# The four Odin slots a technician provides, in Odin's own order.
SLOTS = ("BL", "AP", "CP", "CSC")


class FlashFlowError(Exception):
    """A step was attempted out of order (e.g. planning with no firmware)."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


@dataclass
class SamsungFlashFlow:
    """Collects Odin files, plans the flash, and tells callers if it is safe
    to write. All device I/O lives in ``engine`` and in the Heimdall step."""

    engine: object  # SamsungEngine, or anything with plan_flash + writing_enabled
    archives: dict[str, str] = field(default_factory=dict)  # slot -> path
    confirmed_ownership: bool = False
    license_token: str = ""
    heimdall_locator: Callable[[str | None], list[str] | None] = default_heimdall_command
    _plan: SamsungFlashPlan | None = field(default=None, repr=False)

    # -- picking files -------------------------------------------------
    def set_archive(self, slot: str, path: str | None) -> None:
        slot = slot.upper()
        if slot not in SLOTS:
            raise FlashFlowError("bad_slot", f"خانة غير معروفة: {slot}")
        if path:
            self.archives[slot] = str(path)
        else:
            self.archives.pop(slot, None)
        self._plan = None  # any file change invalidates a prior plan

    def archive_paths(self) -> list[str]:
        """Chosen archives in Odin order (BL, AP, CP, CSC)."""
        return [self.archives[s] for s in SLOTS if s in self.archives]

    def has_firmware(self) -> bool:
        return bool(self.archive_paths())

    # -- planning ------------------------------------------------------
    def plan(self, device_info=None, verify_md5: bool = True) -> SamsungFlashPlan:
        if not self.has_firmware():
            raise FlashFlowError("no_firmware", "اختر ملفات الفلاشة أولاً (BL/AP/CP/CSC).")
        self._plan = self.engine.plan_flash(
            self.archive_paths(), device_info=device_info, verify_md5=verify_md5)
        return self._plan

    @property
    def current_plan(self) -> SamsungFlashPlan | None:
        return self._plan

    def heimdall_available(self, bundle_dir: str | None = None) -> bool:
        return self.heimdall_locator(bundle_dir) is not None

    # -- the write gate ------------------------------------------------
    def blocking_reasons(self, bundle_dir: str | None = None) -> list[str]:
        """Every reason the on-device write must not start yet; empty == ready."""
        reasons: list[str] = []
        if not self.has_firmware():
            reasons.append("لا توجد ملفات فلاشة مختارة")
        plan = self._plan
        if plan is None:
            reasons.append("لم يُبنَ مخطط التحقق بعد")
        else:
            if not plan.ok:
                reasons.append(plan.errors[0] if plan.errors else "مخطط الفلاشة غير صالح")
            elif not plan.writable_partitions:
                reasons.append("لا توجد أقسام قابلة للكتابة (محمية فقط)")
        if not getattr(self.engine, "writing_enabled", False):
            reasons.append("وضع القراءة فقط (الكتابة مقفلة)")
        if not self.confirmed_ownership:
            reasons.append("لم يُؤكَّد أن الجهاز ملك العميل")
        if not self.license_token:
            reasons.append("تذكرة الترخيص مفقودة")
        if not self.heimdall_available(bundle_dir):
            reasons.append("أداة Heimdall غير متوفرة (تنفيذ الكتابة يتطلبها)")
        return reasons

    def ready_to_write(self, bundle_dir: str | None = None) -> bool:
        return not self.blocking_reasons(bundle_dir)

    # -- Heimdall commands (built here, run on a device by a worker) ----
    def print_pit_argv(self, bundle_dir: str | None = None) -> list[str]:
        """Read-only command that prints the phone's partition table (PIT).

        Safe: it never writes. Useful as the first on-device step to confirm
        the handset and its partition names before any flash."""
        cmd = self.heimdall_locator(bundle_dir)
        if not cmd:
            raise FlashFlowError("no_heimdall", "أداة Heimdall غير متوفرة.")
        return [*cmd, "print-pit", "--no-reboot"]

    def flash_argv(
        self,
        partition_images: dict[str, str],
        bundle_dir: str | None = None,
        no_reboot: bool = True,
    ) -> list[str]:
        """The Heimdall write command for the extracted ``{partition: image}``
        pairs. Refuses any partition the plan did not mark writable, so a
        protected identity/boot partition can never be written even if a
        caller passes it in. Filling ``partition_images`` (extracting the Odin
        archives and matching the device PIT) is the on-device step a worker
        performs and verifies on real hardware."""
        if not self.ready_to_write(bundle_dir):
            raise FlashFlowError("not_ready", "؛ ".join(self.blocking_reasons(bundle_dir)))
        if not partition_images:
            raise FlashFlowError("no_images", "لا توجد صور أقسام للكتابة.")
        plan = self._plan
        writable = set(plan.writable_partitions) if plan else set()
        cmd = self.heimdall_locator(bundle_dir)
        args = [*cmd, "flash"]
        for name, path in partition_images.items():
            if name not in writable:
                raise FlashFlowError(
                    "protected", f"رفض كتابة قسم غير مسموح به: {name}")
            args += [f"--{name}", str(path)]
        if no_reboot:
            args.append("--no-reboot")
        return args
