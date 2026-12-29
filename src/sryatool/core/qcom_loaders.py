"""Qualcomm EDL 9008 Firehose (.elf / .mbn / .bin) validator, indexer & HWID/PK_HASH matcher.

Pure Python (no Qt). Enforces strict safety rules:
* validates ELF (\x7fELF) or legacy MBN Firehose binary headers before indexing or loading;
* rejects encrypted Pandora archives, ZIPs, HTML error pages, and empty files;
* matches connected EDL devices by exact (HWID, PK_HASH) first, then unambiguous HWID,
  then unambiguous SoC — NEVER guesses when multiple OEM/PK_HASH Firehose loaders exist
  for the same chipset;
* supports automatic folder import (``import_firehose_folder``) with SHA-256 indexing
  into ``loaders/qualcomm/index.json``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass, field

INDEX_NAME = "index.json"
_ELF_MAGIC = b"\x7fELF"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_HWID_RE = re.compile(r"^(?:0x)?([0-9a-fA-F]{6,16})$")
_PK_HASH_RE = re.compile(r"^(?:0x)?([0-9a-fA-F]{16,64})$")
_SAFE_SLUG_RE = re.compile(r"[^A-Za-z0-9_-]+")
_FIREHOSE_EXTS = (".elf", ".mbn", ".bin")
_FILENAME_HWID_PK = re.compile(r"(?:^|[^0-9a-fA-F])([0-9a-fA-F]{8})_([0-9a-fA-F]{16,64})(?:_|[^0-9a-fA-F]|$)")
_SOC_TOKEN_RE = re.compile(
    r"\b((?:MSM|SDM|SM|QCM|QCS|APQ|MDM)\d{4}(?:_?[A-Z]{1,2})?|(?:8917|8937|8953|8976|8996|8998|6115|6125|6225|6375|7125|7150|7325|8150|8250|4250|4350))\b",
    re.IGNORECASE,
)

# Common Qualcomm MSM_ID (upper 32-bit HWID) -> canonical SoC name(s)
QCOM_SOC_HWIDS: dict[str, tuple[str, ...]] = {
    "000560e1": ("MSM8917", "SD425"),
    "0004f0e1": ("MSM8937", "SD430"),
    "000460e1": ("MSM8953", "SD625"),
    "0009a0e1": ("SDM450", "SD450"),
    "000bf0e1": ("SDM439", "SD439"),
    "000ba0e1": ("SDM632", "SD632"),
    "000cc0e1": ("SDM636", "SD636"),
    "0008c0e1": ("SDM660", "SD660"),
    "0010a0e1": ("SDM665", "SM6125"),
    "0014d0e1": ("SM6115", "SD662"),
    "001b80e1": ("SM6225", "SD680", "SD685"),
    "001610e1": ("SM6375", "SD695"),
    "001360e1": ("SM7125", "SD720G"),
    "000ea0e1": ("SM7150", "SD730G", "SD732G"),
    "001910e1": ("SM7325", "SD778G"),
    "0014c0e1": ("SM4250", "SD460"),
    "001620e1": ("SM4350", "SD480"),
    "000a50e1": ("SM8150", "SD855", "SD860"),
    "000f60e1": ("SM8250", "SD865", "SD870"),
    "001350e1": ("SM8350", "SD888"),
    "001630e1": ("SM8450", "SD8Gen1"),
    "001cc0e1": ("SM8550", "SD8Gen2"),
    "002290e1": ("SM8650", "SD8Gen3"),
    "001bf0e1": ("SM4375", "SD4Gen1"),
    "002490e1": ("SM4450", "SD4Gen2"),
    "001f00e1": ("SM6450", "SD6Gen1"),
    "002370e1": ("SM7435", "SD7sGen2"),
    "001ad0e1": ("SM7325P", "SD778G+"),
    "001ba0e1": ("SM7450", "SD7Gen1"),
    "001e30e1": ("SM7475", "SD7+Gen2"),
    "000700e1": ("MSM8996", "SD820"),
    "0005e0e1": ("MSM8998", "SD835"),
    "0008b0e1": ("SDM845", "SD845"),
    "000960e1": ("SDM710", "SDM712"),
}

_SHORT_SOC_MAP: dict[str, str] = {
    "8917": "MSM8917",
    "8937": "MSM8937",
    "8953": "MSM8953",
    "6115": "SM6115",
    "6125": "SDM665",
    "6225": "SM6225",
    "6375": "SM6375",
    "7125": "SM7125",
    "7150": "SM7150",
    "7325": "SM7325",
    "8150": "SM8150",
    "8250": "SM8250",
    "4250": "SM4250",
    "4350": "SM4350",
}


class QcomLoaderError(Exception):
    """``code`` is 'index', 'ambiguous', 'none', 'damaged' or 'invalid'."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


@dataclass(frozen=True)
class FirehoseEntry:
    path: str  # absolute path to Firehose .elf/.mbn/.bin
    hw_id: str = ""  # normalized 8-hex lowercase MSM_ID (e.g. "001b80e1")
    pk_hash: str = ""  # normalized lowercase hex (16..64 hex chars)
    soc: str = ""  # canonical SoC name (e.g. "SM6225")
    oem: str = ""
    memory: str = "auto"  # "auto" | "ufs" | "emmc"
    sha256: str = ""
    note: str = ""


@dataclass
class FirehoseImportResult:
    added: list[tuple[str, str]] = field(default_factory=list)  # (rel_path, target_tag)
    skipped: list[str] = field(default_factory=list)
    unidentified: list[str] = field(default_factory=list)
    not_firehose: int = 0


def normalize_hwid(value: str | None) -> str:
    """Normalize a Qualcomm HWID / MSM_ID to lowercase 8-hex (e.g. '0x001b80e100000000' -> '001b80e1')."""
    text = (value or "").strip()
    if not text:
        return ""
    match = _HWID_RE.fullmatch(text)
    if not match:
        raise QcomLoaderError("invalid", f"invalid Qualcomm HWID: {value!r}")
    digits = match.group(1).lower()
    if len(digits) == 16 and digits.endswith("00000000"):
        digits = digits[:8]
    elif len(digits) > 8:
        digits = digits[:8]
    return digits.zfill(8)


def normalize_pk_hash(value: str | None) -> str:
    """Normalize a Qualcomm PK_HASH to lowercase hex (16..64 hex chars)."""
    text = (value or "").strip()
    if not text:
        return ""
    match = _PK_HASH_RE.fullmatch(text)
    if not match:
        raise QcomLoaderError("invalid", f"invalid Qualcomm PK_HASH: {value!r}")
    return match.group(1).lower()


def soc_from_hwid(hw_id: str | None) -> str | None:
    """Resolve canonical Qualcomm SoC label from a normalized HWID, or None."""
    try:
        norm = normalize_hwid(hw_id)
    except QcomLoaderError:
        return None
    if not norm:
        return None
    names = QCOM_SOC_HWIDS.get(norm)
    return "/".join(names) if names else None


def hwids_for_soc(soc: str | None) -> list[str]:
    wanted = (soc or "").strip().upper()
    if not wanted:
        return []
    return [
        hid for hid, names in QCOM_SOC_HWIDS.items()
        if any(n.upper() == wanted for n in names)
    ]


def is_firehose_binary(path: str) -> bool:
    """True if ``path`` looks like a valid ELF or Qualcomm MBN Firehose programmer."""
    try:
        size = os.path.getsize(path)
        if size < 1024:
            return False
        with open(path, "rb") as handle:
            head = handle.read(4096)
    except OSError:
        return False
    # Reject Pandora archives, ZIPs, HTML/XML/JSON text files
    if b"PND_SPRD" in head or head.startswith((b"PK\x03\x04", b"<", b"{")):
        return False
    if head.startswith(_ELF_MAGIC):
        return True
    # Legacy Qualcomm MBN header: image_id (0..40) + header_vsn (3..7)
    if len(head) >= 40:
        image_id = int.from_bytes(head[0:4], "little")
        hdr_vsn = int.from_bytes(head[4:8], "little")
        if 0 < image_id <= 64 and 3 <= hdr_vsn <= 7 and path.lower().endswith((".mbn", ".bin")):
            return True
    return False


def validate_firehose_file(path: str) -> None:
    """Raise QcomLoaderError if ``path`` is missing, empty, or not a Firehose ELF/MBN."""
    if not path or not os.path.isfile(path):
        raise QcomLoaderError("damaged", f"Firehose programmer not found: {path}")
    if not is_firehose_binary(path):
        raise QcomLoaderError(
            "invalid",
            f"{os.path.basename(path)} is not a valid Qualcomm Firehose ELF/MBN binary",
        )


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _inside(folder: str, rel: object) -> str | None:
    if not isinstance(rel, str) or not rel.strip():
        return None
    parts = rel.replace("\\", "/").split("/")
    if "" in parts or ".." in parts or ":" in rel:
        return None
    return os.path.join(folder, *parts)


def load_firehose_index(path: str) -> list[FirehoseEntry]:
    """Load and validate ``loaders/qualcomm/index.json``; raises QcomLoaderError on error."""
    try:
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise QcomLoaderError("index", f"{path}: {exc}") from exc
    entries_raw = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries_raw, list):
        raise QcomLoaderError("index", f'{path}: expected {{"entries": [...]}}')
    folder = os.path.dirname(os.path.abspath(path))
    entries: list[FirehoseEntry] = []
    for idx, raw in enumerate(entries_raw, start=1):
        if not isinstance(raw, dict):
            raise QcomLoaderError("index", f"entry {idx}: must be an object")
        file_path = _inside(folder, raw.get("file"))
        if file_path is None:
            raise QcomLoaderError("index", f"entry {idx}: invalid or missing 'file' path")
        hw_id = normalize_hwid(str(raw.get("hw_id") or "")) if raw.get("hw_id") else ""
        pk_hash = normalize_pk_hash(str(raw.get("pk_hash") or "")) if raw.get("pk_hash") else ""
        soc = str(raw.get("soc") or "").strip().upper()
        if not hw_id and not soc:
            raise QcomLoaderError("index", f"entry {idx}: at least 'hw_id' or 'soc' is required")
        sha = str(raw.get("sha256") or "").strip().lower()
        if sha and not _SHA256_RE.fullmatch(sha):
            raise QcomLoaderError("index", f"entry {idx}: invalid sha256")
        mem = str(raw.get("memory") or "auto").strip().lower()
        if mem not in ("auto", "ufs", "emmc"):
            mem = "auto"
        entries.append(
            FirehoseEntry(
                path=file_path,
                hw_id=hw_id,
                pk_hash=pk_hash,
                soc=soc,
                oem=str(raw.get("oem") or "").strip(),
                memory=mem,
                sha256=sha,
                note=str(raw.get("note") or "").strip(),
            )
        )
    return entries


def verify_firehose_entry(entry: FirehoseEntry) -> list[str]:
    """Return problems with ``entry`` (empty list means ready to use)."""
    problems: list[str] = []
    name = os.path.basename(entry.path)
    if not os.path.isfile(entry.path):
        return [f"{name}: missing"]
    if not is_firehose_binary(entry.path):
        problems.append(f"{name}: not a valid Firehose ELF/MBN binary")
        return problems
    if entry.sha256 and _sha256_file(entry.path) != entry.sha256:
        problems.append(f"{name}: sha256 differs from index")
    return problems


def _pk_matches(entry_pk: str, device_pk: str) -> bool:
    if not entry_pk or not device_pk:
        return False
    return device_pk.startswith(entry_pk) or entry_pk.startswith(device_pk)


def find_firehose(
    entries: list[FirehoseEntry],
    hw_id: str | None = None,
    pk_hash: str | None = None,
    soc: str | None = None,
) -> FirehoseEntry | None:
    """Match a Firehose programmer strictly by (HWID, PK_HASH) -> HWID -> SoC.

    Raises ``QcomLoaderError('ambiguous', ...)`` instead of guessing when multiple
    candidates match the same chip.
    """
    norm_hw = normalize_hwid(hw_id) if hw_id else ""
    norm_pk = normalize_pk_hash(pk_hash) if pk_hash else ""
    norm_soc = (soc or "").strip().upper()

    # 1. Exact (HWID + PK_HASH) match — gold standard for Qualcomm Secure Boot!
    if norm_hw and norm_pk:
        exact = [
            e for e in entries
            if e.hw_id == norm_hw and _pk_matches(e.pk_hash, norm_pk)
        ]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            names = ", ".join(os.path.basename(e.path) for e in exact)
            raise QcomLoaderError("ambiguous", f"HWID {norm_hw} + PK_HASH: {names}")

    # 2. Match by HWID (only entries without a conflicting PK_HASH)
    if norm_hw:
        by_hw = [
            e for e in entries
            if e.hw_id == norm_hw and (not norm_pk or not e.pk_hash or _pk_matches(e.pk_hash, norm_pk))
        ]
        if len(by_hw) == 1:
            return by_hw[0]
        if len(by_hw) > 1:
            names = ", ".join(os.path.basename(e.path) for e in by_hw)
            raise QcomLoaderError("ambiguous", f"HWID {norm_hw}: {names}")

    # 3. Match by SoC name
    if norm_soc:
        by_soc = [
            e for e in entries
            if e.soc and (e.soc == norm_soc or norm_soc in e.soc or e.soc in norm_soc)
            and (not norm_pk or not e.pk_hash or _pk_matches(e.pk_hash, norm_pk))
        ]
        if len(by_soc) == 1:
            return by_soc[0]
        if len(by_soc) > 1:
            names = ", ".join(os.path.basename(e.path) for e in by_soc)
            raise QcomLoaderError("ambiguous", f"SoC {norm_soc}: {names}")
    return None


def _extract_hints_from_path(rel_path: str) -> tuple[str, str, str, str]:
    """Extract (hw_id, pk_hash, soc, memory) hints from a Firehose filename/path."""
    hw_id, pk_hash, soc = "", "", ""
    lower = rel_path.lower()
    memory = "ufs" if "ufs" in lower else ("emmc" if "emmc" in lower else "auto")

    m_pair = _FILENAME_HWID_PK.search(rel_path)
    if m_pair:
        hw_id = m_pair.group(1).lower()
        pk_hash = m_pair.group(2).lower()
        resolved = soc_from_hwid(hw_id)
        if resolved:
            soc = resolved.split("/")[0]

    m_soc = _SOC_TOKEN_RE.search(rel_path)
    if m_soc and not soc:
        tok = m_soc.group(1).upper().replace("_", "")
        soc = _SHORT_SOC_MAP.get(tok, tok)
        if not hw_id:
            candidates = hwids_for_soc(soc)
            if len(candidates) == 1:
                hw_id = candidates[0]

    return hw_id, pk_hash, soc, memory


def import_firehose_folder(source: str, loaders_dir: str) -> FirehoseImportResult:
    """Scan ``source`` for valid Firehose binaries and index them into ``loaders_dir/qualcomm/``."""
    qcom_dir = os.path.join(loaders_dir, "qualcomm")
    os.makedirs(qcom_dir, exist_ok=True)
    index_path = os.path.join(qcom_dir, INDEX_NAME)

    existing_raw: list[dict] = []
    if os.path.isfile(index_path):
        try:
            loaded = json.loads(open(index_path, encoding="utf-8-sig").read())
            if isinstance(loaded, dict) and isinstance(loaded.get("entries"), list):
                existing_raw = list(loaded["entries"])
        except (OSError, ValueError):
            existing_raw = []

    known_hashes = {
        str(e.get("sha256") or "").lower()
        for e in existing_raw if isinstance(e, dict) and e.get("sha256")
    }
    result = FirehoseImportResult()
    added_raw: list[dict] = []

    for root, _dirs, files in os.walk(source):
        for name in sorted(files):
            if not name.lower().endswith(_FIREHOSE_EXTS):
                continue
            full = os.path.join(root, name)
            if not is_firehose_binary(full):
                result.not_firehose += 1
                continue
            rel = os.path.relpath(full, source).replace("\\", "/")
            hw_id, pk_hash, soc, memory = _extract_hints_from_path(rel)
            if not hw_id and not soc:
                result.unidentified.append(rel)
                continue
            digest = _sha256_file(full)
            if digest in known_hashes:
                result.skipped.append(rel)
                continue
            known_hashes.add(digest)
            folder_tag = _SAFE_SLUG_RE.sub("_", soc or hw_id).strip("_") or "generic"
            target_rel = f"{folder_tag}/{name}"
            dest = os.path.join(qcom_dir, folder_tag, name)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if not os.path.exists(dest):
                shutil.copyfile(full, dest)
            entry_dict: dict[str, str] = {
                "file": target_rel,
                "sha256": digest,
                "memory": memory,
            }
            if hw_id:
                entry_dict["hw_id"] = hw_id
            if pk_hash:
                entry_dict["pk_hash"] = pk_hash
            if soc:
                entry_dict["soc"] = soc
            added_raw.append(entry_dict)
            result.added.append((target_rel, soc or hw_id))

    if added_raw:
        tmp = index_path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump({"entries": existing_raw + added_raw}, handle, ensure_ascii=False, indent=2)
        try:
            load_firehose_index(tmp)
        except QcomLoaderError:
            os.remove(tmp)
            raise
        os.replace(tmp, index_path)
    return result
