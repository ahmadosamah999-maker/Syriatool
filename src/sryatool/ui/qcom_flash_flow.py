"""Qualcomm EDL 9008 flash flow (pure Python, no Qt).

A thin, safe wrapper over ``QcomEngine.flash_rawprogram``, which already does
the hard safety work: it refuses when writing is disabled, skips every
protected partition (``is_protected(..., "qcom")``), pre-validates each image
on disk, and verifies every write by SHA-256 read-back.

This flow only collects the rawprogram XML + firmware directory and holds the
write until the usual gates pass (writing enabled, owner confirmed, license
token). It never writes a partition itself.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


class QcomFlowError(Exception):
    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


@dataclass
class QcomFlashFlow:
    engine: object  # QcomEngine: flash_rawprogram(xml, dir, labels, cb) + writing_enabled
    rawprogram_xml: str = ""
    firmware_dir: str = ""
    selected_labels: list[str] | None = None
    confirmed_ownership: bool = False
    license_token: str = ""

    def set_rawprogram(self, xml_path: str | None) -> None:
        self.rawprogram_xml = str(xml_path) if xml_path else ""

    def set_firmware_dir(self, path: str | None) -> None:
        self.firmware_dir = str(path) if path else ""

    def has_firmware(self) -> bool:
        return bool(self.rawprogram_xml and self.firmware_dir)

    def blocking_reasons(self) -> list[str]:
        reasons: list[str] = []
        if not self.rawprogram_xml:
            reasons.append("لم يُختَر ملف rawprogram XML")
        elif not os.path.isfile(self.rawprogram_xml):
            reasons.append("ملف rawprogram غير موجود")
        if not self.firmware_dir:
            reasons.append("لم يُختَر مجلد صور الفلاشة")
        elif not os.path.isdir(self.firmware_dir):
            reasons.append("مجلد صور الفلاشة غير موجود")
        if not getattr(self.engine, "writing_enabled", False):
            reasons.append("وضع القراءة فقط (الكتابة مقفلة)")
        if not self.confirmed_ownership:
            reasons.append("لم يُؤكَّد أن الجهاز ملك العميل")
        if not self.license_token:
            reasons.append("تذكرة الترخيص مفقودة")
        return reasons

    def ready_to_write(self) -> bool:
        return not self.blocking_reasons()

    def run(self, progress_cb=lambda _pct: None):
        """Run the guarded flash on the device. Raises if a gate is unmet; the
        engine still refuses protected partitions and verifies by read-back."""
        reasons = self.blocking_reasons()
        if reasons:
            raise QcomFlowError("not_ready", "؛ ".join(reasons))
        return self.engine.flash_rawprogram(
            self.rawprogram_xml, self.firmware_dir, self.selected_labels, progress_cb)
