"""Phase 7 tests: Android Sparse image flashing/verification + single-session SPD wipe."""

from __future__ import annotations

import struct
import subprocess
import sys
import threading
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.maintenance_profiles import Profile
from sryatool.core.maintenance_service import CancelToken, MaintenanceService
from sryatool.core.sparse_image import (
    CHUNK_TYPE_CRC32,
    CHUNK_TYPE_DONT_CARE,
    CHUNK_TYPE_FILL,
    CHUNK_TYPE_RAW,
    SPARSE_MAGIC,
    SparseImageError,
    is_sparse_file,
    parse_sparse_image,
    verify_sparse_against_raw,
)
from sryatool.core.types import DeviceMode, Partition
from sryatool.detect.monitor import Connected
from sryatool.engines.mtk_backend import MtkBackend, MtkError
from sryatool.engines.mtk_engine import MtkEngine
from sryatool.engines.spd_backend import SpdBackend
from sryatool.engines.spd_engine import SpdEngine

SS = 512
BLK = 4096


def build_sparse(chunks: list[tuple[int, int, bytes]], blk_sz: int = BLK) -> bytes:
    """Build a valid v1.0 Android sparse image from (chunk_type, block_count, payload) tuples."""
    total_blks = sum(cnt for _t, cnt, _d in chunks)
    hdr = struct.pack(
        "<IHHHHIIII",
        SPARSE_MAGIC,
        1,
        0,
        28,
        12,
        blk_sz,
        total_blks,
        len(chunks),
        0,
    )
    out = bytearray(hdr)
    for ctype, cnt, payload in chunks:
        out.extend(struct.pack("<HHII", ctype, 0, cnt, 12 + len(payload)))
        out.extend(payload)
    return bytes(out)


def unsparse_onto(existing: bytes, sparse_bytes: bytes) -> bytes:
    """Simulate mtkclient writing a sparse image onto existing flash (leaving DONT_CARE intact)."""
    buf = bytearray(existing)
    _magic, _maj, _min, fh, ch, blk_sz, _tblks, nchunks, _crc = struct.unpack_from("<IHHHHIIII", sparse_bytes, 0)
    pos = fh
    out_blk = 0
    for _ in range(nchunks):
        ctype, _res, csz, tsz = struct.unpack_from("<HHII", sparse_bytes, pos)
        data = sparse_bytes[pos + ch:pos + tsz]
        off = out_blk * blk_sz
        nbytes = csz * blk_sz
        if ctype == CHUNK_TYPE_RAW:
            buf[off:off + nbytes] = data
        elif ctype == CHUNK_TYPE_FILL:
            buf[off:off + nbytes] = data * (nbytes // 4)
        out_blk += csz
        pos += tsz
    return bytes(buf)


def make_gpt(names=("boot", "super"), sectors=64, count=16) -> bytes:
    entries = bytearray(128 * count)
    for i, name in enumerate(names):
        struct.pack_into(
            "<16s16sQQQ72s",
            entries,
            i * 128,
            b"t" * 16,
            b"u" * 16,
            100 + i * sectors,
            99 + (i + 1) * sectors,
            0,
            name.encode("utf-16-le"),
        )
    header = bytearray(92)
    struct.pack_into("<8sII", header, 0, b"EFI PART", 0x10000, 92)
    struct.pack_into("<QQ", header, 24, 1, 4095)
    struct.pack_into("<QIII", header, 72, 2, count, 128, zlib.crc32(entries))
    struct.pack_into("<I", header, 16, zlib.crc32(header))
    return bytes(SS) + bytes(header).ljust(SS, b"\0") + bytes(entries)


class SparseFakeMtk:
    """Fake mtk CLI supporting sparse write + full and --offset/--length readback."""

    def __init__(self, part_size: int = 64 * SS):
        self.part_size = part_size
        self.flash = {
            "boot": b"\xaa" * part_size,
            "super": b"\xbb" * part_size,
        }
        self.calls: list[list[str]] = []
        self.corrupt_offset: int | None = None

    def __call__(self, argv, **kwargs):
        cmd, args = argv[1], argv[2:]
        self.calls.append([cmd, *args])
        if cmd == "gpt":
            Path(args[0], "gpt_main.bin").write_bytes(make_gpt(sectors=self.part_size // SS))
        elif cmd == "w":
            part_name, img_path = args[0], args[1]
            raw = Path(img_path).read_bytes()
            if raw.startswith(b"\x3a\xff\x26\xed"):
                written = bytearray(unsparse_onto(self.flash[part_name], raw))
            else:
                written = bytearray(self.flash[part_name])
                written[:len(raw)] = raw
            if self.corrupt_offset is not None:
                written[self.corrupt_offset] ^= 0xFF
            self.flash[part_name] = bytes(written)
        elif cmd == "r":
            part_name, out_path = args[0], args[1]
            data = self.flash[part_name]
            if "--offset" in args:
                off = int(args[args.index("--offset") + 1], 0)
                length = int(args[args.index("--length") + 1], 0)
                data = data[off:off + length]
            Path(out_path).write_bytes(data)
        return subprocess.CompletedProcess(argv, 0, "CPU: MT6769(Helio)\nHW code: 0x707\n")


def test_sparse_parser_validates_all_chunk_types_and_ignores_dont_care(tmp_path: Path) -> None:
    raw_blk = bytes(range(256)) * (BLK // 256)
    fill_word = b"\x12\x34\x56\x78"
    sp = build_sparse([
        (CHUNK_TYPE_RAW, 1, raw_blk),
        (CHUNK_TYPE_DONT_CARE, 2, b""),
        (CHUNK_TYPE_FILL, 1, fill_word),
        (CHUNK_TYPE_CRC32, 0, b"\x00\x00\x00\x00"),
    ])
    sp_file = tmp_path / "super.img"
    sp_file.write_bytes(sp)
    assert is_sparse_file(str(sp_file))
    info = parse_sparse_image(str(sp_file))
    assert info.unpacked_size == 4 * BLK
    assert len(info.segments) == 2

    # Existing flash holds 0xCC in DONT_CARE blocks; verify must still succeed!
    flash_raw = unsparse_onto(b"\xcc" * (4 * BLK), sp)
    raw_file = tmp_path / "readback.bin"
    raw_file.write_bytes(flash_raw)
    verify_sparse_against_raw(str(sp_file), str(raw_file))

    # Corrupting a single byte in the FILL region must fail verification!
    bad = bytearray(flash_raw)
    bad[3 * BLK + 17] ^= 0x01
    raw_file.write_bytes(bytes(bad))
    with pytest.raises(SparseImageError, match="mismatch"):
        verify_sparse_against_raw(str(sp_file), str(raw_file))


def test_mtk_backend_flashes_and_verifies_valid_sparse_image(tmp_path: Path) -> None:
    part_size = 8 * BLK  # 32 KiB
    fake = SparseFakeMtk(part_size=part_size)
    raw_blk = b"SUPER_PAYLOAD" + b"\x5a" * (BLK - 13)
    sp = build_sparse([
        (CHUNK_TYPE_RAW, 2, raw_blk * 2),
        (CHUNK_TYPE_DONT_CARE, 3, b""),
        (CHUNK_TYPE_FILL, 1, b"\xde\xad\xbe\xef"),
    ])
    img = tmp_path / "super.img"
    img.write_bytes(sp)

    backend = MtkBackend(["mtk"], str(tmp_path / "work"), allow_write=True, run=fake)
    engine = MtkEngine(backend)
    parts = [Partition("super", 0, part_size, 0, "EMMC_USER", True, "super.img")]
    res = engine.flash(parts, ["super"], str(tmp_path), lambda *a: None, platform="MT6768")
    assert res.ok and res.written == ["super"]

    # Corrupting a written byte on flash must fail sparse verification
    fake.corrupt_offset = 5 * BLK + 4
    res_bad = engine.flash(parts, ["super"], str(tmp_path), lambda *a: None, platform="MT6768")
    assert not res_bad.ok and "verification failed" in res_bad.error


def test_mtk_backend_uses_slice_verification_for_large_sparse_partitions(tmp_path: Path, monkeypatch) -> None:
    import sryatool.engines.mtk_backend as mb

    monkeypatch.setattr(mb, "_SPARSE_FULL_READBACK_LIMIT", 4 * BLK)
    part_size = 8 * BLK
    fake = SparseFakeMtk(part_size=part_size)
    sp = build_sparse([
        (CHUNK_TYPE_RAW, 1, b"A" * BLK),
        (CHUNK_TYPE_DONT_CARE, 4, b""),
        (CHUNK_TYPE_FILL, 1, b"\x11\x22\x33\x44"),
    ])
    img = tmp_path / "super.img"
    img.write_bytes(sp)

    backend = MtkBackend(["mtk"], str(tmp_path / "work"), allow_write=True, run=fake)
    assert backend.write_partition("super", str(img), part_size, lambda *a: None) is True
    read_calls = [c for c in fake.calls if c[0] == "r"]
    assert len(read_calls) == 2  # only RAW + FILL segments read, DONT_CARE skipped!
    assert all("--offset" in c and "--length" in c for c in read_calls)


def test_mtk_backend_rejects_sparse_unpacked_larger_than_partition(tmp_path: Path) -> None:
    part_size = 4 * BLK
    fake = SparseFakeMtk(part_size=part_size)
    # File itself is tiny (just header + FILL chunk), but unpacked size is 8 * BLK > 4 * BLK!
    sp = build_sparse([(CHUNK_TYPE_FILL, 8, b"\x00\x00\x00\x00")])
    img = tmp_path / "super.img"
    img.write_bytes(sp)
    backend = MtkBackend(["mtk"], str(tmp_path / "work"), allow_write=True, run=fake)
    with pytest.raises(MtkError, match="sparse"):
        backend.write_partition("super", str(img), part_size, lambda *a: None)
    assert not any(c[0] == "w" for c in fake.calls)


_FAKE_INTERACTIVE_SPD = r"""
import os, sys
from pathlib import Path

log_file = Path(os.environ["FAKE_SPD_LOG"])
with log_file.open("a", encoding="utf-8") as f:
    f.write("START\n")

if os.environ.get("FAKE_SPD_FAIL"):
    sys.stdout.write("ERR: FDL2 handshake failed\n")
    sys.exit(2)

flash = {
    "persist": bytearray(b"\x22" * (128 * 1024)),
    "cache": bytearray(b"\x33" * (128 * 1024)),
}
xml = '<Partitions><Partition id="l_fixnv1" size="1"/><Partition id="persist" size="1"/><Partition id="cache" size="1"/></Partitions>'

for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    with log_file.open("a", encoding="utf-8") as f:
        f.write(f"CMD:{line}\n")
    parts = line.split()
    cmd = parts[0]
    if cmd == "partition_list":
        Path(parts[1]).write_text(xml, encoding="utf-8")
    elif cmd == "erase_part":
        name = parts[1].lower()
        flash[name] = bytearray(b"\x00" * len(flash[name]))
    elif cmd == "read_part":
        name, off, length, out = parts[1].lower(), int(parts[2], 0), int(parts[3], 0), parts[4]
        Path(out).write_bytes(bytes(flash[name][off:off + length]))
    elif cmd in ("reset", "exit"):
        if cmd == "exit":
            break
"""

def test_spd_maintenance_wipe_runs_in_one_single_interactive_process(tmp_path: Path, monkeypatch) -> None:
    script = tmp_path / "fake_spd.py"
    script.write_text(_FAKE_INTERACTIVE_SPD, encoding="utf-8")
    trace_log = tmp_path / "spd_runs.log"
    monkeypatch.setenv("FAKE_SPD_LOG", str(trace_log))

    fdl1, fdl2 = tmp_path / "fdl1.bin", tmp_path / "fdl2.bin"
    fdl1.write_bytes(b"RAW_FDL1")
    fdl2.write_bytes(b"RAW_FDL2")

    backend = SpdBackend(
        [sys.executable, str(script)],
        str(tmp_path / "work"),
        fdl1=str(fdl1),
        fdl1_addr="0x65000800",
        fdl2=str(fdl2),
        fdl2_addr="0x9efffe00",
        allow_write=True,
    )
    service = MaintenanceService(SimpleNamespace(spd=SpdEngine(backend)), poll_interval=0.01)
    service.on_event(Connected(DeviceMode.SPD_DOWNLOAD, 0x1782, 0x4D00))

    profile = Profile("spd_erase_frp", "FRP", "Desc", "spd", "erase", target_partitions=("persist", "frp"))
    phases, lines = [], []
    result = service.run(
        profile, "", CancelToken(), lines.append, lambda _p: None, phases.append, wait_timeout=5
    )
    assert result.ok, lines
    assert phases == ["waiting", "running"]

    events = trace_log.read_text(encoding="utf-8").splitlines()
    # Prove ONE single spd_dump OS process executed partition_list + erase_part + read_part + reset + exit!
    assert events.count("START") == 1
    assert any(e.startswith("CMD:partition_list ") for e in events)
    assert "CMD:erase_part persist" in events
    assert not any("frp" in e for e in events)  # missing partition safely skipped!
    assert any(e.startswith("CMD:read_part persist 0 ") for e in events)
    assert "CMD:reset" in events


def test_spd_single_session_skips_erase_if_no_target_partition_exists(tmp_path: Path, monkeypatch) -> None:
    script = tmp_path / "fake_spd.py"
    script.write_text(_FAKE_INTERACTIVE_SPD, encoding="utf-8")
    trace_log = tmp_path / "spd_runs.log"
    monkeypatch.setenv("FAKE_SPD_LOG", str(trace_log))

    fdl1, fdl2 = tmp_path / "fdl1.bin", tmp_path / "fdl2.bin"
    fdl1.write_bytes(b"RAW_FDL1")
    fdl2.write_bytes(b"RAW_FDL2")

    backend = SpdBackend(
        [sys.executable, str(script)],
        str(tmp_path / "work"),
        fdl1=str(fdl1),
        fdl2=str(fdl2),
        allow_write=True,
    )
    service = MaintenanceService(SimpleNamespace(spd=SpdEngine(backend)), poll_interval=0.01)
    service.on_event(Connected(DeviceMode.SPD_DOWNLOAD, 0x1782, 0x4D00))

    profile = Profile("spd_frp_only", "FRP", "Desc", "spd", "erase", target_partitions=("frp",))
    lines = []
    result = service.run(
        profile, "", CancelToken(), lines.append, lambda _p: None, lambda _ph: None, wait_timeout=5
    )
    assert not result.ok
    events = trace_log.read_text(encoding="utf-8").splitlines()
    assert events.count("START") == 1
    assert not any(e.startswith("CMD:erase_part") for e in events)


def test_spd_single_session_surfaces_real_error_instead_of_masking_as_skipped(tmp_path: Path, monkeypatch) -> None:
    script = tmp_path / "fake_spd.py"
    script.write_text(_FAKE_INTERACTIVE_SPD, encoding="utf-8")
    trace_log = tmp_path / "spd_runs.log"
    monkeypatch.setenv("FAKE_SPD_LOG", str(trace_log))
    monkeypatch.setenv("FAKE_SPD_FAIL", "1")

    fdl1, fdl2 = tmp_path / "fdl1.bin", tmp_path / "fdl2.bin"
    fdl1.write_bytes(b"RAW_FDL1")
    fdl2.write_bytes(b"RAW_FDL2")

    backend = SpdBackend(
        [sys.executable, str(script)],
        str(tmp_path / "work"),
        fdl1=str(fdl1),
        fdl2=str(fdl2),
        allow_write=True,
    )
    service = MaintenanceService(SimpleNamespace(spd=SpdEngine(backend)), poll_interval=0.01)
    service.on_event(Connected(DeviceMode.SPD_DOWNLOAD, 0x1782, 0x4D00))

    profile = Profile("spd_erase_frp", "FRP", "Desc", "spd", "erase", target_partitions=("persist", "frp"))
    lines = []
    result = service.run(
        profile, "", CancelToken(), lines.append, lambda _p: None, lambda _ph: None, wait_timeout=5
    )
    assert not result.ok
    joined = "\n".join(lines)
    assert "FDL2 handshake failed" in joined or "could not read SPD partition table" in joined
