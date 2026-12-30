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

import os
import subprocess
import tarfile
from dataclasses import dataclass, field
from typing import Callable

from sryatool.engines.samsung_engine import SamsungFlashPlan, default_heimdall_command

# Raw images Heimdall can flash directly; compressed/sparse need preparation.
_RAW_IMAGE_EXT = (".img", ".bin", ".mbn")
_NEEDS_PREP_EXT = (".lz4", ".ext4", ".sparse", ".gz", ".xz")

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

    def build_run(
        self,
        archive_paths: list[str],
        work_dir: str,
        bundle_dir: str | None = None,
    ) -> tuple[list[str], list[str], list[str]]:
        """Prepare the on-device run: ``(print_pit_argv, flash_argv, warnings)``.

        Extracts only raw images for partitions the plan marked writable, so a
        protected partition can never reach the flash command. Raises if not
        ready to write or nothing flashable was found."""
        if not self.ready_to_write(bundle_dir):
            raise FlashFlowError("not_ready", "؛ ".join(self.blocking_reasons(bundle_dir)))
        plan = self._plan
        writable = plan.writable_partitions if plan else ()
        images, warnings = extract_odin_images(archive_paths, work_dir, writable)
        if not images:
            raise FlashFlowError(
                "no_images", "لا توجد صور خام قابلة للفلاش (قد تكون مضغوطة/sparse).")
        return self.print_pit_argv(bundle_dir), self.flash_argv(images, bundle_dir), warnings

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


def extract_odin_images(
    archive_paths: list[str],
    dest_dir: str,
    writable,
    *,
    opener: Callable = tarfile.open,
) -> tuple[dict[str, str], list[str]]:
    """Extract raw partition images from Odin .tar/.tar.md5 archives.

    Returns ``(images, warnings)``: ``images`` maps a writable partition name to
    the extracted raw image path. Only members whose partition name (the file
    stem, e.g. ``boot.img`` -> ``boot``) is in ``writable`` are extracted, so a
    protected partition is never written. Compressed/sparse members are skipped
    with a warning rather than flashed blindly. Members are read individually
    and written under ``dest_dir`` by basename only (no path traversal)."""
    images: dict[str, str] = {}
    warnings: list[str] = []
    writable = set(writable)
    os.makedirs(dest_dir, exist_ok=True)
    for arc in archive_paths:
        try:
            tf = opener(arc, "r:*")  # autodetect; Odin tars are usually uncompressed
        except Exception as exc:
            warnings.append(f"{os.path.basename(arc)}: تعذّر فتح الأرشيف ({exc})")
            continue
        try:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                base = os.path.basename(member.name)
                name, ext = os.path.splitext(base)
                ext = ext.lower()
                if ext in _NEEDS_PREP_EXT:
                    warnings.append(f"{base}: صورة مضغوطة/sparse — تحتاج تجهيزاً، لم تُفلَّش تلقائياً")
                    continue
                if ext not in _RAW_IMAGE_EXT:
                    continue
                if name not in writable:
                    warnings.append(f"{base}: قسم غير قابل للكتابة أو محمي — تخطّي")
                    continue
                out = os.path.join(dest_dir, base)
                src = tf.extractfile(member)
                if src is None:
                    continue
                with src, open(out, "wb") as dst:
                    for chunk in iter(lambda: src.read(1024 * 1024), b""):
                        dst.write(chunk)
                images[name] = out
        finally:
            tf.close()
    return images, warnings


def run_heimdall(argv: list[str], on_line: Callable[[str], None]) -> int:
    """Spawn Heimdall, stream its output line by line, return the exit code.

    The only real device-write step; must be validated on a Samsung in Download
    Mode. Kept tiny and injectable so the orchestration can be tested without a
    device."""
    proc = subprocess.Popen(
        argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    assert proc.stdout is not None
    for line in proc.stdout:
        on_line(line.rstrip())
    return proc.wait()
