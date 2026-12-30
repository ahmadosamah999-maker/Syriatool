#!/usr/bin/env python3
"""Regenerate ``core/chips.py``'s ``_PLATFORMS`` table from mtkclient's own
authoritative ``hwconfig`` — the exact source ``tests/test_mtk_contract.py``
checks against. It reads the table at run time; it never guesses hwcodes.

Run it where mtkclient is installed (e.g. the Windows build box or a networked
session):

    python scripts/sync_mtk_chips.py           # rewrite chips.py
    python scripts/sync_mtk_chips.py --check    # report drift, write nothing

Then run the contract test to confirm: it must pass by construction.
"""
from __future__ import annotations

import io
import re
import sys
from pathlib import Path

_START = "_PLATFORMS: dict[int, tuple[str, ...]] = {"
_BLOCK_RE = re.compile(
    r"_PLATFORMS: dict\[int, tuple\[str, \.\.\.\]\] = \{.*?\n\}\n", re.DOTALL)


def names_for(chip_name: str) -> set[str]:
    """The chip names for one hwconfig entry — identical rule to the contract:
    every ``MT####`` token in the name, with mtkclient's /6589 quirk fixed."""
    return set(re.findall(r"MT\d{4}", chip_name.upper().replace("/6589", "/MT6589")))


def render_platforms(mapping: dict[int, set[str]]) -> str:
    """Render the ``_PLATFORMS`` assignment block (sorted, deterministic)."""
    lines = [_START]
    for code in sorted(mapping):
        names = sorted(mapping[code])
        body = ", ".join(f'"{n}"' for n in names)
        comma = "," if len(names) == 1 else ""
        lines.append(f"    {code:#06x}: ({body}{comma}),")
    lines.append("}\n")
    return "\n".join(lines)


def splice_platforms(source: str, new_block: str) -> str:
    """Replace the existing ``_PLATFORMS`` block in chips.py with ``new_block``."""
    if not _BLOCK_RE.search(source):
        raise ValueError("could not find the _PLATFORMS block in chips.py")
    return _BLOCK_RE.sub(lambda _m: new_block, source, count=1)


def parse_brom_config(text: str) -> dict[int, set[str]]:
    """Extract the hwcode -> chip-names mapping from brom_config.py source TEXT.

    Reads the authoritative ``hwconfig = { ... }`` dict without importing (so no
    untrusted code runs and no pip deps are needed). Uses the same name rule as
    the contract; entries whose name yields no MT#### token are dropped."""
    start = text.index("hwconfig = {")
    end = text.index("\n}", start)          # the dict closes with "}" at column 0
    block = text[start:end]
    entries = list(re.finditer(r"\n    (0x[0-9a-fA-F]+):\s*Chipconfig\(", block))
    mapping: dict[int, set[str]] = {}
    for i, match in enumerate(entries):
        code = int(match.group(1), 16)
        stop = entries[i + 1].start() if i + 1 < len(entries) else len(block)
        segment = block[match.end():stop]
        name_match = re.search(r'name\s*=\s*"([^"]*)"', segment)
        names = names_for(name_match.group(1)) if name_match else set()
        if names:
            mapping[code] = names
    return mapping


def _load_hwconfig_mapping() -> dict[int, set[str]]:
    # Importing mtkclient takes over stdout/stderr; isolate it like the test does.
    streams = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = (io.TextIOWrapper(io.BytesIO(), "utf-8") for _ in streams)
    try:
        from mtkclient.config.brom_config import hwconfig
    finally:
        sys.stdout, sys.stderr = streams
    return {code: names_for(chip.name) for code, chip in hwconfig.items()}


def _arg_value(argv: list[str], flag: str) -> str | None:
    if flag in argv:
        i = argv.index(flag)
        if i + 1 < len(argv):
            return argv[i + 1]
    return None


def main(argv: list[str]) -> int:
    check_only = "--check" in argv
    from_file = _arg_value(argv, "--from-file")
    chips_path = Path(__file__).resolve().parent.parent / "src" / "sryatool" / "core" / "chips.py"
    try:
        if from_file:
            mapping = parse_brom_config(Path(from_file).read_text(encoding="utf-8", errors="replace"))
        else:
            mapping = _load_hwconfig_mapping()
    except ImportError as exc:
        print(f"mtkclient is not installed here: {exc}", file=sys.stderr)
        print("Either install it, or pass --from-file path/to/mtkclient/config/brom_config.py "
              "(e.g. from a GitHub clone).", file=sys.stderr)
        return 2
    mapping = {c: n for c, n in mapping.items() if n}  # keep only entries with MT names
    new_block = render_platforms(mapping)
    source = chips_path.read_text(encoding="utf-8")
    updated = splice_platforms(source, new_block)
    if updated == source:
        print(f"chips.py already in sync ({len(mapping)} hwcodes).")
        return 0
    if check_only:
        print(f"chips.py is OUT OF SYNC with mtkclient ({len(mapping)} hwcodes). "
              "Run without --check to update.")
        return 1
    chips_path.write_text(updated, encoding="utf-8")
    print(f"chips.py updated from mtkclient: {len(mapping)} hwcodes. "
          "Run tests/test_mtk_contract.py to confirm.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
