# -*- mode: python ; coding: utf-8 -*-
# UNRUN: written for PyInstaller on Windows; never executed.
# One-folder build: dist/SryaTool/{SryaTool.exe, mtk.exe, _internal/}
import os
import shutil
import sys

from PyInstaller.utils.hooks import collect_all

sys.path.insert(0, SPECPATH)
from loader_check import find_loaders

root = os.path.dirname(SPECPATH)
src = os.path.join(root, "src")

# PySide6 is handled by PyInstaller's own hooks.
mtk_datas, mtk_binaries, mtk_hidden = collect_all("mtkclient")


def _is_loader(entry):
    # mtkclient/Loader holds OEM DA and preloader binaries, which SryaTool must
    # not redistribute, and Library/Exploit/test holds stray device binaries.
    # The technician supplies loaders (see README-drivers.md).
    path = entry[0].replace("\\", "/").lower() + "/"
    return ("mtkclient/loader/" in path
            or "mtkclient/library/exploit/test/" in path)


mtk_datas = [d for d in mtk_datas if not _is_loader(d)]
mtk_binaries = [b for b in mtk_binaries if not _is_loader(b)]

vendor = []
for folder, needed in (("adb", ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll")),
                       ("libusb", ("libusb-1.0.dll",))):
    for name in needed:
        path = os.path.join(root, "vendor", folder, name)
        if not os.path.isfile(path):
            raise SystemExit(f"missing {path} (see packaging/README-drivers.md)")
        vendor.append((path, f"vendor/{folder}"))

app = Analysis(
    [os.path.join(src, "sryatool", "app.py")],
    pathex=[src],
    datas=vendor,
    hiddenimports=["usb.backend.libusb1"],
)
mtk = Analysis(
    [os.path.join(SPECPATH, "mtk_cli.py")],
    datas=mtk_datas,
    binaries=mtk_binaries,
    hiddenimports=mtk_hidden,
)

app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True,
              name="SryaTool", console=False)
mtk_exe = EXE(PYZ(mtk.pure), mtk.scripts, [], exclude_binaries=True,
              name="mtk", console=True)

dist = COLLECT(app_exe, app.binaries, app.datas,
        mtk_exe, mtk.binaries, mtk.datas,
        name="SryaTool")

# The filter above relies on mtkclient's current layout, so check the result too.
loaders = find_loaders(dist.name)
if loaders:
    shutil.rmtree(dist.name)  # a tainted build must not be shippable
    raise SystemExit("BUILD FAILED, loader files were collected:\n" + "\n".join(loaders))
