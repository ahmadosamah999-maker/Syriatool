"""Settings kept between runs, and the interface language."""

from pathlib import Path

import pytest

from sryatool.core.settings import Settings, load_settings, save_settings
from sryatool.ui import strings


def test_settings_survive_a_restart(tmp_path):
    path = str(tmp_path / "new" / "settings.json")
    wanted = Settings(language="en", da_file="C:/ملفات/DA.bin", preloader_file="p.bin")
    save_settings(path, wanted)
    assert load_settings(path) == wanted


@pytest.mark.parametrize("content", [
    None, "", "not json", "[]", '{"language": "fr", "da_file": 5, "other": 1}'])
def test_missing_or_damaged_settings_give_the_defaults(tmp_path, content):
    path = tmp_path / "settings.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    assert load_settings(str(path)) == Settings()
    assert Settings().language == "en"


def test_a_failed_save_keeps_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    save_settings(str(path), Settings(da_file="old"))
    monkeypatch.setattr("sryatool.core.settings.os.replace",
                        lambda *a: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(OSError):
        save_settings(str(path), Settings(da_file="new"))
    assert load_settings(str(path)).da_file == "old"


def test_language_applies_to_every_text(monkeypatch):
    monkeypatch.setattr(strings, "_language", "ar")
    assert strings.tr("logs") == "السجل" and strings.is_rtl()
    strings.set_language("en")
    assert strings.tr("logs") == "Logs" and not strings.is_rtl()
    assert strings.tr("logs", "ar") == "السجل"


def test_the_icon_has_every_size_windows_uses():
    data = (Path(strings.__file__).parents[1] / "assets" / "icon.ico").read_bytes()
    assert data[:4] == b"\0\0\1\0"
    sizes = {data[6 + 16 * i] or 256 for i in range(data[4])}
    assert {16, 32, 48, 256} <= sizes


def test_auto_connect_is_off_until_chosen_and_must_be_a_bool(tmp_path):
    path = tmp_path / "settings.json"
    assert Settings().auto_connect is False
    save_settings(str(path), Settings(auto_connect=True))
    assert load_settings(str(path)).auto_connect is True
    path.write_text('{"auto_connect": "yes"}')
    assert load_settings(str(path)).auto_connect is False


def test_the_technicians_spd_and_google_tools_are_remembered(tmp_path):
    path = str(tmp_path / "settings.json")
    wanted = Settings(adb_file="a.exe", fastboot_file="f.exe", spd_dump_file="s.exe",
                      fdl1_file="1.bin", fdl1_addr="0x5500", fdl2_file="2.bin",
                      fdl2_addr="0x9efffe00")
    save_settings(path, wanted)
    assert load_settings(path) == wanted
