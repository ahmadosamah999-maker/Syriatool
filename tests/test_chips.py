from sryatool.core.chips import SPD_CHIPS, phone_chips, platforms_of


def test_the_reference_lists_the_phone_chips_the_engine_knows():
    chips = dict(phone_chips())
    assert chips[0x0766][0] == "MT6765" and chips[0x0707] == ("MT6768", "MT6769")
    assert all(names == platforms_of(code) for code, names in chips.items())
    # Modems, watches and feature phones are no phones this tool serves.
    assert not {0x2523, 0x6261, 0x7682, 0x3967} & set(chips)


def test_spd_chips_are_named_once():
    names = [name for row in SPD_CHIPS for name in row]
    assert {"SC9863A", "T606", "T610"} <= set(names) and len(names) == len(set(names))
