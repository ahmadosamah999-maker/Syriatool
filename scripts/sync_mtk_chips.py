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


def _load_hwconfig_mapping() -> dict[int, set[str]]:
    # Importing mtkclient takes over stdout/stderr; isolate it like the test does.
    streams = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = (io.TextIOWrapper(io.BytesIO(), "utf-8") for _ in streams)
    try:
        from mtkclient.config.brom_config import hwconfig
    finally:
        sys.stdout, sys.stderr = streams
    return {code: names_for(chip.name) for code, chip in hwconfig.items()}


def main(argv: list[str]) -> int:
    check_only = "--check" in argv
    chips_path = Path(__file__).resolve().parent.parent / "src" / "sryatool" / "core" / "chips.py"
    try:
        mapping = _load_hwconfig_mapping()
    except ImportError as exc:
        print(f"mtkclient is not installed here: {exc}", file=sys.stderr)
        print("Install it where this runs (e.g. the Windows build box), then re-run.",
              file=sys.stderr)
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
