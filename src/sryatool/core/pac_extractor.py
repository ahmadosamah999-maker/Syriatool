"""Extract raw FDL1/FDL2 binaries from Unisoc/Spreadtrum .pac firmware and load SPD presets."""

from __future__ import annotations

import json
import os
import re
import struct
from dataclasses import dataclass
from pathlib import Path

PAC_MAGIC = 0xFFFAFFFA
PAC_HEADER_SIZE = 2124  # 0x84C
_SAFE_SLUG = re.compile(r"[^A-Za-z0-9_-]+")
_HEX_ADDR = re.compile(r"^(?:0x)?[0-9A-Fa-f]{1,16}$")


@dataclass(frozen=True)
class PacFileEntry:
    file_id: str
    file_name: str
    data_offset: int
    file_size: int


@dataclass(frozen=True)
class PacInfo:
    version: str
    product_name: str
    product_version: str
    entries: list[PacFileEntry]


def _utf16z(buf: bytes) -> str:
    return buf.decode("utf-16-le", errors="ignore").split("\x00", 1)[0].strip()


def chip_folder_slug(name: str) -> str:
    """Turn a chip label like 'T606 / T612 / T616' into a safe folder name ('T606')."""
    primary = (name or "").split("/")[0].strip()
    slug = _SAFE_SLUG.sub("_", primary).strip("_")
    return slug or "custom"


def parse_pac_header(pac_path: Path | str) -> PacInfo:
    """Parse BIN_PACKET_HEADER_T and FILE_T table of a Spreadtrum/Unisoc .pac file."""
    path = Path(pac_path)
    if not path.is_file():
        raise ValueError(f"PAC file not found: {path}")
    entries: list[PacFileEntry] = []
    with path.open("rb") as handle:
        hdr = handle.read(PAC_HEADER_SIZE)
        if len(hdr) < PAC_HEADER_SIZE:
            raise ValueError("File is smaller than standard PAC header (2124 bytes)")
        magic = struct.unpack_from("<I", hdr, 2116)[0]
        if magic != PAC_MAGIC:
            raise ValueError(f"Invalid PAC magic: 0x{magic:08x} (expected 0x{PAC_MAGIC:08x})")
        version = _utf16z(hdr[0:48])
        product_name = _utf16z(hdr[52:564])
        product_version = _utf16z(hdr[564:1076])
        count, offset = struct.unpack_from("<II", hdr, 1076)
        handle.seek(offset)
        for _ in range(count):
            pos = handle.tell()
            raw = handle.read(4)
            if len(raw) < 4:
                break
            struct_size = struct.unpack("<I", raw)[0]
            if struct_size < 1560 or struct_size > 16384:
                raise ValueError(f"Unexpected FILE_T struct size: {struct_size}")
            rest = handle.read(struct_size - 4)
            if len(rest) < struct_size - 4:
                break
            buf = raw + rest
            fid = _utf16z(buf[4:516])
            fname = _utf16z(buf[516:1028])
            fsize = struct.unpack_from("<I", buf, 1540)[0]
            doff = struct.unpack_from("<I", buf, 1552)[0]
            if len(buf) >= 1592:
                fsize |= struct.unpack_from("<I", buf, 1584)[0] << 32
                doff |= struct.unpack_from("<I", buf, 1588)[0] << 32
            if fname and fsize > 0:
                entries.append(PacFileEntry(fid, fname, doff, fsize))
            handle.seek(pos + struct_size)
    return PacInfo(
        version=version,
        product_name=product_name,
        product_version=product_version,
        entries=entries,
    )


def parse_pac_entries(pac_path: Path | str) -> list[PacFileEntry]:
    return parse_pac_header(pac_path).entries


def extract_fdl_from_pac(pac_path: Path | str, out_dir: Path | str) -> dict[str, str]:
    """Extract raw fdl1.bin and fdl2.bin from an official .pac firmware into ``out_dir``."""
    src = Path(pac_path)
    info = parse_pac_header(src)
    dest_dir = Path(out_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    extracted: dict[str, str] = {}
    with src.open("rb") as handle:
        for entry in info.entries:
            fid = entry.file_id.upper()
            fname = entry.file_name.lower()
            target = None
            if fid in {"FDL", "FDL1"} or "fdl1" in fname:
                target = "fdl1.bin"
            elif fid == "FDL2" or "fdl2" in fname:
                target = "fdl2.bin"
            if target is None:
                continue
            handle.seek(entry.data_offset)
            payload = handle.read(entry.file_size)
            if len(payload) != entry.file_size:
                raise ValueError(f"Truncated PAC payload for {target}")
            out_file = dest_dir / target
            out_file.write_bytes(payload)
            extracted[target[:-4]] = str(out_file)
    return extracted


def load_spd_profiles(
    loaders_dir: str | None = None,
    bundle_dir: str | None = None,
) -> list[dict]:
    """Load validated SPD chip presets from ``spd_profiles.json``."""
    candidates: list[Path] = []
    if loaders_dir:
        candidates.append(Path(loaders_dir) / "spd_profiles.json")
    if bundle_dir:
        candidates.append(Path(bundle_dir) / "loaders" / "spd_profiles.json")
    repo_root = Path(__file__).resolve().parents[3]
    candidates.append(repo_root / "loaders" / "spd_profiles.json")

    for path in candidates:
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        presets = raw.get("presets") if isinstance(raw, dict) else None
        if not isinstance(presets, list):
            continue
        valid: list[dict] = []
        for item in presets:
            if not isinstance(item, dict):
                continue
            chip = str(item.get("chip") or "").strip()
            a1 = str(item.get("fdl1_addr") or "").strip()
            a2 = str(item.get("fdl2_addr") or "").strip()
            if not chip or not _HEX_ADDR.fullmatch(a1) or not _HEX_ADDR.fullmatch(a2):
                continue
            models = [str(m) for m in (item.get("models") or []) if isinstance(m, str) and m]
            valid.append({
                "chip": chip,
                "fdl1_addr": a1,
                "fdl2_addr": a2,
                "models": models,
            })
        if valid:
            return valid
    return []


def find_local_spd_fdls(loaders_dir: str, chip: str) -> tuple[str, str]:
    """Return existing (fdl1, fdl2) paths under ``loaders_dir/spd/<chip_slug>/`` if both exist."""
    if not loaders_dir:
        return "", ""
    slug = chip_folder_slug(chip)
    folder = Path(loaders_dir) / "spd" / slug
    f1, f2 = folder / "fdl1.bin", folder / "fdl2.bin"
    if f1.is_file() and f2.is_file():
        return os.path.abspath(str(f1)), os.path.abspath(str(f2))
    return "", ""
