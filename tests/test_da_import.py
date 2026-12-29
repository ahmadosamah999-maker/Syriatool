"""Importing a folder of DA files into the loaders library."""

import json

import pytest

from sryatool.core.loaders import (
    ImportResult,
    LoaderError,
    find_entry,
    import_da_folder,
    is_da_file,
    load_index,
)
from sryatool.ui.present import import_summary

DA = b"MTK_DOWNLOAD_AGENT" + b"\x00" * 64
PRELOADER = b"\x00\x10MTK_BLOADER_INFO_v01" + b"\x00" * 40
MT6765 = 0x766


def put(folder, relative, content=DA):
    path = folder / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def index_path(loaders):
    return str(loaders / "compatibility.json")


def test_a_da_in_a_chip_folder_is_copied_and_registered(tmp_path):
    src, loaders = tmp_path / "src", tmp_path / "loaders"
    put(src, "MT6765/myda.bin")
    result = import_da_folder(str(src), str(loaders))
    assert result.added == [("MT6765/myda.bin", "MT6765")]
    assert (loaders / "MT6765" / "myda.bin").read_bytes() == DA
    entry = find_entry(load_index(index_path(loaders)), MT6765)
    assert entry is not None and entry.files["da"].endswith("myda.bin")


def test_the_chip_can_come_from_the_file_name(tmp_path):
    src, loaders = tmp_path / "src", tmp_path / "loaders"
    put(src, "loose/DA_MT6768.bin")
    result = import_da_folder(str(src), str(loaders))
    assert result.added == [("MT6768/DA_MT6768.bin", "MT6768")]


def test_a_da_with_no_chip_in_its_name_is_unidentified(tmp_path):
    src, loaders = tmp_path / "src", tmp_path / "loaders"
    put(src, "random/DA.bin")
    result = import_da_folder(str(src), str(loaders))
    assert result.added == [] and result.unidentified == ["random/DA.bin"]
    assert not (loaders / "compatibility.json").exists()  # nothing written


def test_files_that_are_not_da_are_ignored(tmp_path):
    src, loaders = tmp_path / "src", tmp_path / "loaders"
    put(src, "notes.txt", b"hello")
    put(src, "MT6765/p.bin", PRELOADER)  # a preloader is not a DA
    result = import_da_folder(str(src), str(loaders))
    assert result.added == [] and result.not_da == 2
    assert not is_da_file(str(src / "MT6765" / "p.bin"))


def test_one_da_per_chip_the_second_is_skipped(tmp_path):
    src, loaders = tmp_path / "src", tmp_path / "loaders"
    put(src, "MT6765/a.bin")
    put(src, "MT6765/b.bin")
    result = import_da_folder(str(src), str(loaders))
    assert len(result.added) == 1 and len(result.skipped) == 1
    # Only one DA per chip, so the index never becomes ambiguous.
    assert find_entry(load_index(index_path(loaders)), MT6765) is not None


def test_a_da_named_for_two_chips_makes_an_entry_for_each(tmp_path):
    src, loaders = tmp_path / "src", tmp_path / "loaders"
    put(src, "MT6765_MT6768/da.bin")
    result = import_da_folder(str(src), str(loaders))
    assert {platform for _, platform in result.added} == {"MT6765", "MT6768"}


@pytest.mark.parametrize("names", [
    ("MT6768_MT6769/da.bin",), ("MT6768/a.bin", "MT6769/b.bin")])
def test_two_names_of_one_chip_make_one_entry(tmp_path, names):
    src, loaders = tmp_path / "src", tmp_path / "loaders"
    for name in names:
        put(src, name)
    import_da_folder(str(src), str(loaders))
    entries = load_index(index_path(loaders))
    assert len(entries) == 1 and find_entry(entries, 0x707) is not None


def test_an_index_with_a_typing_mistake_is_not_replaced(tmp_path):
    src, loaders = tmp_path / "src", tmp_path / "loaders"
    loaders.mkdir()
    index = loaders / "compatibility.json"
    index.write_text('{"entries": [{"hw_code": "0x707", "da": "mine.bin"},]}', encoding="utf-8")
    before = index.read_bytes()
    put(src, "MT6765/a.bin")
    with pytest.raises(LoaderError):
        import_da_folder(str(src), str(loaders))
    assert index.read_bytes() == before


def test_existing_entries_are_kept_and_never_duplicated(tmp_path):
    src, loaders = tmp_path / "src", tmp_path / "loaders"
    (loaders / "MT6765").mkdir(parents=True)
    (loaders / "MT6765" / "old.bin").write_bytes(DA)
    (loaders / "compatibility.json").write_text(
        json.dumps({"entries": [
            {"platform": "MT6765", "da": "MT6765/old.bin", "note": "mine"}]}),
        encoding="utf-8")
    put(src, "MT6765/new.bin")  # same chip -> skipped
    put(src, "MT6768/new.bin")  # new chip -> added
    result = import_da_folder(str(src), str(loaders))
    assert "MT6765/new.bin" in result.skipped
    entries = json.loads(
        (loaders / "compatibility.json").read_text(encoding="utf-8"))["entries"]
    assert entries[0] == {"platform": "MT6765", "da": "MT6765/old.bin", "note": "mine"}
    assert any(entry["platform"] == "MT6768" for entry in entries)


def test_a_chip_already_covered_by_its_hw_code_is_left_alone(tmp_path):
    src, loaders = tmp_path / "src", tmp_path / "loaders"
    (loaders / "x").mkdir(parents=True)
    (loaders / "x" / "da.bin").write_bytes(DA)
    (loaders / "compatibility.json").write_text(
        json.dumps({"entries": [{"hw_code": "0x766", "da": "x/da.bin"}]}),
        encoding="utf-8")
    put(src, "MT6765/new.bin")
    result = import_da_folder(str(src), str(loaders))
    assert result.added == [] and result.skipped == ["MT6765/new.bin"]


def test_importing_the_same_folder_twice_adds_nothing_the_second_time(tmp_path):
    src, loaders = tmp_path / "src", tmp_path / "loaders"
    put(src, "MT6765/a.bin")
    import_da_folder(str(src), str(loaders))
    second = import_da_folder(str(src), str(loaders))
    assert second.added == [] and second.skipped == ["MT6765/a.bin"]


def test_the_summary_reads_well(tmp_path):
    result = ImportResult(
        added=[("MT6765/a.bin", "MT6765"), ("MT6768/b.bin", "MT6768")],
        skipped=["MT6765/c.bin"], unidentified=["x/da.bin"], not_da=3)
    text = import_summary(result)
    assert "MT6765" in text and "MT6768" in text and "x/da.bin" in text
    assert import_summary(ImportResult())  # says nothing was found
