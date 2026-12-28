"""Entry point of the bundled mtk.exe, which SryaTool runs as a subprocess."""

import sys

from mtkclient.mtk import main

for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="replace")

sys.exit(main() or 0)
