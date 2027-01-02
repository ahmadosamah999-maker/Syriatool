"""Runs mtkclient, choosing the DA and preloader once the phone has told its chip.

mtk needs the DA in the same connection in which it learns the chip, so this can't be
decided before it starts. Used by mtk.exe, and by ``python -m sryatool.mtk_runner``.
``SRYATOOL_LOADERS`` is the index, ``SRYATOOL_MODEL`` the phone's model if known. Files
given on the command line are the technician's own choice and win.

The two lines printed here are read by ``mtk_backend``.
"""

import os
import sys

from sryatool.core.chips import platforms_of
from sryatool.core.loaders import (
    LoaderEntry,
    LoaderError,
    find_entry,
    is_da_v6_bytes,
    load_index,
    verify_files,
)


def choose(index: str, hw_code: int, model: str | None,
           brand: str | None = None) -> LoaderEntry | None:
    """The verified entry for this chip/brand, or None if the index has none."""
    entry = find_entry(load_index(index), hw_code, model, brand=brand)
    if entry is not None:
        problems = verify_files(entry)
        if problems:
            raise LoaderError("damaged", "; ".join(problems))
    return entry


def fail(code: str, detail: str) -> None:
    """Stop before anything is sent to the phone's memory."""
    raise SystemExit(f"SryaTool error: {code}|{' '.join(detail.split())}")


def install(index: str, model: str | None, brand: str | None = None) -> None:
    """Hook the choice in between the chip's identification and the DA upload."""
    from mtkclient.config.payloads import PathConfig
    from mtkclient.Library.DA.mtk_da_handler import DaHandler
    from mtkclient.Library.mtk_preloader import Preloader

    connect, configure_da = Preloader.init, DaHandler.configure_da

    def select(config, hw_code: int) -> None:
        if config.loader:
            return
        try:
            entry = choose(index, hw_code, model, brand=brand)
        except LoaderError as exc:
            fail(exc.code, str(exc))
        if entry is None:
            path = PathConfig().get_loader_path()
            if not (os.path.isdir(path) and os.listdir(path)):  # else mtk has its own
                fail("none", " ".join([f"{hw_code:#x}", *platforms_of(hw_code)[:1]]))
            return
        config.loader = entry.files["da"]
        if "preloader" in entry.files and config.preloader is None:
            config.preloader_filename = entry.files["preloader"]
            with open(config.preloader_filename, "rb") as handle:
                config.preloader = handle.read()
        if "auth" in entry.files and config.auth is None:
            config.auth = entry.files["auth"]
        if "cert" in entry.files and getattr(config, "cert", None) is None:
            config.cert = entry.files["cert"]
        names = [os.path.basename(path) for path in entry.files.values()]
        print(f"SryaTool files: {', '.join(names)}")

    def init(self, *args, **kwargs):
        # Only here: a continued session has its DA running already.
        config = self.config
        identify = config.init_hwcode

        def init_hwcode(hw_code):
            identify(hw_code)
            select(config, hw_code)

        config.init_hwcode = init_hwcode
        try:
            return connect(self, *args, **kwargs)
        finally:
            config.init_hwcode = identify

    def configure(self, mtk):
        # mtk read its DA list at start, before the choice was made.
        if mtk is not None and not mtk.reinited and mtk.config.loader:
            setup = mtk.daloader.daconfig
            if setup.loader != mtk.config.loader:
                mtk.loader = setup.loader = mtk.config.loader
                setup.dasetup = {}
                setup.parse_da_loader(setup.loader, setup.dasetup)
                if mtk.config.chipconfig.dacode not in setup.dasetup:
                    try:
                        with open(setup.loader, "rb") as _h:
                            _is_v6 = is_da_v6_bytes(_h.read(65536))
                    except OSError:
                        _is_v6 = False
                    if _is_v6:
                        if hasattr(setup, "damode"):
                            setup.damode = 6
                    else:
                        fail("unsupported", f"{os.path.basename(setup.loader)} "
                                            f"({mtk.config.hwcode:#x})")
        return configure_da(self, mtk)

    Preloader.init, DaHandler.configure_da = init, configure


def main() -> None:
    from mtkclient.mtk import main as mtk_main

    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    index = os.environ.get("SRYATOOL_LOADERS")
    if index:
        install(index, os.environ.get("SRYATOOL_MODEL") or None,
                os.environ.get("SRYATOOL_BRAND") or None)
    sys.exit(mtk_main() or 0)


if __name__ == "__main__":
    main()
