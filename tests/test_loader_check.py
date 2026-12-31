import importlib.util
from pathlib import Path

import pytest

_SOURCE = Path(__file__).parents[1] / "packaging" / "loader_check.py"
_SPEC = importlib.util.spec_from_file_location("loader_check", _SOURCE)
loader_check = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(loader_check)


def build(tmp_path, *files):
    for name in files:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    return str(tmp_path)


@pytest.mark.parametrize("name", [
    "_internal/mtkclient/Library/Exploit/test/DA_BR.bin",
    "_internal/mtkclient/Library/Exploit/test/MT6886_NOTHING_0.bin",
    "_internal/other/MTK_DA_V5.bin",
    "_internal/other/preloader_k69.bin",
    "_internal/other/SomeLoader.dat",
])
def test_loader_files_are_found(tmp_path, name):
    assert loader_check.find_loaders(build(tmp_path, name)) == [name]


@pytest.mark.parametrize("name", [
    "_internal/mtkclient/Loader/MTK_AllInOne_DA.bin",
    "_internal/mtkclient/Loader/Preloader/preloader_a145.bin",
])
def test_builtin_mtkclient_loader_pack_is_allowed(tmp_path, name):
    assert loader_check.find_loaders(build(tmp_path, name)) == []


def test_code_and_payloads_are_not_loaders(tmp_path):
    out = build(tmp_path, "Syriatool.exe",
                "_internal/mtkclient/Library/DA/mtk_daloader.py",
                "_internal/mtkclient/payloads/generic_preloader_dump_payload.bin",
                "_internal/mtkclient/payloads/da_x.bin",
                "_internal/mtkclient/payloads/da_xml.bin",
                "_internal/mtkclient/payloads/da_xml_64.bin")
    assert loader_check.find_loaders(out) == []


def test_missing_output_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        loader_check.find_loaders(str(tmp_path / "nothing"))


def test_curated_custom_loaders_in_internal_loaders_are_allowed(tmp_path):
    out = build(
        tmp_path,
        "_internal/loaders/compatibility.json",
        "_internal/loaders/README.txt",
        "_internal/loaders/MT6765/DA.bin",
        "_internal/loaders/auth_sv5.auth",
    )
    assert loader_check.find_loaders(out) == []


def test_shipped_index_accepts_verified_da_and_rejects_missing_or_corrupt(tmp_path):
    loaders = tmp_path / "_internal" / "loaders"
    (loaders / "MT6765").mkdir(parents=True)
    index = loaders / "compatibility.json"
    index.write_text('{"entries": []}', encoding="utf-8")
    assert loader_check.index_problems(str(tmp_path)) == []

    index.write_text('{"entries": [{"hw_code": "0x766", "da": "MT6765/DA.bin"}]}', encoding="utf-8")
    assert loader_check.index_problems(str(tmp_path))  # missing DA fails build

    (loaders / "MT6765" / "DA.bin").write_bytes(b"corrupt")
    assert loader_check.index_problems(str(tmp_path))  # non-DA file fails build

    (loaders / "MT6765" / "DA.bin").write_bytes(b"MTK_DOWNLOAD_AGENT" + b"\0" * 64)
    assert loader_check.index_problems(str(tmp_path)) == []  # verified DA passes


def test_a_build_without_the_index_is_a_problem(tmp_path):
    assert loader_check.index_problems(str(tmp_path))
