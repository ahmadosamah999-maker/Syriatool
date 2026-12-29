"""The chip table and the index of the technician's DA/preloader files."""

import hashlib
import json

import pytest

from sryatool.core.chips import normalize_platform, platforms_of, same_chip
from sryatool.core.loaders import (
    LoaderError,
    ensure_folder,
    find_entry,
    load_index,
    verify_files,
)

DA = b"MTK_DOWNLOAD_AGENT" + bytes(200)
PRELOADER = b"\0" * 64 + b"MTK_BLOADER_INFO_v36" + bytes(64)


def folder(tmp_path, *entries, files=(("da.bin", DA), ("pl.bin", PRELOADER), ("a.auth", b"x"))):
    for name, data in files:
        (tmp_path / name).write_bytes(data)
    path = tmp_path / "compatibility.json"
    path.write_text(json.dumps({"entries": list(entries)}), encoding="utf-8")
    return str(path)


def pick(path, hw_code, model=None):
    return find_entry(load_index(path), hw_code, model)


@pytest.mark.parametrize("text, platform", [
    ("MT6768", "MT6768"), ("mt6765", "MT6765"), ("MT6765_S00", "MT6765"),
    ("", None), ("SM-A145", None), (None, None)])
def test_normalize_platform(text, platform):
    assert normalize_platform(text) == platform


def test_chips_that_share_a_hw_code_are_the_same_chip():
    assert same_chip("MT6768", 0x707) and same_chip("MT6769", 0x707)
    assert not same_chip("MT6765", 0x707)
    assert not same_chip("MT6765", 0xFFFF) and platforms_of(0xFFFF) == ()


@pytest.mark.parametrize("key", [{"hw_code": "0x766"}, {"platform": "MT6765"},
                                 {"hw_code": "0x766", "platform": "mt6765"}])
def test_entry_is_found_by_hw_code_or_platform(tmp_path, key):
    path = folder(tmp_path, {**key, "da": "da.bin", "preloader": "pl.bin", "auth": "a.auth"})
    entry = pick(path, 0x766)
    assert entry.files == {"da": str(tmp_path / "da.bin"), "auth": str(tmp_path / "a.auth"),
                           "preloader": str(tmp_path / "pl.bin")}
    assert verify_files(entry) == []
    assert pick(path, 0x707) is None


def test_model_decides_between_entries_of_one_chip(tmp_path):
    path = folder(tmp_path,
                  {"hw_code": "0x766", "models": ["A"], "da": "da.bin", "preloader": "a.bin"},
                  {"hw_code": "0x766", "models": ["B"], "da": "da.bin", "preloader": "b.bin"})
    assert pick(path, 0x766, "b").models == ("B",)
    with pytest.raises(LoaderError, match="A, B") as caught:  # never a guess
        pick(path, 0x766)
    assert caught.value.code == "ambiguous"
    assert pick(path, 0x766, "C") is None


def test_an_entry_without_models_serves_the_models_not_listed(tmp_path):
    path = folder(tmp_path, {"hw_code": "0x766", "da": "da.bin"},
                  {"hw_code": "0x766", "models": ["B"], "da": "b.bin"})
    assert pick(path, 0x766, "C").models == () == pick(path, 0x766).models


@pytest.mark.parametrize("entry", [
    5, {}, {"da": "da.bin"}, {"hw_code": "0x766"}, {"hw_code": "x", "da": "da.bin"},
    {"hw_code": "0x766", "platform": "MT6768", "da": "da.bin"},  # contradict each other
    {"platform": "MT0000", "da": "da.bin"}, {"hw_code": "0x766", "da": "../da.bin"},
    {"hw_code": "0x766", "da": "/etc/da.bin"}, {"hw_code": "0x766", "da": "C:\\da.bin"},
    {"hw_code": "0x766", "da": "da.bin", "models": "A"},
    {"hw_code": "0x766", "da": "da.bin", "sha256": {"da": "12"}},
    {"hw_code": "0x766", "da": "da.bin", "sha256": {"preloader": "0" * 64}},
    {"hw_code": "0x766", "da": "da.bin", "preloder": "pl.bin"}])
def test_a_wrong_entry_rejects_the_index(tmp_path, entry):
    with pytest.raises(LoaderError) as caught:
        load_index(folder(tmp_path, entry))
    assert caught.value.code == "index" and "1" in str(caught.value)


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"entries": 5}'])
def test_a_damaged_index_is_an_error(tmp_path, text):
    path = tmp_path / "compatibility.json"
    path.write_text(text)
    with pytest.raises(LoaderError):
        load_index(str(path))


@pytest.mark.parametrize("data, word", [
    (None, "missing"), (b"", "empty"), (b"<html>404</html>", "not a DA"),
    (DA + b"changed", "sha256")])
def test_damaged_files_are_named(tmp_path, data, word):
    path = folder(tmp_path, {"hw_code": "0x766", "da": "da.bin",
                             "sha256": {"da": hashlib.sha256(DA).hexdigest().upper()}})
    assert verify_files(pick(path, 0x766)) == []
    if data is None:
        (tmp_path / "da.bin").unlink()
    else:
        (tmp_path / "da.bin").write_bytes(data)
    problems = verify_files(pick(path, 0x766))
    assert len(problems) == 1 and "da.bin" in problems[0] and word in problems[0]


def test_a_da_given_as_preloader_is_noticed(tmp_path):
    path = folder(tmp_path, {"hw_code": "0x766", "da": "da.bin", "preloader": "da.bin"})
    assert "not a preloader" in verify_files(pick(path, 0x766))[0]


def test_the_folder_is_created_once_and_never_overwritten(tmp_path):
    template = tmp_path / "template"
    template.mkdir()
    (template / "compatibility.json").write_text('{"entries": []}')
    (template / "README.txt").write_text("help")
    target = tmp_path / "user" / "loaders"
    index = ensure_folder(str(target), str(template))
    assert load_index(index) == [] and (target / "README.txt").exists()
    (target / "compatibility.json").write_text("mine")
    ensure_folder(str(target), str(template))
    assert (target / "compatibility.json").read_text() == "mine"


def test_the_shipped_index_is_valid_and_empty():
    from pathlib import Path
    assert load_index(str(Path(__file__).parents[1] / "loaders" / "compatibility.json")) == []


def test_two_plain_das_for_one_chip_do_not_block_the_phone(tmp_path):
    """Earlier imports could write both names of a chip. mtk checks the DA itself."""
    path = folder(tmp_path, {"platform": "MT6768", "da": "da.bin"},
                  {"platform": "MT6769", "da": "da.bin"})
    assert pick(path, 0x707) is not None
    path = folder(tmp_path, {"platform": "MT6768", "da": "da.bin", "preloader": "a.bin"},
                  {"platform": "MT6769", "da": "da.bin"})
    with pytest.raises(LoaderError):  # a preloader is never guessed
        pick(path, 0x707)
