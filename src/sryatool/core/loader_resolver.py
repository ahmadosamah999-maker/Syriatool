"""Unified loader auto-resolver.

Given a chip read live from a connected device (platform + hwcode/chipset, and for
Qualcomm the Sahara HWID/PK_HASH), say which loader is needed and whether a valid one
is already present locally. This is orchestration only: the per-platform indexes and
matchers live in ``loaders`` (MediaTek DA/Preloader), ``qcom_loaders`` (Firehose) and
``pac_extractor`` (Unisoc FDL presets). No Qt, no USB, no network here.

A ``status`` drives the Chimera-style connect -> read -> ready flow:
  ready         a matching, verified loader is present (``files`` / ``addresses`` set)
  missing       the chip is known but no local loader matches it (download/extract)
  invalid       a matching loader exists but is corrupt / fails its SHA-256
  ambiguous     several loaders match the same chip; the technician must choose
  no_index      no loader index exists yet for this platform
  unknown_chip  no chip identifier was supplied (device not read yet)
  unsupported   the platform has no auto-resolve path
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from sryatool.core import loaders as _mtk
from sryatool.core import qcom_loaders as _qc
from sryatool.core.chips import codes_of, normalize_platform
from sryatool.core.pac_extractor import load_spd_profiles

_QUALCOMM_SUBDIR = "qualcomm"


@dataclass(frozen=True)
class LoaderResolution:
    platform: str
    status: str
    chip: str = ""  # human label for the chip (e.g. "0x766", "MT6765", "001b80e1")
    files: dict[str, str] = field(default_factory=dict)  # role -> absolute path
    addresses: dict[str, str] = field(default_factory=dict)  # spd: fdl1_addr / fdl2_addr
    detail: str = ""  # machine detail (matching names, problems)
    message_ar: str = ""
    message_en: str = ""


def _message(status: str, platform: str, chip: str, detail: str) -> tuple[str, str]:
    chip = chip or "?"
    table = {
        "ready": (
            f"الـ loader المطابق للشريحة {chip} جاهز.",
            f"Matching loader for {chip} is ready.",
        ),
        "missing": (
            f"لا يوجد loader محلي للشريحة {chip} — نزّله أو استخرجه من صفحة الإعدادات.",
            f"No local loader for {chip} — download or extract it in Settings.",
        ),
        "invalid": (
            f"ملف الـ loader للشريحة {chip} تالف أو لا يطابق الفهرس: {detail}",
            f"Loader file for {chip} is corrupt or does not match the index: {detail}",
        ),
        "ambiguous": (
            f"عدة ملفات loader تطابق الشريحة {chip}؛ اختر الصحيح يدويًا: {detail}",
            f"Several loaders match {chip}; choose the right one manually: {detail}",
        ),
        "no_index": (
            "لا يوجد فهرس loaders بعد — أضف أو نزّل ملفات الشريحة من صفحة الإعدادات.",
            "No loader index yet — add or download the chip's files in Settings.",
        ),
        "unknown_chip": (
            "لم تُقرأ شريحة الجهاز بعد؛ وصّل الجهاز بوضع BROM/EDL/التنزيل ثم أعد المحاولة.",
            "Device chip not read yet; connect in BROM/EDL/download mode and retry.",
        ),
        "unsupported": (
            "هذه المنصّة لا تملك مسار loader تلقائي.",
            "This platform has no automatic loader path.",
        ),
    }
    return table.get(status, ("", ""))


def _result(platform: str, status: str, chip: str = "", *, detail: str = "",
            files: dict | None = None, addresses: dict | None = None) -> LoaderResolution:
    ar, en = _message(status, platform, chip, detail)
    return LoaderResolution(
        platform=platform, status=status, chip=chip, detail=detail,
        files=files or {}, addresses=addresses or {}, message_ar=ar, message_en=en,
    )


def resolve_loader(
    loaders_dir: str,
    platform: str,
    *,
    hwcode: int | None = None,
    chipset: str | None = None,
    model: str | None = None,
    hw_id: str | None = None,
    pk_hash: str | None = None,
) -> LoaderResolution:
    """Resolve the loader needed for a live-read chip. Never raises for ordinary
    outcomes — the result's ``status`` says what to do next."""
    platform = (platform or "").strip().lower()
    if platform == "mtk":
        return _resolve_mtk(loaders_dir, hwcode, chipset, model)
    if platform == "qcom":
        return _resolve_qcom(loaders_dir, hw_id, pk_hash, chipset)
    if platform == "spd":
        return _resolve_spd(loaders_dir, chipset)
    return _result(platform or "?", "unsupported", chipset or "")


def _resolve_mtk(loaders_dir, hwcode, chipset, model) -> LoaderResolution:
    codes: list[int] = []
    if hwcode is not None:
        codes = [int(hwcode)]
    elif chipset:
        plat = normalize_platform(chipset)
        codes = sorted(codes_of(plat)) if plat else []
    chip = f"{codes[0]:#x}" if codes else (chipset or "")
    if not codes:
        return _result("mtk", "unknown_chip", chip)

    index_path = os.path.join(loaders_dir, _mtk.INDEX_NAME)
    if not os.path.isfile(index_path):
        return _result("mtk", "no_index", chip)
    try:
        entries = _mtk.load_index(index_path)
    except _mtk.LoaderError as exc:
        return _result("mtk", "invalid", chip, detail=str(exc))

    for code in codes:
        try:
            entry = _mtk.find_entry(entries, code, model)
        except _mtk.LoaderError as exc:  # only "ambiguous" is raised here
            return _result("mtk", "ambiguous", f"{code:#x}", detail=str(exc))
        if entry is not None:
            problems = _mtk.verify_files(entry)
            if problems:
                return _result("mtk", "invalid", f"{code:#x}", detail="; ".join(problems))
            return _result("mtk", "ready", f"{code:#x}", files=dict(entry.files))
    return _result("mtk", "missing", chip)


def _resolve_qcom(loaders_dir, hw_id, pk_hash, chipset) -> LoaderResolution:
    chip = (hw_id or chipset or "").strip()
    if not (hw_id or pk_hash or chipset):
        return _result("qcom", "unknown_chip", chip)
    index_path = os.path.join(loaders_dir, _QUALCOMM_SUBDIR, _qc.INDEX_NAME)
    if not os.path.isfile(index_path):
        return _result("qcom", "no_index", chip)
    try:
        entries = _qc.load_firehose_index(index_path)
    except _qc.QcomLoaderError as exc:
        return _result("qcom", "invalid", chip, detail=str(exc))
    try:
        entry = _qc.find_firehose(entries, hw_id=hw_id, pk_hash=pk_hash, soc=chipset)
    except _qc.QcomLoaderError as exc:
        if exc.code == "ambiguous":
            return _result("qcom", "ambiguous", chip, detail=str(exc))
        return _result("qcom", "unknown_chip", chip, detail=str(exc))
    if entry is None:
        return _result("qcom", "missing", chip)
    problems = _qc.verify_firehose_entry(entry)
    if problems:
        return _result("qcom", "invalid", chip, detail="; ".join(problems))
    return _result("qcom", "ready", chip, files={"firehose": entry.path})


def _resolve_spd(loaders_dir, chipset) -> LoaderResolution:
    chip = (chipset or "").strip()
    if not chip:
        return _result("spd", "unknown_chip", chip)
    presets = load_spd_profiles(loaders_dir or None)
    want = chip.upper()
    for preset in presets:
        tokens = [t for t in re.split(r"[/,\s]+", preset.get("chip", "").upper()) if t]
        if want in tokens:
            return _result(
                "spd", "ready", chip, detail=preset.get("chip", ""),
                addresses={
                    "fdl1_addr": preset["fdl1_addr"],
                    "fdl2_addr": preset["fdl2_addr"],
                },
            )
    return _result("spd", "missing", chip)
