from __future__ import annotations
import struct
from dataclasses import dataclass
from pathlib import Path

PAC_MAGIC, PAC_HEADER_SIZE = 0xFFFAFFFA, 2124

@dataclass
class PacFileEntry:
    file_id: str
    file_name: str
    data_offset: int
    file_size: int

def _utf16z(buf: bytes) -> str:
    return buf.decode("utf-16-le", errors="ignore").split("\x00", 1)[0].strip()

def parse_pac_entries(pac_path: Path) -> list[PacFileEntry]:
    entries: list[PacFileEntry] = []
    with pac_path.open("rb") as f:
        hdr = f.read(PAC_HEADER_SIZE)
        if len(hdr) < PAC_HEADER_SIZE or struct.unpack_from("<I", hdr, 2116)[0] != PAC_MAGIC:
            raise ValueError("Invalid .pac firmware header")
        count, offset = struct.unpack_from("<II", hdr, 1076)
        f.seek(offset)
        for _ in range(count):
            pos = f.tell()
            raw = f.read(4)
            if len(raw) < 4:
                break
            sz = struct.unpack("<I", raw)[0]
            buf = raw + f.read(sz - 4)
            if len(buf) < 1560:
                break
            fid, fname = _utf16z(buf[4:516]), _utf16z(buf[516:1028])
            fsize = struct.unpack_from("<I", buf, 1540)[0]
            doff = struct.unpack_from("<I", buf, 1552)[0]
            if len(buf) >= 1592:
                fsize |= struct.unpack_from("<I", buf, 1584)[0] << 32
                doff |= struct.unpack_from("<I", buf, 1588)[0] << 32
            if fname and fsize > 0:
                entries.append(PacFileEntry(fid, fname, doff, fsize))
            f.seek(pos + sz)
    return entries

def extract_fdl_from_pac(pac_path: Path, out_dir: Path) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    extracted: dict[str, str] = {}
    with pac_path.open("rb") as f:
        for e in parse_pac_entries(pac_path):
            fid, fn = e.file_id.upper(), e.file_name.lower()
            target = "fdl1.bin" if (fid in {"FDL", "FDL1"} or "fdl1" in fn) else ("fdl2.bin" if (fid == "FDL2" or "fdl2" in fn) else None)
            if target:
                f.seek(e.data_offset)
                out_file = out_dir / target
                out_file.write_bytes(f.read(e.file_size))
                extracted[target[:-4]] = str(out_file)
    return extracted
