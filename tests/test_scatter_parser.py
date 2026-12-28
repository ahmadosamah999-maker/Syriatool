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
