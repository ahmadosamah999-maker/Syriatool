"""What MtkBackend relies on, checked against the pinned mtkclient's own code.

No phone and no USB: its flash reader is replaced. Skipped where mtkclient is not
installed; the Windows build runs it. If it fails after a new pin, fix the backend.
"""

import io
import json
import re
import struct
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from test_mtk_backend import SIZE, make_gpt

from sryatool import mtk_runner
from sryatool.core.chips import platforms_of
from sryatool.engines.mtk_backend import parse_gpt

# Importing mtkclient takes over sys.stdout, which would break pytest's capture.
streams = sys.stdout, sys.stderr
sys.stdout, sys.stderr = (io.TextIOWrapper(io.BytesIO(), "utf-8") for _ in streams)
try:
    from mtkclient.config.brom_config import hwconfig
    from mtkclient.config.mtk_config import MtkConfig
    from mtkclient.Library.DA.daconfig import DAconfig
    from mtkclient.Library.DA.mtk_da_handler import DaHandler
    from mtkclient.Library.DA.mtk_daloader import DAloader
    from mtkclient.Library.mtk_preloader import Preloader
    from mtkclient.Library.partition import Partition
except ImportError as exc:
    pytest.skip(f"mtkclient is not usable here: {exc}", allow_module_level=True)
finally:
    sys.stdout, sys.stderr = streams

SETTINGS = SimpleNamespace(
    gpt_num_part_entries=0, gpt_part_entry_size=0, gpt_part_entry_start_lba=0)


def phone(flash=b""):
    mtk = MagicMock()
    mtk.config.pagesize = 512
    mtk.serialportname = None
    mtk.daloader.daconfig.storage.flashsize = len(flash)
    mtk.daloader.readflash = lambda addr, length, **kwargs: flash[addr:addr + length]
    return mtk


def test_the_table_mtk_saves_is_one_we_can_read(tmp_path):
    table = bytearray(make_gpt(count=128).ljust(1024 * 1024, b"\0"))
    table[450] = 0xEE  # protective MBR: one entry, starting at sector 1
    table[454:462] = (1).to_bytes(4, "little") + b"\xff" * 4
    table[510:512] = b"\x55\xaa"
    mtk = phone(bytes(table))
    reader = Partition.__new__(Partition)
    reader.mtk, reader.config, reader.read_pmt = mtk, mtk.config, lambda: (b"", [])
    mtk.daloader.get_gpt = lambda: reader.get_gpt(SETTINGS)
    handler = MagicMock(mtk=mtk)
    DaHandler.da_gpt(handler, str(tmp_path), display=False)
    saved = [path for path in tmp_path.iterdir() if "gpt" in path.name]
    assert saved and all(path.suffix == ".bin" for path in saved)  # see _saved_tables
    layouts = parse_gpt((tmp_path / "gpt.bin").read_bytes())
    assert layouts.partitions == {"boot": SIZE, "system": SIZE}


@pytest.mark.parametrize("same_folder", [True, False])
def test_the_session_is_found_only_in_the_folder_it_was_saved_in(
        tmp_path, monkeypatch, same_folder):
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    first = work if same_folder else tmp_path / "other"  # the argument of "gpt"
    mtk = phone()
    mtk.config = SimpleNamespace(
        hwparam_path=str(first), hwcode=0x707, meid=None, socid=None, target_config={},
        chipconfig=SimpleNamespace(damode=5), iot=False)
    loader = SimpleNamespace(mtk=mtk, config=mtk.config, daconfig=SimpleNamespace(
        storage=SimpleNamespace(flashtype="emmc", flashsize=1)))
    mtk.daloader.patch = False
    DAloader.writestate(loader)
    assert (Path(first) / ".state").exists()

    later = phone()  # the next command, which has no folder argument
    later.port.cdc.connected = True
    later.reinited = False
    DaHandler.connect(MagicMock(mtk=later), later, ".")
    assert later.daloader.reinit.called is same_folder


def test_our_chip_table_agrees_with_mtk():
    for code, chip in hwconfig.items():
        names = set(re.findall(r"MT\d{4}", chip.name.upper().replace("/6589", "/MT6589")))
        assert set(platforms_of(code)) == names, hex(code)


def da_file(*hw_codes):
    """The header of a DA, listing the chips it supports."""
    head = b"MTK_DOWNLOAD_AGENT".ljust(0x68, b"\0") + struct.pack("<I", len(hw_codes))
    return head + b"".join(
        struct.pack("<HHHHHHHHHH", 0xDADA, code, 0, 0, 0, 0, 512, 0, 1, 0).ljust(0xDC, b"\0")
        for code in hw_codes)


@pytest.fixture
def connect(tmp_path, monkeypatch):
    """Connect a phone through mtkclient's own classes; only the USB part is replaced."""
    def run(hw_code, entries, da=(0x6765,), manual=None):
        (tmp_path / "da.bin").write_bytes(da_file(*da))
        (tmp_path / "pl.bin").write_bytes(b"MTK_BLOADER_INFO_v36" + bytes(64))
        index = tmp_path / "compatibility.json"
        index.write_text(json.dumps({"entries": entries}))
        config = MtkConfig()
        config.loader = manual
        mtk = MagicMock(config=config, reinited=False)
        mtk.daloader.daconfig = DAconfig(mtk=mtk, loader=manual or str(tmp_path / "none"))
        used = []
        # What the hooks wrap: identify the chip, then upload the DA.
        monkeypatch.setattr(Preloader, "init", lambda self: self.config.init_hwcode(hw_code))
        monkeypatch.setattr(DaHandler, "configure_da", lambda self, mtk: used.append(
            (mtk.daloader.daconfig.loader, mtk.config.preloader)))
        monkeypatch.setattr("mtkclient.config.payloads.PathConfig.get_loader_path",
                            lambda self: str(tmp_path / "stripped"))
        mtk_runner.install(str(index), None)
        Preloader.init(MagicMock(config=config))
        DaHandler.configure_da(MagicMock(), mtk)
        return used
    return run


ENTRY = {"hw_code": "0x766", "da": "da.bin", "preloader": "pl.bin"}


def test_the_files_for_the_chip_are_in_place_before_the_da_is_sent(connect, tmp_path, capsys):
    ((loader, preloader),) = connect(0x766, [ENTRY])
    assert loader == str(tmp_path / "da.bin") and preloader.startswith(b"MTK_BLOADER")
    assert "SryaTool files: da.bin, pl.bin" in capsys.readouterr().out


@pytest.mark.parametrize("hw_code, entries, da, code", [
    (0x707, [ENTRY], (0x6765,), "none"),
    (0x766, [ENTRY], (0x6768,), "unsupported"),
    (0x766, [{**ENTRY, "preloader": "gone.bin"}], (0x6765,), "damaged"),
    (0x766, [{**ENTRY, "models": ["A"]}, {**ENTRY, "models": ["B"]}], (0x6765,), "ambiguous"),
    (0x766, [{}], (0x6765,), "index"),
])
def test_nothing_is_sent_to_the_phone_without_a_fitting_file(
        connect, hw_code, entries, da, code):
    with pytest.raises(SystemExit, match=f"SryaTool error: {code}\\|"):
        connect(hw_code, entries, da)


def test_a_file_picked_by_hand_wins(connect, tmp_path):
    manual = tmp_path / "mine.bin"
    manual.write_bytes(da_file(0x6765))
    ((loader, preloader),) = connect(0x766, [{}], manual=str(manual))
    assert loader == str(manual) and preloader is None
