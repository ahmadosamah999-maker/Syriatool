"""MediaTek scatter file parsing, protected partitions and image checks."""

import os

import yaml

from sryatool.core.types import Partition

PROTECTED_PARTITIONS: frozenset[str] = frozenset({
    "preloader", "nvram", "nvdata", "protect1",
    "protect2", "nvcfg", "proinfo", "seccfg",
})


def is_protected(name: str) -> bool:
    """True if the partition holds bootloader or identity data."""
    return name.lower() in PROTECTED_PARTITIONS


def parse_scatter(text: str) -> list[Partition]:
    """Parse scatter text into partitions, in file order.

    Raises ValueError if there are no partitions or an entry is incomplete,
    so a damaged scatter is never flashed partially.
    """
    try:
        entries = yaml.safe_load(text)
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
        elif part.size and size > part.size:
            problems.append(
                f"{part.name}: image file {name} ({size} bytes) is larger "
                f"than the partition ({part.size} bytes)")
    return problems


def _parse_lines(text: str) -> list[dict]:
    """Fallback for scatter files that are not valid YAML."""
    entries: list[dict] = []
    for line in text.splitlines():
        key, sep, value = line.strip().partition(":")
        if not sep or key.startswith("#"):
            continue
        if key.startswith("- "):
            key = key[2:].strip()
            if key == "partition_index":
                entries.append({})
        if entries:
            entries[-1][key.strip()] = value.strip()
    return entries


def _to_partition(entry: dict) -> Partition:
    try:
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
    except KeyError as exc:
        raise ValueError(f"scatter entry is missing {exc}: {entry}") from exc


def _to_int(value: int | str) -> int:
    """YAML already turns 0x... into int; the fallback parser gives strings."""
    return value if isinstance(value, int) else int(value, 0)
