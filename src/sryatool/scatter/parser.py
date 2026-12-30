"""MediaTek scatter file parsing, protected partitions and image checks."""

import os
import re

import yaml

from sryatool.core.chips import normalize_platform
from sryatool.core.types import Partition

# lk, sboot, tee, md1img etc. are deliberately unguarded: official firmware must flash them.
PROTECTED_PARTITIONS: frozenset[str] = frozenset({
    "preloader", "nvram", "nvdata", "protect1",
    "protect2", "nvcfg", "proinfo", "seccfg",
})
SPD_PROTECTED_PARTITIONS: frozenset[str] = frozenset({
    "splloader", "uboot", "fixnv1", "fixnv2", "runtimenv1", "runtimenv2", "prodnv",
})
QCOM_PROTECTED_PARTITIONS: frozenset[str] = frozenset({
    "modemst1", "modemst2", "fsg", "fsc", "persist", "efs1", "efs2", "efs3",
    "xbl", "xbl_config", "sbl1", "tz", "rpm", "hyp", "devinfo", "ddr", "cdt",
    "sec", "secdata", "keymaster", "aop", "qupfw", "storsec", "uefisecapp",
})
SAMSUNG_PROTECTED_PARTITIONS: frozenset[str] = frozenset({
    "efs", "sec_efs", "cpefs", "omr", "steady", "param", "nvram",
})

# A name starting with one of these is guarded ("protect" covers protect1,
# protect_f, protect_s, ...). Over-matching only asks for the dead-boot opt-in.
_PROTECTED_BASES = (
    "preloader", "protect", "nvram", "nvdata", "nvcfg", "proinfo", "seccfg",
)
# Anywhere in the name: Unisoc phones have variants such as l_fixnv1_a and nr_fixnv1.
# No other platform uses these names, so they are guarded everywhere.
_SPD_BASES = ("splloader", "fixnv", "runtimenv", "prodnv")
_QCOM_BASES = (
    "modemst", "fsg", "fsc", "persist", "efs", "xbl", "sbl1", "tz", "rpm",
    "hyp", "devinfo", "ddr", "cdt", "secdata", "keymaster", "aop", "qupfw",
    "storsec", "uefisecapp",
)
_SLOT_SUFFIXES = ("_a", "_b", "_c")
_ALIASES = {"pro_info": "proinfo"}
_REQUIRED_FIELDS = (
    "partition_name", "partition_index", "linear_start_addr", "partition_size",
)
# The only "-" lines, besides partition markers, expected before the layout.
_HEADER_ITEMS = ("- general", "- config_version")
_PLATFORM_LINE = re.compile(r"^[ \t]*(?:-[ \t]*)?platform[ \t]*:(.*)$", re.MULTILINE)


def is_protected(name: str, platform: str = "mtk") -> bool:
    """True if the partition holds bootloader or identity data.

    ``platform`` ("mtk" or "spd") only matters for uboot: old MediaTek scatters call
    lk that, and official firmware must flash it.
    """
    base = name.strip().lower()
    if base.endswith(_SLOT_SUFFIXES):
        base = base[:-2]
    if any(part in base for part in _SPD_BASES):
        return True
    if platform == "spd" and base.startswith("uboot"):
        return True
    if platform == "qcom":
        if base in ("sec", "fsg", "fsc", "tz", "rpm", "hyp", "ddr", "cdt", "aop"):
            return True
        if base.startswith(_QCOM_BASES):
            return True
    if platform == "samsung":
        if base in SAMSUNG_PROTECTED_PARTITIONS or base.startswith(("efs", "sec_efs", "cpefs")):
            return True
    return _ALIASES.get(base, base).startswith(_PROTECTED_BASES)


def parse_scatter(text: str) -> list[Partition]:
    """Parse scatter text into partitions, in file order.

    Raises ValueError if there are no partitions or an entry is incomplete,
    so a damaged scatter is never flashed partially.
    """
    try:
        entries = yaml.load(text, Loader=_UniqueKeyLoader)
    except yaml.YAMLError:
        entries = _parse_lines(text)
    if not isinstance(entries, list):
        entries = []
    partitions = [
        _to_partition(e) for e in entries
        if isinstance(e, dict) and ("partition_index" in e or "partition_name" in e)
    ]
    if not partitions:
        raise ValueError("no partitions found in scatter file")
    return partitions


def parse_platform(text: str) -> str | None:
    """The chip the firmware is for, such as "MT6768"; None if the scatter names none.

    Raises ValueError if it names two, since then neither can be trusted.
    """
    found = {normalize_platform(value) for value in _PLATFORM_LINE.findall(text)} - {None}
    if len(found) > 1:
        raise ValueError(f"the scatter names several platforms: {', '.join(sorted(found))}")
    return found.pop() if found else None


def validate_images(partitions: list[Partition], firmware_dir: str) -> list[str]:
    """Check the image of every download partition; an empty list means OK."""
    problems = []
    for part in partitions:
        if not part.is_download:
            continue
        name = part.file_name
        if not name:
            problems.append(f"{part.name}: no image file named in scatter")
            continue
        if os.path.basename(name) != name:
            problems.append(f"{part.name}: image name must not contain a path: {name}")
            continue
        path = os.path.join(firmware_dir, name)
        if not os.path.isfile(path):
            problems.append(f"{part.name}: missing image file {name}")
            continue
        size = os.path.getsize(path)
        if size == 0:
            problems.append(f"{part.name}: image file {name} is empty")
        elif part.size <= 0:
            problems.append(
                f"{part.name}: partition size unknown/invalid; "
                f"cannot size-check {name}")
        elif size > part.size:
            problems.append(
                f"{part.name}: image file {name} ({size} bytes) is larger "
                f"than the partition ({part.size} bytes)")
    return problems


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects repeated keys instead of keeping the last one."""

    def construct_mapping(self, node, deep=False):
        keys = [k.value for k, _ in node.value if isinstance(k, yaml.ScalarNode)]
        if len(keys) != len(set(keys)):
            raise ValueError(
                f"duplicate key in scatter entry at line {node.start_mark.line + 1}")
        return super().construct_mapping(node, deep=deep)


def _parse_lines(text: str) -> list[dict]:
    """Fallback for scatter files that are not valid YAML."""
    entries: list[dict] = []
    for number, line in enumerate(text.splitlines(), start=1):
        key, sep, value = line.strip().partition(":")
        if key.startswith("#"):
            continue
        if key.startswith("-"):
            if sep and key == "- partition_index":
                entries.append({})
                key = "partition_index"
            elif entries or key not in _HEADER_ITEMS:
                raise ValueError(
                    f"unrecognized scatter line {number}: {line.strip()}")
        if not sep or not entries:
            continue
        key = key.strip()
        if key in entries[-1]:
            raise ValueError(f"duplicate key {key!r} at scatter line {number}")
        entries[-1][key] = value.strip()
    return entries


def _to_partition(entry: dict) -> Partition:
    for field in _REQUIRED_FIELDS:
        if entry.get(field) in (None, ""):
            raise ValueError(f"scatter entry is missing '{field}': {entry}")
    file_name = str(entry.get("file_name") or "")
    return Partition(
        name=str(entry["partition_name"]),
        start=_to_int(entry["linear_start_addr"]),
        size=_to_int(entry["partition_size"]),
        index=int(str(entry["partition_index"]).removeprefix("SYS")),
        region=str(entry.get("region", "")),
        is_download=str(entry.get("is_download", "")).lower() == "true",
        file_name=None if file_name.upper() in ("", "NONE") else file_name,
    )


def _to_int(value: int | str) -> int:
    """YAML already turns 0x... into int; the fallback parser gives strings."""
    return value if isinstance(value, int) else int(value, 0)
