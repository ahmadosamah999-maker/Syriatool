from pathlib import Path

import pytest

from sryatool.scatter.parser import (
    PROTECTED_PARTITIONS,
    is_protected,
    parse_scatter,
    validate_images,
)

FIXTURE = Path(__file__).parent / "fixtures" / "sample_scatter.txt"


@pytest.fixture
def sample_scatter_text():
    return FIXTURE.read_text(encoding="utf-8")


def by_name(parts, name):
    return next(p for p in parts if p.name == name)


def write_images(directory, parts):
    for p in parts:
        (directory / p.file_name).write_bytes(b"x")


def test_parse_scatter_extracts_partitions(sample_scatter_text):
    parts = parse_scatter(sample_scatter_text)
    names = [p.name for p in parts]
    assert "boot" in names and "preloader" in names
    boot = by_name(parts, "boot")
    assert boot.is_download is True and boot.file_name == "boot.img"


def test_parse_scatter_converts_fields(sample_scatter_text):
    parts = parse_scatter(sample_scatter_text)
    assert [p.name for p in parts] == ["preloader", "pgpt", "nvram", "boot", "system"]
    boot = by_name(parts, "boot")
    assert (boot.start, boot.size, boot.index, boot.region) == (
        0x580000, 0x2000000, 3, "EMMC_USER")
    nvram = by_name(parts, "nvram")
    assert nvram.is_download is False and nvram.file_name is None


def test_parse_scatter_tolerates_invalid_yaml(sample_scatter_text):
    broken = sample_scatter_text + "\t: : not yaml [\n"
    assert parse_scatter(broken) == parse_scatter(sample_scatter_text)


@pytest.mark.parametrize("text", [
    "",
    "just some words",
    "- general: MTK_PLATFORM_CFG\n",
    "- partition_index: SYS0\n  partition_name: boot\n",
    "- partition_index: SYS0\n  partition_name: boot\n"
    "  linear_start_addr: zz\n  partition_size: 0x10\n",
    # empty required values
    "- partition_index: SYS0\n  partition_name: boot\n"
    "  linear_start_addr:\n  partition_size: 0x10\n",
    "- partition_index: SYS0\n  partition_name:\n"
    "  linear_start_addr: 0x0\n  partition_size: 0x10\n",
])
def test_parse_scatter_rejects_unusable_input(text):
    with pytest.raises(ValueError):
        parse_scatter(text)


def test_protected_partitions_flagged():
    for n in ["preloader", "nvram", "nvdata", "protect1", "protect2", "nvcfg", "proinfo", "seccfg"]:
        assert is_protected(n) is True
    assert is_protected("boot") is False


def test_protected_set_is_exact_and_case_insensitive():
    assert PROTECTED_PARTITIONS == {
        "preloader", "nvram", "nvdata", "protect1",
        "protect2", "nvcfg", "proinfo", "seccfg"}
    assert is_protected("NVRAM") and is_protected("PreLoader")


def test_validate_images_reports_missing(tmp_path, sample_scatter_text):
    parts = [p for p in parse_scatter(sample_scatter_text) if p.is_download]
    problems = validate_images(parts, str(tmp_path))  # dir empty → all missing
    assert len(problems) == len(parts)


def test_validate_images_ok_and_skips_non_download(tmp_path, sample_scatter_text):
    parts = parse_scatter(sample_scatter_text)
    write_images(tmp_path, [p for p in parts if p.is_download])
    assert validate_images(parts, str(tmp_path)) == []


def test_validate_images_reports_empty_and_oversized(tmp_path, sample_scatter_text):
    parts = parse_scatter(sample_scatter_text)
    write_images(tmp_path, [p for p in parts if p.is_download])
    (tmp_path / "boot.img").write_bytes(b"")
    preloader = by_name(parts, "preloader")
    (tmp_path / preloader.file_name).write_bytes(b"x" * (preloader.size + 1))
    problems = validate_images(parts, str(tmp_path))
    assert len(problems) == 2
    assert "preloader" in problems[0] and "larger" in problems[0]
    assert "boot" in problems[1] and "empty" in problems[1]


@pytest.mark.parametrize("file_name", [None, "../outside.img"])
def test_validate_images_rejects_absent_or_escaping_name(tmp_path, file_name, sample_scatter_text):
    boot = by_name(parse_scatter(sample_scatter_text), "boot")
    boot.file_name = file_name
    firmware = tmp_path / "fw"
    firmware.mkdir()
    (tmp_path / "outside.img").write_bytes(b"x")
    assert len(validate_images([boot], str(firmware))) == 1


@pytest.mark.parametrize("name", [
    "preloader_a", "preloader_b", "PROTECT_F", "protect_s", "PRO_INFO",
    "preloader_c", "nvram_a", "seccfg_b", "pro_info_a", "preloader_backup",
])
def test_protected_variants_flagged(name):
    assert is_protected(name) is True


@pytest.mark.parametrize("name", ["boot", "boot_a", "system", "system_b", "userdata"])
def test_normal_partitions_not_protected(name):
    assert is_protected(name) is False


def entry(index, name, marker="- "):
    return (f"{marker}partition_index: SYS{index}\n"
            f"  partition_name: {name}\n"
            f"  linear_start_addr: 0x{index}000\n"
            "  partition_size: 0x1000\n")


@pytest.mark.parametrize("text", [
    # second marker damaged: its fields must not overwrite the first entry
    entry(0, "boot") + entry(1, "system", "-"),
    entry(0, "boot") + entry(1, "system", ""),
    entry(0, "boot") + entry(1, "system", "  -"),
    # same damage in a file that only the line parser can read
    entry(0, "boot") + entry(1, "system", "") + "\t: : not yaml [\n",
    # first marker damaged: its fields must not be dropped as header lines
    entry(0, "boot", "-") + entry(1, "system"),
    # unrecognised "-" line in the layout, with no repeated key to give it away
    entry(0, "boot") + "-partition_index: SYS1\n",
    entry(0, "boot") + "- partition_idx: SYS1\n\t: : not yaml [\n",
])
def test_parse_scatter_rejects_damaged_entry(text):
    with pytest.raises(ValueError):
        parse_scatter(text)


def test_parse_lines_accepts_general_header():
    header = ("- general: MTK_PLATFORM_CFG\n  info:\n"
              "    - config_version: V1.1.2\n      platform: MT6765\n")
    text = header + entry(0, "boot") + "\t: : not yaml [\n"
    assert [p.name for p in parse_scatter(text)] == ["boot"]


@pytest.mark.parametrize("size", [0, -1])
def test_validate_images_rejects_unknown_partition_size(tmp_path, size, sample_scatter_text):
    boot = by_name(parse_scatter(sample_scatter_text), "boot")
    write_images(tmp_path, [boot])
    assert validate_images([boot], str(tmp_path)) == []  # in range passes
    boot.size = size
    problems = validate_images([boot], str(tmp_path))
    assert len(problems) == 1
    assert "boot" in problems[0] and "size unknown/invalid" in problems[0]


@pytest.mark.parametrize("name", [
    "splloader", "uboot", "fixnv1", "fixnv2", "runtimenv1", "runtimenv2", "prodnv",
    "uboot_a", "UBOOT_B", "l_fixnv1_a", "l_runtimenv1", "nr_fixnv2", "nvram",
])
def test_spd_boot_and_identity_partitions_are_protected(name):
    assert is_protected(name, "spd") is True


@pytest.mark.parametrize("name", ["cache", "userdata", "metadata", "misc", "boot", "system"])
def test_ordinary_spd_partitions_are_not_protected(name):
    assert is_protected(name, "spd") is False


def test_uboot_of_an_old_mediatek_scatter_can_still_be_flashed():
    assert is_protected("UBOOT") is False  # it is lk there; see PROTECTED_PARTITIONS
    assert is_protected("fixnv1") is True  # never an ordinary name on any platform


@pytest.mark.parametrize("text, platform", [
    ("- general: MTK_PLATFORM_CFG\n  info:\n    - config_version: V1\n      platform: MT6768\n",
     "MT6768"),
    ("platform: mt6765\r\n", "MT6765"),
    ("# platform: MT6768\n", None),
    ("- partition_index: SYS0\n", None),
    ("platform: unknown\n", None),
    ("platform: MT6768\nplatform: MT6768\n", "MT6768"),
])
def test_parse_platform(text, platform):
    from sryatool.scatter.parser import parse_platform
    assert parse_platform(text) == platform


def test_a_scatter_that_names_two_chips_is_refused():
    from sryatool.scatter.parser import parse_platform
    with pytest.raises(ValueError):
        parse_platform("platform: MT6768\nplatform: MT6765\n")


def test_the_sample_names_its_platform():
    from sryatool.scatter.parser import parse_platform
    text = (Path(__file__).parent / "fixtures" / "sample_scatter.txt").read_text()
    assert parse_platform(text) == "MT6765"
