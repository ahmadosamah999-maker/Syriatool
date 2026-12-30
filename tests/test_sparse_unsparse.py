"""Round-trip test for sparse -> raw expansion (pure Python, no device)."""
import struct

from sryatool.core.sparse_image import (
    CHUNK_TYPE_DONT_CARE, CHUNK_TYPE_FILL, CHUNK_TYPE_RAW, unsparse_file)

_H = "<IHHHHIIII"   # magic major minor file_hdr chunk_hdr blk total_blks total_chunks csum
_C = "<HHII"         # type reserved blocks total_size


def _build_sparse(path, blk, chunks):
    """chunks: list of (type, blocks, data_bytes). Writes a valid sparse image."""
    total_blocks = sum(b for _t, b, _d in chunks)
    body = bytearray()
    for ctype, blocks, data in chunks:
        total = 12 + len(data)
        body += struct.pack(_C, ctype, 0, blocks, total) + data
    header = struct.pack(_H, 0xED26FF3A, 1, 0, 28, 12, blk, total_blocks, len(chunks), 0)
    path.write_bytes(header + bytes(body))


def test_unsparse_roundtrip_raw_fill_dontcare(tmp_path):
    blk = 4096
    raw_a = b"A" * blk
    raw_b = b"B" * blk
    fill = b"\xef\xbe\xad\xde"
    sp = tmp_path / "system.img"      # sparse on disk
    _build_sparse(sp, blk, [
        (CHUNK_TYPE_RAW, 1, raw_a),
        (CHUNK_TYPE_FILL, 1, fill),
        (CHUNK_TYPE_DONT_CARE, 1, b""),   # becomes zeros in the raw output
        (CHUNK_TYPE_RAW, 1, raw_b),
    ])
    out = tmp_path / "system.raw"
    size = unsparse_file(str(sp), str(out))
    data = out.read_bytes()

    assert size == 4 * blk
    assert len(data) == 4 * blk
    assert data[0:blk] == raw_a
    assert data[blk:2 * blk] == fill * (blk // 4)
    assert data[2 * blk:3 * blk] == b"\x00" * blk      # DONT_CARE -> zeros
    assert data[3 * blk:4 * blk] == raw_b
