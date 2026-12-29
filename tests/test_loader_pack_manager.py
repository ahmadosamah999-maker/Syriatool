from __future__ import annotations
import struct
from pathlib import Path
from sryatool.core.loader_pack_manager import LoaderPackManager, is_encrypted_pandora
from sryatool.core.mtk_da_inspector import inspect_mtk_da
from sryatool.core.pac_extractor import PAC_HEADER_SIZE, PAC_MAGIC, extract_fdl_from_pac

def _fake_da(path: Path, codes: list[int]) -> None:
    buf = bytearray(0x6C + len(codes) * 0xDC)
    buf[0:18] = b"MTK_DOWNLOAD_AGENT"
    buf[32:51] = b"MTK_AllInOne_DA_Pro"
    struct.pack_into("<III", buf, 96, 4, 0x22668899, len(codes))
    for i, c in enumerate(codes):
        struct.pack_into("<HH", buf, 0x6C + i * 0xDC, 0xDADA, c)
    path.write_bytes(bytes(buf))

def _fake_pac(path: Path, f1: bytes, f2: bytes) -> None:
    sz = 2580
    hdr = bytearray(PAC_HEADER_SIZE)
    struct.pack_into("<II", hdr, 1076, 2, PAC_HEADER_SIZE)
    struct.pack_into("<I", hdr, 2116, PAC_MAGIC)
    off = PAC_HEADER_SIZE + 2 * sz
    eb = bytearray()
    for fid, fn, data, o in [("FDL", "fdl1.bin", f1, off), ("FDL2", "fdl2.bin", f2, off + len(f1))]:
        e = bytearray(sz)
        struct.pack_into("<I", e, 0, sz)
        b1, b2 = fid.encode("utf-16-le"), fn.encode("utf-16-le")
        e[4:4+len(b1)], e[516:516+len(b2)] = b1, b2
        struct.pack_into("<I", e, 1540, len(data))
        struct.pack_into("<I", e, 1552, o)
        eb.extend(e)
    path.write_bytes(bytes(hdr) + bytes(eb) + f1 + f2)

def test_da_and_pandora(tmp_path: Path) -> None:
    da = tmp_path / "da.bin"
    _fake_da(da, [0x6572, 0x0707])
    res = inspect_mtk_da(da)
    assert res.valid and "0x0707" in res.hw_codes
    enc = tmp_path / "enc.bin"
    enc.write_bytes(b"SC" + b"\x00" * 255 + b"ustar" + b"\x00" * 250 + b"PND_SPRD")
    assert is_encrypted_pandora(enc) and not inspect_mtk_da(enc).valid

def test_pac_and_manager(tmp_path: Path) -> None:
    pac = tmp_path / "fw.pac"
    _fake_pac(pac, b"FDL1_RAW", b"FDL2_RAW")
    out = extract_fdl_from_pac(pac, tmp_path / "loaders/spd/SC9863A")
    assert Path(out["fdl1"]).read_bytes() == b"FDL1_RAW"
    root = tmp_path / "loaders"
    (root / "mtk").mkdir(parents=True); (root / "qualcomm").mkdir(parents=True)
    _fake_da(root / "mtk/da.bin", [0x0707])
    (root / "qualcomm/prog_8953.elf").write_bytes(b"\x7fELF" + b"\x00" * 64)
    mgr = LoaderPackManager(root)
    idx = mgr.scan_and_build_index()
    assert len(idx["mtk_da"]) == 1 and "SC9863A" in idx["spd"] and len(idx["qualcomm"]) == 1
    assert mgr.select_mtk_da(0x0707).name == "da.bin"
