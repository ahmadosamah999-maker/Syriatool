"""Tests for the MTK chip-table sync script's pure logic (no mtkclient needed)."""
import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "sync_mtk_chips",
    Path(__file__).resolve().parent.parent / "scripts" / "sync_mtk_chips.py")
sync = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(sync)


def test_names_for_matches_the_contract_rule():
    assert sync.names_for("MT6797/MT6767") == {"MT6797", "MT6767"}
    assert sync.names_for("mt6753") == {"MT6753"}
    # only MT#### tokens are extracted; a bare "/6769" is not a separate chip
    assert sync.names_for("MT6768/6769") == {"MT6768"}
    assert sync.names_for("/6589") == {"MT6589"}       # mtkclient quirk fixup
    assert sync.names_for("Generic BROM") == set()      # no MT#### token


def test_render_is_sorted_and_handles_single_name_tuple():
    block = sync.render_platforms({0x0707: {"MT6769", "MT6768"}, 0x0337: {"MT6753"}})
    assert block.startswith("_PLATFORMS: dict[int, tuple[str, ...]] = {")
    assert '    0x0337: ("MT6753",),' in block           # single name -> trailing comma
    assert '    0x0707: ("MT6768", "MT6769"),' in block   # sorted names
    # codes are emitted in ascending order
    assert block.index("0x0337") < block.index("0x0707")
    assert block.rstrip().endswith("}")


def test_splice_replaces_only_the_platforms_block():
    source = (
        '"""chips."""\n\n'
        "import re\n\n"
        '_PLATFORMS: dict[int, tuple[str, ...]] = {\n'
        '    0x0001: ("MT0001",),\n'
        "}\n\n"
        "def platforms_of(code):\n    return _PLATFORMS.get(code, ())\n")
    new_block = sync.render_platforms({0x0707: {"MT6769"}})
    out = sync.splice_platforms(source, new_block)
    assert "MT0001" not in out                 # old block gone
    assert '0x0707: ("MT6769",),' in out       # new block in
    assert "def platforms_of(code):" in out    # rest of the file preserved
    assert "import re" in out


def test_splice_errors_when_block_missing():
    with pytest.raises(ValueError):
        sync.splice_platforms("no platforms table here\n", "x")


def test_parse_brom_config_extracts_hwcode_names_from_text():
    text = (
        "some_other = {\n"
        "    0x6588: chipconfig(name=\"MT6588\"),\n"   # NOT in hwconfig block
        "}\n\n"
        "hwconfig = {\n"
        "    0x571: Chipconfig(  # var1\n"
        "        var1=0xA,\n"
        "        name=\"MT0571\"),\n"
        "    0x992: Chipconfig(\n"
        "        name=\"MT6880/MT6890 Modem\"),\n"
        "    0x0: Chipconfig(\n"
        "        name=\"\"),\n"                          # empty -> dropped
        "    0x707: Chipconfig(\n"
        "        name=\"ELBRUS/MT6769\"),\n"
        "}\n"
        "trailer = 1\n")
    mapping = sync.parse_brom_config(text)
    assert mapping == {0x571: {"MT0571"},
                       0x992: {"MT6880", "MT6890"},
                       0x707: {"MT6769"}}
    assert 0x6588 not in mapping   # the earlier non-hwconfig dict is ignored
    assert 0x0 not in mapping      # empty-name entry dropped
