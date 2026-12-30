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

# Raw images Heimdall can flash directly; .lz4 is decompressed, sparse expanded.
_RAW_IMAGE_EXT = (".img", ".bin", ".mbn")
_UNSUPPORTED_EXT = (".gz", ".xz", ".zst")  # not Odin-standard; we don't guess


def _lz4_decompress_to(src_path: str, out_path: str) -> None:
    """Decompress an LZ4-frame file. Uses the battle-tested lz4 library; we do
    NOT hand-roll a decoder for a path that writes to a phone."""
    import lz4.frame  # raises ImportError if the library isn't installed
    with lz4.frame.open(src_path, "rb") as src, open(out_path, "wb") as dst:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            dst.write(chunk)


def _prepare_image(raw_path: str, needs_lz4: bool, dest_dir: str, base: str) -> tuple[str, list[str]]:
    """Turn an extracted member into a flat raw image Heimdall can flash:
    decompress .lz4 if needed, then expand it if it is an Android sparse image.
    Returns (final_path, warnings)."""
    from sryatool.core.sparse_image import is_sparse_file, unsparse_file
    warnings: list[str] = []
    path = raw_path
    if needs_lz4:
        decoded = os.path.join(dest_dir, base[:-4] if base.endswith(".lz4") else base + ".raw")
        _lz4_decompress_to(raw_path, decoded)   # ImportError handled by caller
        path = decoded
    if is_sparse_file(path):
        flat = path + ".flat"
        unsparse_file(path, flat)
        warnings.append(f"{base}: صورة sparse — تم توسيعها إلى خام قبل الفلاش")
        path = flat
    return path, warnings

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
    """Extract flash-ready partition images from Odin .tar/.tar.md5 archives.

    Returns ``(images, warnings)``: ``images`` maps a writable partition name to
    a flat raw image path. ``.lz4`` members are decompressed (via the lz4
    library) and Android sparse images are expanded to raw. Only members whose
    partition name (the stem, e.g. ``boot.img``/``boot.img.lz4`` -> ``boot``) is
    in ``writable`` are kept, so a protected partition is never written. Members
    are read individually and written under ``dest_dir`` by basename only (no
    path traversal)."""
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
                needs_lz4 = base.lower().endswith(".lz4")
                inner = base[:-4] if needs_lz4 else base
                name, ext = os.path.splitext(inner)
                ext = ext.lower()
                if ext in _UNSUPPORTED_EXT:
                    warnings.append(f"{base}: صيغة ضغط غير مدعومة — لم تُفلَّش")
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
                try:
                    final, warns = _prepare_image(out, needs_lz4, dest_dir, base)
                except ImportError:
                    warnings.append(f"{base}: مكتبة lz4 غير مثبّتة — لم يُفكّ الضغط (ثبّت lz4)")
                    continue
                except Exception as exc:
                    warnings.append(f"{base}: تعذّر تجهيز الصورة ({exc})")
                    continue
                warnings.extend(warns)
                images[name] = final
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
