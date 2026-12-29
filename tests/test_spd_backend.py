"""Strict tests for SpdBackend (over a fake spd_dump) and SpdEngine integration."""

import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from sryatool.engines.mtk_engine import ReadCancelled
from sryatool.engines.spd_backend import (
    SpdBackend,
    SpdError,
    normalize_hex_addr,
    parse_partition_text,
    parse_partition_xml,
)
from sryatool.engines.spd_engine import SpdEngine

SAMPLE_XML = """<Partitions>
  <Partition id="l_fixnv1" size="1"/>
  <Partition id="persist" size="1"/>
  <Partition id="cache" size="2"/>
  <Partition id="userdata" size="16"/>
  <Partition id="metadata" size="4"/>
  <Partition id="misc" size="1"/>
</Partitions>
"""


class FakeSpdDump:
    """Simulates spd_dump CLI: partition_list, r, erase_part, read_part."""

    def __init__(self, blank=b"\x00"):
        self.blank = blank
        self.calls = []
        self.flash = {
            "l_fixnv1": b"NVDATA" + b"\x11" * (1024 * 1024 - 6),
            "persist": b"FRP_LOCK" + b"\x22" * (1024 * 1024 - 8),
            "cache": b"\x33" * (2 * 1024 * 1024),
            "userdata": b"\x44" * (16 * 1024 * 1024),
            "metadata": b"\x55" * (4 * 1024 * 1024),
            "misc": b"\x66" * (1024 * 1024),
        }
        self.ignore_erase = False
        self.short_read = False

    def __call__(self, argv, **kwargs):
        idx = argv.index("exec") + 1
        actions = argv[idx:]
        cmd = actions[0]
        self.calls.append(actions)
        if cmd == "partition_list":
            Path(actions[1]).write_text(SAMPLE_XML, encoding="utf-8")
            return subprocess.CompletedProcess(argv, 0, "Chip: Unisoc T603\n", "")
        if cmd == "r":
            name, out_path = actions[1], actions[2]
            data = self.flash[name.lower()]
            Path(out_path).write_bytes(data[:-10] if self.short_read else data)
            return subprocess.CompletedProcess(argv, 0, "read ok\n", "")
        if cmd == "erase_part":
            name = actions[1].lower()
            if not self.ignore_erase:
                self.flash[name] = self.blank * len(self.flash[name])
            return subprocess.CompletedProcess(argv, 0, "erase ok\n", "")
        if cmd == "read_part":
            name, offset, length, out_path = (
                actions[1].lower(), int(actions[2], 0), int(actions[3], 0), actions[4]
            )
            Path(out_path).write_bytes(self.flash[name][offset:offset + length])
            return subprocess.CompletedProcess(argv, 0, "read_part ok\n", "")
        return subprocess.CompletedProcess(argv, 1, "unknown command", "")


def make_backend(tmp_path, fake=None, allow_write=True):
    fdl1 = tmp_path / "fdl1.bin"
    fdl2 = tmp_path / "fdl2.bin"
    fdl1.write_bytes(b"FDL1")
    fdl2.write_bytes(b"FDL2")
    return SpdBackend(
        ["spd_dump"],
        str(tmp_path / "work"),
        fdl1=str(fdl1),
        fdl1_addr="0x65000800",
        fdl2=str(fdl2),
        fdl2_addr="0x9efffe00",
        allow_write=allow_write,
        run=fake or FakeSpdDump(),
    )


def test_parse_xml_and_text_tables():
    xml_table = parse_partition_xml(SAMPLE_XML)
    assert "l_fixnv1" in xml_table and "persist" in xml_table
    assert xml_table["cache"][1] == 2 * 1024 * 1024

    stdout = "  0 l_fixnv1  1M\n  1 persist   2M\n  2 userdata  64M\n"
    txt_table = parse_partition_text(stdout)
    assert set(txt_table) == {"l_fixnv1", "persist", "userdata"}


def test_missing_fdl_or_bad_address_stops_before_device(tmp_path):
    fake = FakeSpdDump()
    backend = SpdBackend(["spd_dump"], str(tmp_path / "w"), run=fake)
    with pytest.raises(SpdError, match="FDL1"):
        backend.list_partitions()
    assert fake.calls == []
    with pytest.raises(SpdError, match="invalid FDL"):
        normalize_hex_addr("not-hex")


def test_read_info_and_nv_backup_succeed_with_writing_locked(tmp_path):
    fake = FakeSpdDump()
    engine = SpdEngine(make_backend(tmp_path, fake, allow_write=False))
    info = engine.read_info()
    assert info.chipset == "Unisoc T603" and "6 partitions" in info.storage

    parts = engine.list_partitions()
    res = engine.backup(parts, ["l_fixnv1"], str(tmp_path / "bk"), lambda *a: None)
    assert res.ok and len(res.saved) == 1
    assert Path(res.saved[0]).read_bytes().startswith(b"NVDATA")


def test_short_read_fails_backup(tmp_path):
    fake = FakeSpdDump()
    fake.short_read = True
    engine = SpdEngine(make_backend(tmp_path, fake))
    parts = engine.list_partitions()
    res = engine.backup(parts, ["l_fixnv1"], str(tmp_path / "bk"), lambda *a: None)
    assert not res.ok and "short read" in res.error


@pytest.mark.parametrize("blank", [b"\x00", b"\xff"])
def test_erase_persist_frp_verifies_blank(tmp_path, blank):
    fake = FakeSpdDump(blank=blank)
    engine = SpdEngine(make_backend(tmp_path, fake, allow_write=True))
    res = engine.wipe(["persist", "frp"], lambda *a: None)
    assert res.ok and res.erased == ["persist"] and res.skipped == ["frp"]


def test_erase_that_leaves_data_raises_failure(tmp_path):
    fake = FakeSpdDump()
    fake.ignore_erase = True
    engine = SpdEngine(make_backend(tmp_path, fake, allow_write=True))
    res = engine.wipe(["persist"], lambda *a: None)
    assert not res.ok and "non-blank" in res.error


@pytest.mark.parametrize("name", ["splloader", "uboot", "l_fixnv1", "fixnv2", "prodnv"])
def test_protected_spd_partitions_never_erased(tmp_path, name):
    fake = FakeSpdDump()
    backend = make_backend(tmp_path, fake, allow_write=True)
    with pytest.raises(SpdError, match="not allowed"):
        backend.erase_partition(name, lambda *a: None)
    assert fake.calls == []


def test_writing_locked_refuses_erase_until_enabled(tmp_path):
    fake = FakeSpdDump()
    backend = make_backend(tmp_path, fake, allow_write=False)
    with pytest.raises(SpdError, match="disabled"):
        backend.erase_partition("cache", lambda *a: None)
    backend.set_writing_enabled(True)
    assert backend.erase_partition("cache", lambda *a: None) is True


def test_waiting_spd_read_can_be_cancelled(tmp_path):
    fdl1, fdl2 = tmp_path / "f1.bin", tmp_path / "f2.bin"
    fdl1.write_bytes(b"1")
    fdl2.write_bytes(b"2")
    backend = SpdBackend(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        str(tmp_path / "w"),
        fdl1=str(fdl1),
        fdl2=str(fdl2),
    )
    threading.Timer(0.5, backend.cancel_read).start()
    started = time.monotonic()
    with pytest.raises(ReadCancelled):
        backend.list_partitions()
    assert time.monotonic() - started < 10
