"""What MtkBackend relies on, checked against the pinned mtkclient's own code.

No phone and no USB: its flash reader is replaced. Skipped where mtkclient is not
installed; the Windows build runs it. If it fails after a new pin, fix the backend.
"""

import io
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from test_mtk_backend import SIZE, make_gpt

from sryatool.engines.mtk_backend import parse_gpt

# Importing mtkclient takes over sys.stdout, which would break pytest's capture.
streams = sys.stdout, sys.stderr
sys.stdout, sys.stderr = (io.TextIOWrapper(io.BytesIO(), "utf-8") for _ in streams)
try:
    from mtkclient.Library.DA.mtk_da_handler import DaHandler
    from mtkclient.Library.DA.mtk_daloader import DAloader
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
