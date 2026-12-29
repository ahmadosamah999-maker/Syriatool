from __future__ import annotations
import hashlib, struct
from dataclasses import dataclass, field
from pathlib import Path

MTK_DA_MAGIC = b"MTK_DOWNLOAD_AGENT"
DA_ENTRY_MAGIC, DA_ENTRY_OFFSET, DA_ENTRY_SIZE = 0xDADA, 0x6C, 0xDC

@dataclass
class DAInspectionResult:
    path: str
    valid: bool
    format_type: str
    identifier: str = ""
    da_version: int = 0
    hw_codes: list[str] = field(default_factory=list)
    sha256: str = ""
    size_bytes: int = 0
    reason: str = ""

def inspect_mtk_da(path: Path) -> DAInspectionResult:
    if not path.is_file():
        return DAInspectionResult(str(path), False, "missing", reason="File not found")
    data = path.read_bytes()
    size, digest = len(data), hashlib.sha256(data).hexdigest()
    if size < 112:
        return DAInspectionResult(str(path), False, "invalid", sha256=digest, size_bytes=size, reason="File too small")
    if b"PND_SPRD" in data[:540] or (size > 265 and data[257:262] == b"ustar"):
        return DAInspectionResult(str(path), False, "encrypted_pandora", sha256=digest, size_bytes=size, reason="Encrypted Pandora/ustar archive")
    if data[:18] == MTK_DA_MAGIC:
        identifier = data[32:96].split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip()
        da_version, _sig, entry_count = struct.unpack_from("<III", data, 96)
        hw_codes, seen = [], set()
        for i in range(min(entry_count, 512)):
            off = DA_ENTRY_OFFSET + i * DA_ENTRY_SIZE
            if off + 4 > size:
                break
            magic, code = struct.unpack_from("<HH", data, off)
            if magic == DA_ENTRY_MAGIC and code and code not in seen:
                seen.add(code)
                hw_codes.append(f"0x{code:04x}")
        return DAInspectionResult(str(path), True, "mtk_da_v4_v5", identifier or path.stem, da_version, hw_codes, digest, size)
    if data[:4] == b"\x7fELF" or b"MTK_DA_V6" in data[:4096] or b"<da>" in data[:4096]:
        return DAInspectionResult(str(path), True, "mtk_da_v6_elf", path.stem, sha256=digest, size_bytes=size)
    return DAInspectionResult(str(path), False, "unknown", sha256=digest, size_bytes=size, reason="Missing MTK DA/ELF header")
