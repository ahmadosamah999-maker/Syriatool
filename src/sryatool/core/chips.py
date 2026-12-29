"""Which MediaTek platforms answer with which hardware code.

Chips that share a code are the same silicon under several names, so firmware for one
name fits the others. tests/test_mtk_contract.py checks this against mtkclient's table.
"""

import re

_PLATFORMS: dict[int, tuple[str, ...]] = {
    0x0279: ("MT6797", "MT6767"),
    0x0321: ("MT6735", "MT8735"),
    0x0326: ("MT6755", "MT6750"),
    0x0335: ("MT6737", "MT6735"),
    0x0337: ("MT6753",),
    0x0507: ("MT6759",),
    0x0551: ("MT6757",),
    0x0562: ("MT6799",),
    0x0571: ("MT0571",),
    0x0598: ("MT0598",),
    0x0601: ("MT6750",),
    0x0633: ("MT6570", "MT8321"),
    0x0688: ("MT6758",),
    0x0690: ("MT6763",),
    0x0699: ("MT6739", "MT6731", "MT8765"),
    0x0707: ("MT6768", "MT6769"),
    0x0717: ("MT6761", "MT6762", "MT3369", "MT8766", "MT8761"),
    0x0725: ("MT6779",),
    0x0766: ("MT6765", "MT8768"),
    0x0788: ("MT6771", "MT8385", "MT8183", "MT8666"),
    0x0813: ("MT6785",),
    0x0816: ("MT6885", "MT6883", "MT6889", "MT6880", "MT6890"),
    0x0886: ("MT6873",),
    0x0907: ("MT6983",),
    0x0908: ("MT8696",),
    0x0930: ("MT8195",),
    0x0950: ("MT6891", "MT6893"),
    0x0959: ("MT6877", "MT8791"),
    0x0989: ("MT6833",),
    0x0992: ("MT6880", "MT6890"),
    0x0996: ("MT6853",),
    0x1066: ("MT6781",),
    0x1129: ("MT6855",),
    0x1172: ("MT6895",),
    0x1203: ("MT6897",),
    0x1208: ("MT6789", "MT8781"),
    0x1209: ("MT6835",),
    0x1229: ("MT6886",),
    0x1236: ("MT6989",),
    0x1296: ("MT6985",),
    0x1357: ("MT6991",),
    0x1375: ("MT6878",),
    0x1471: ("MT6993",),
    0x2523: ("MT2523",),
    0x2601: ("MT2601",),
    0x2625: ("MT2625",),
    0x3967: ("MT3967",),
    0x5932: ("MT5932",),
    0x6225: ("MT6225",),
    0x6226: ("MT6226",),
    0x6236: ("MT6236",),
    0x6238: ("MT6238",),
    0x6253: ("MT6253",),
    0x6255: ("MT6255",),
    0x6256: ("MT6256",),
    0x6261: ("MT6261", "MT2503"),
    0x6268: ("MT6268",),
    0x6270: ("MT6270",),
    0x6276: ("MT6276",),
    0x6280: ("MT6280",),
    0x6291: ("MT6291",),
    0x6516: ("MT6516",),
    0x6571: ("MT6571",),
    0x6572: ("MT6572",),
    0x6573: ("MT6573", "MT6260"),
    0x6575: ("MT6575", "MT8317"),
    0x6577: ("MT6577",),
    0x6580: ("MT6580",),
    0x6582: ("MT6582", "MT6574", "MT8382"),
    0x6583: ("MT6583", "MT6589"),
    0x6592: ("MT6592", "MT8392"),
    0x6595: ("MT6595",),
    0x6752: ("MT6752",),
    0x6795: ("MT6795",),
    0x6899: ("MT6899",),
    0x7682: ("MT7682",),
    0x7686: ("MT7686",),
    0x8127: ("MT8127", "MT3367"),
    0x8135: ("MT8135",),
    0x8163: ("MT8163",),
    0x8167: ("MT8167", "MT8516", "MT8362"),
    0x8168: ("MT8168", "MT6357"),
    0x8172: ("MT8173",),
    0x8176: ("MT8176",),
    0x8512: ("MT8512",),
    0x8518: ("MT8518",),
    0x8590: ("MT8590", "MT7683", "MT8521", "MT7623"),
    0x8695: ("MT8695",),
}

# Phones and tablets; the rest of the table is modems, watches and TV boxes.
_PHONE_CHIP = re.compile(r"MT(6[5-9]|8[137])\d\d")
# Unisoc chips by every name they go by. There is no table to choose files from: each
# works only with the FDL1 and FDL2 that the technician has for it.
SPD_CHIPS: tuple[tuple[str, ...], ...] = (
    ("SC7731E",), ("SC9832E",), ("SC9863A",), ("T310", "UMS312"), ("T603", "T7100"),
    ("T606", "T7200"), ("T610",), ("T612", "T7225"), ("T615", "T7250"), ("T616", "T7255"),
    ("T618",), ("T619",), ("T620", "T7280"), ("T700",), ("T740", "T7510"), ("T750",),
    ("T760", "T8100"), ("T765", "T8200"), ("T770", "T7520"), ("T820", "T9100"))


def phone_chips() -> list[tuple[int, tuple[str, ...]]]:
    """(hardware code, names) of the MediaTek chips of phones, sorted by name."""
    chips = [(code, names) for code, names in _PLATFORMS.items()
             if any(_PHONE_CHIP.fullmatch(name) for name in names)]
    return sorted(chips, key=lambda chip: chip[1])


def platforms_of(hw_code: int) -> tuple[str, ...]:
    """The names of this chip, usual one first; empty if the code is not known."""
    return _PLATFORMS.get(hw_code, ())


def codes_of(platform: str) -> frozenset[int]:
    return frozenset(code for code, names in _PLATFORMS.items() if platform in names)


def normalize_platform(text: str | None) -> str | None:
    """"mt6765_s00" -> "MT6765"; None if the text names no MediaTek platform."""
    match = re.match(r"\s*(MT\d{4})", text or "", re.IGNORECASE)
    return match.group(1).upper() if match else None


def same_chip(platform: str, hw_code: int) -> bool:
    return platform in platforms_of(hw_code)
