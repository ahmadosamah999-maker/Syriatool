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
    "_internal/mtkclient/Loader/x.bin",
    "_internal/mtkclient/loaders/v6/x.bin",
    "_internal/mtkclient/Loader/Preloader/x.bin",
    "_internal/mtkclient/Loader/k69v1_da.bin",
    "_internal/mtkclient/Library/Exploit/test/DA_BR.bin",
    "_internal/mtkclient/Library/Exploit/test/MT6886_NOTHING_0.bin",
    "_internal/other/MTK_DA_V5.bin",
    "_internal/other/preloader_k69.bin",
    "_internal/other/SomeLoader.dat",
])
def test_loader_files_are_found(tmp_path, name):
    assert loader_check.find_loaders(build(tmp_path, name)) == [name]


def test_code_and_payloads_are_not_loaders(tmp_path):
    out = build(tmp_path, "SryaTool.exe",
                "_internal/mtkclient/Library/DA/mtk_daloader.py",
                "_internal/mtkclient/payloads/generic_preloader_dump_payload.bin",
                "_internal/mtkclient/payloads/da_x.bin",
                "_internal/mtkclient/payloads/da_xml.bin",
                "_internal/mtkclient/payloads/da_xml_64.bin")
    assert loader_check.find_loaders(out) == []


def test_missing_output_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        loader_check.find_loaders(str(tmp_path / "nothing"))
