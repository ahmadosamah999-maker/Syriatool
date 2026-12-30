"""Streaming Android Sparse Image (.img) validator and read-back verifier.

Supports standard Android sparse images (magic 0xED26FF3A, v1.0) such as
``super.img`` and ``userdata.img`` without loading multi-gigabyte images into
RAM. Verifies every written RAW and FILL chunk against device read-back while
ignoring DONT_CARE chunks (whose flash contents are unspecified).
"""

from __future__ import annotations

import hashlib
import os
import struct
from collections.abc import Callable
from dataclasses import dataclass

SPARSE_MAGIC = 0xED26FF3A
SPARSE_MAGIC_BYTES = b"\x3a\xff\x26\xed"
_HEADER_FMT = "<IHHHHIIII"
_HEADER_SIZE = struct.calcsize(_HEADER_FMT)  # 28 bytes
_CHUNK_FMT = "<HHII"
_CHUNK_SIZE = struct.calcsize(_CHUNK_FMT)  # 12 bytes

CHUNK_TYPE_RAW = 0xCAC1
CHUNK_TYPE_FILL = 0xCAC2
CHUNK_TYPE_DONT_CARE = 0xCAC3
CHUNK_TYPE_CRC32 = 0xCAC4

_IO_CHUNK = 1024 * 1024  # 1 MiB streaming buffer


class SparseImageError(ValueError):
    """Raised when an Android sparse image is malformed or fails verification."""


@dataclass(frozen=True)
class SparseSegment:
    """One written output region (RAW or FILL) inside an Android sparse image."""

    kind: int  # CHUNK_TYPE_RAW or CHUNK_TYPE_FILL
    out_offset: int
    out_bytes: int
    file_offset: int = 0  # only for RAW
    fill_word: bytes = b""  # 4-byte pattern, only for FILL


@dataclass(frozen=True)
class SparseImageInfo:
    block_size: int
    total_blocks: int
    total_chunks: int
    unpacked_size: int
    segments: tuple[SparseSegment, ...]


def is_sparse_file(path: str) -> bool:
    """True if ``path`` starts with the 4-byte Android sparse magic."""
    try:
        with open(path, "rb") as handle:
            return handle.read(4) == SPARSE_MAGIC_BYTES
    except OSError:
        return False


def parse_sparse_image(path: str) -> SparseImageInfo:
    """Validate an Android sparse image header and chunk table; raise SparseImageError on damage."""
    try:
        file_size = os.path.getsize(path)
        handle = open(path, "rb")
    except OSError as exc:
        raise SparseImageError(f"cannot open sparse image: {exc}") from exc

    with handle:
        if file_size < _HEADER_SIZE:
            raise SparseImageError("truncated Android sparse header")
        hdr = handle.read(_HEADER_SIZE)
        (
            magic,
            major,
            minor,
            file_hdr_sz,
            chunk_hdr_sz,
            blk_sz,
            total_blks,
            total_chunks,
            _image_checksum,
        ) = struct.unpack(_HEADER_FMT, hdr)

        if magic != SPARSE_MAGIC:
            raise SparseImageError("not an Android sparse image")
        if major != 1 or minor != 0:
            raise SparseImageError(f"unsupported Android sparse version {major}.{minor}")
        if file_hdr_sz < _HEADER_SIZE or chunk_hdr_sz < _CHUNK_SIZE:
            raise SparseImageError("invalid Android sparse header sizes")
        if blk_sz == 0 or blk_sz % 4 != 0:
            raise SparseImageError(f"invalid Android sparse block size: {blk_sz}")
        if total_blks == 0 or total_chunks == 0:
            raise SparseImageError("empty Android sparse image")
        if file_hdr_sz > file_size:
            raise SparseImageError("truncated Android sparse header extension")

        handle.seek(file_hdr_sz)
        segments: list[SparseSegment] = []
        out_blocks = 0

        for idx in range(total_chunks):
            ch_pos = handle.tell()
            raw_ch = handle.read(_CHUNK_SIZE)
            if len(raw_ch) < _CHUNK_SIZE:
                raise SparseImageError(f"truncated Android sparse chunk header #{idx}")
            chunk_type, _reserved, chunk_sz, total_sz = struct.unpack(_CHUNK_FMT, raw_ch)
            if total_sz < chunk_hdr_sz:
                raise SparseImageError(f"invalid Android sparse chunk #{idx} total_sz={total_sz}")
            data_offset = ch_pos + chunk_hdr_sz
            data_size = total_sz - chunk_hdr_sz
            next_pos = ch_pos + total_sz
            if next_pos > file_size:
                raise SparseImageError(f"truncated Android sparse chunk #{idx} payload")

            out_offset = out_blocks * blk_sz
            out_bytes = chunk_sz * blk_sz

            if chunk_type == CHUNK_TYPE_RAW:
                if data_size != out_bytes:
                    raise SparseImageError(
                        f"Android sparse RAW chunk #{idx} size mismatch ({data_size} != {out_bytes})"
                    )
                if out_bytes > 0:
                    segments.append(
                        SparseSegment(CHUNK_TYPE_RAW, out_offset, out_bytes, file_offset=data_offset)
                    )
            elif chunk_type == CHUNK_TYPE_FILL:
                if data_size != 4:
                    raise SparseImageError(f"Android sparse FILL chunk #{idx} must have 4-byte pattern")
                handle.seek(data_offset)
                fill_word = handle.read(4)
                if out_bytes > 0:
                    segments.append(
                        SparseSegment(CHUNK_TYPE_FILL, out_offset, out_bytes, fill_word=fill_word)
                    )
            elif chunk_type == CHUNK_TYPE_DONT_CARE:
                if data_size != 0:
                    raise SparseImageError(f"Android sparse DONT_CARE chunk #{idx} has unexpected data")
            elif chunk_type == CHUNK_TYPE_CRC32:
                if chunk_sz != 0 or data_size != 4:
                    raise SparseImageError(f"invalid Android sparse CRC32 chunk #{idx}")
            else:
                raise SparseImageError(f"unknown Android sparse chunk type: 0x{chunk_type:04x}")

            out_blocks += chunk_sz
            handle.seek(next_pos)

        if out_blocks != total_blks:
            raise SparseImageError(
                f"Android sparse block count mismatch ({out_blocks} != {total_blks})"
            )

    return SparseImageInfo(
        block_size=blk_sz,
        total_blocks=total_blks,
        total_chunks=total_chunks,
        unpacked_size=total_blks * blk_sz,
        segments=tuple(segments),
    )


def _expected_segment_sha256(sparse_handle, seg: SparseSegment, rel_off: int, length: int) -> str:
    digest = hashlib.sha256()
    if seg.kind == CHUNK_TYPE_RAW:
        sparse_handle.seek(seg.file_offset + rel_off)
        remaining = length
        while remaining:
            chunk = sparse_handle.read(min(_IO_CHUNK, remaining))
            if not chunk:
                raise SparseImageError("unexpected EOF reading sparse RAW segment")
            digest.update(chunk)
            remaining -= len(chunk)
    elif seg.kind == CHUNK_TYPE_FILL:
        phase = rel_off % 4
        rotated = seg.fill_word[phase:] + seg.fill_word[:phase]
        block = rotated * (_IO_CHUNK // 4)
        remaining = length
        while remaining:
            take = min(len(block), remaining)
            digest.update(block[:take])
            remaining -= take
    else:
        raise SparseImageError(f"unsupported segment kind: 0x{seg.kind:04x}")
    return digest.hexdigest()


def _file_range_sha256(raw_handle, offset: int, length: int) -> str:
    digest = hashlib.sha256()
    raw_handle.seek(offset)
    remaining = length
    while remaining:
        chunk = raw_handle.read(min(_IO_CHUNK, remaining))
        if not chunk:
            raise SparseImageError("readback image is shorter than sparse output offset")
        digest.update(chunk)
        remaining -= len(chunk)
    return digest.hexdigest()


def verify_sparse_against_raw(sparse_path: str, raw_path: str) -> None:
    """Verify every RAW and FILL segment of ``sparse_path`` matches ``raw_path``."""
    info = parse_sparse_image(sparse_path)
    if os.path.getsize(raw_path) < info.unpacked_size:
        raise SparseImageError(
            f"readback is smaller than sparse unpacked size ({os.path.getsize(raw_path)} < {info.unpacked_size})"
        )
    with open(sparse_path, "rb") as sp_handle, open(raw_path, "rb") as raw_handle:
        for seg in info.segments:
            expected = _expected_segment_sha256(sp_handle, seg, 0, seg.out_bytes)
            actual = _file_range_sha256(raw_handle, seg.out_offset, seg.out_bytes)
            if actual != expected:
                raise SparseImageError(
                    f"sparse verification mismatch at offset {seg.out_offset:#x} ({seg.out_bytes} bytes)"
                )


def verify_sparse_with_slice_reader(
    sparse_path: str,
    read_slice: Callable[[int, int], str],
    max_slice_bytes: int = 16 * 1024 * 1024,
) -> None:
    """Verify large sparse images slice-by-slice without dumping multi-GiB partitions at once.

    ``read_slice(offset, length)`` must dump ``length`` bytes starting at ``offset``
    and return the path to a file containing those exact bytes.
    """
    info = parse_sparse_image(sparse_path)
    with open(sparse_path, "rb") as sp_handle:
        for seg in info.segments:
            rel = 0
            while rel < seg.out_bytes:
                take = min(max_slice_bytes, seg.out_bytes - rel)
                expected = _expected_segment_sha256(sp_handle, seg, rel, take)
                dump_path = read_slice(seg.out_offset + rel, take)
                with open(dump_path, "rb") as d_handle:
                    actual = _file_range_sha256(d_handle, 0, take)
                if actual != expected:
                    raise SparseImageError(
                        f"sparse verification mismatch at offset {seg.out_offset + rel:#x} ({take} bytes)"
                    )
                rel += take


def unsparse_file(sparse_path: str, out_path: str, *, chunk_bytes: int = 1024 * 1024) -> int:
    """Expand an Android sparse image into a flat raw image at ``out_path``.

    RAW segments are copied, FILL segments are written as the repeated pattern,
    and gaps (DONT_CARE) are zero-filled, matching simg2img. Returns the raw
    size written (``unpacked_size``). Streamed in ``chunk_bytes`` so multi-GiB
    partitions never load into RAM. Raises SparseImageError on a malformed image.
    """
    info = parse_sparse_image(sparse_path)
    zero = b"\x00" * chunk_bytes
    with open(sparse_path, "rb") as src, open(out_path, "wb") as dst:
        cursor = 0
        for seg in sorted(info.segments, key=lambda s: s.out_offset):
            if seg.out_offset < cursor:
                raise SparseImageError(
                    f"overlapping sparse segment at offset {seg.out_offset:#x}")
            while cursor < seg.out_offset:  # DONT_CARE gap -> zeros
                take = min(chunk_bytes, seg.out_offset - cursor)
                dst.write(zero[:take])
                cursor += take
            if seg.kind == CHUNK_TYPE_RAW:
                src.seek(seg.file_offset)
                remaining = seg.out_bytes
                while remaining:
                    take = min(chunk_bytes, remaining)
                    data = src.read(take)
                    if len(data) != take:
                        raise SparseImageError("unexpected EOF expanding RAW segment")
                    dst.write(data)
                    remaining -= take
            elif seg.kind == CHUNK_TYPE_FILL:
                pattern = seg.fill_word * (chunk_bytes // 4)
                remaining = seg.out_bytes
                while remaining:
                    take = min(len(pattern), remaining)
                    dst.write(pattern[:take])
                    remaining -= take
            cursor = seg.out_offset + seg.out_bytes
        while cursor < info.unpacked_size:  # trailing DONT_CARE -> zeros
            take = min(chunk_bytes, info.unpacked_size - cursor)
            dst.write(zero[:take])
            cursor += take
    return info.unpacked_size
