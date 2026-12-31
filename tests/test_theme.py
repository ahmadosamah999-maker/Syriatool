"""Theme generation (blue/black/light) and the theme setting. Pure, no Qt."""
from sryatool.core.settings import THEMES, Settings, load_settings
from sryatool.ui import theme


def test_blue_is_the_base_unchanged():
    assert theme.stylesheet("blue") == theme._BASE == theme.STYLESHEET


def test_black_and_light_differ_and_stay_valid():
    blue, black, light = (theme.stylesheet(t) for t in ("blue", "black", "light"))
    assert black != blue and light != blue and black != light
    for qss in (black, light):
        assert "QMainWindow" in qss and len(qss) == len(blue)  # same structure, recoloured


def test_black_darkens_backgrounds_and_keeps_text_light():
    # the base dark background goes near-black; light text stays light
    assert theme._shift("0f141b", "black") < "#0f141b"          # darker
    assert theme._shift("e2e8f0", "black") == "#e2e8f0"         # text unchanged


def test_light_inverts_background_and_text():
    assert theme._shift("0f141b", "light") > "#808080"          # dark bg -> light
    assert theme._shift("e2e8f0", "light") < "#808080"          # light text -> dark


def test_unknown_theme_falls_back_to_base():
    assert theme.stylesheet("nope") == theme._BASE


def test_settings_theme_default_and_validation(tmp_path):
    assert Settings().theme == "blue"
    assert set(THEMES) == {"blue", "black", "light"}
    p = tmp_path / "s.json"
    p.write_text('{"theme": "bogus"}', encoding="utf-8")
    assert load_settings(str(p)).theme == "blue"  # invalid -> default
    p.write_text('{"theme": "light"}', encoding="utf-8")
    assert load_settings(str(p)).theme == "light"


# --- English command labels (Chimera look over the Arabic UI) ---------------
def test_cmd_follows_the_english_commands_switch():
    from sryatool.ui import strings
    strings.set_language("ar")
    try:
        strings.set_english_commands(True)
        # a key with both texts comes back English when the switch is on...
        assert strings.cmd("read_info") == strings.tr("read_info", "en")
        strings.set_english_commands(False)
        # ...and follows the Arabic UI when it is off.
        assert strings.cmd("read_info") == strings.tr("read_info")
    finally:
        strings.set_english_commands(False)


def test_settings_english_commands_default_on():
    assert Settings().english_commands is True  # Chimera look: English command labels
    assert Settings().auto_connect is False  # auto-read stays opt-in
