# -*- mode: python ; coding: utf-8 -*-
# Built and started by .github/workflows/build-windows.yml.
# One-folder build: dist/SryaTool/{SryaTool.exe, mtk.exe, _internal/}
import os
import shutil
import sys

from PyInstaller.utils.hooks import collect_all, copy_metadata

root = os.path.dirname(SPECPATH)
src = os.path.join(root, "src")
sys.path[:0] = [SPECPATH, src]
from loader_check import find_loaders, index_problems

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

# libusb-1.0.dll comes from the pinned libusb-package wheel. collect_all only warns
# when it finds nothing, so fail here rather than ship a build that sees no phones.
usb_datas, usb_binaries, usb_hidden = collect_all("libusb_package")
if not any(os.path.basename(b[0]).lower() == "libusb-1.0.dll" for b in usb_binaries):
    raise SystemExit("libusb-1.0.dll not found in libusb_package (pip install -r requirements.txt)")

# Lets the support report name the exact versions, mtkclient commit included.
meta = [entry for name in ("PySide6", "mtkclient", "pyusb", "libusb-package")
        for entry in copy_metadata(name)]

icon = os.path.join(src, "sryatool", "assets", "icon.ico")

vendor = []
for name in ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"):
    path = os.path.join(root, "vendor", "adb", name)
    if not os.path.isfile(path):
        raise SystemExit(f"missing {path} (see packaging/README-drivers.md)")
    vendor.append((path, "vendor/adb"))
# Next to adb.exe because it loads the same DLLs. Without it the program looks on PATH.
fastboot = os.path.join(root, "vendor", "adb", "fastboot.exe")
if os.path.isfile(fastboot):
    vendor.append((fastboot, "vendor/adb"))
else:
    print("WARNING: vendor/adb/fastboot.exe is missing; building without fastboot")

profiles = os.path.join(root, "config", "maintenance_profiles.json")
if not os.path.isfile(profiles):
    raise SystemExit(f"missing {profiles}")

# The buttons of Quick Service: this copy is the fallback, the one placed beside the
# program further down is for the technician to edit.
quick_tools = os.path.join(root, "config", "quick_tools.json")
if not os.path.isfile(quick_tools):
    raise SystemExit(f"missing {quick_tools}")

# Only these two by name: a builder's own DA files in loaders/ must not be packed.
index = [(os.path.join(root, "loaders", name), "loaders")
         for name in ("compatibility.json", "README.txt")]

app = Analysis(
    [os.path.join(src, "sryatool", "app.py")],
    pathex=[src],
    datas=(vendor + usb_datas + meta + index
           + [(icon, "sryatool/assets"), (profiles, "config"), (quick_tools, "config")]),
    binaries=usb_binaries,
    hiddenimports=["usb.backend.libusb1"] + usb_hidden,
)
mtk = Analysis(
    [os.path.join(SPECPATH, "mtk_cli.py")],
    pathex=[src],
    datas=mtk_datas,
    binaries=mtk_binaries,
    hiddenimports=mtk_hidden,
)

app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True,
              name="SryaTool", console=False, icon=icon)
mtk_exe = EXE(PYZ(mtk.pure), mtk.scripts, [], exclude_binaries=True,
              name="mtk", console=True)

dist = COLLECT(app_exe, app.binaries, app.datas,
        mtk_exe, mtk.binaries, mtk.datas,
        name="SryaTool")

shutil.copyfile(quick_tools, os.path.join(dist.name, "quick_tools.json"))

# The filter above relies on mtkclient's current layout, so check the result too.
loaders = find_loaders(dist.name) + index_problems(dist.name)
if loaders:
    shutil.rmtree(dist.name)  # a tainted build must not be shippable
    raise SystemExit("BUILD FAILED, see packaging/loader_check.py:\n" + "\n".join(loaders))
