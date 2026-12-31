# -*- mode: python ; coding: utf-8 -*-
# Built and started by .github/workflows/build-windows.yml.
# One-folder build: dist/Syriatool/{Syriatool.exe, mtk.exe, _internal/}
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
    # Keep mtkclient/Loader (DA + Preloader pack) built in for automatic offline use;
    # only strip stray test binaries under Library/Exploit/test.
    path = entry[0].replace("\\", "/").lower() + "/"
    return "mtkclient/library/exploit/test/" in path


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
spd_dir = os.path.join(root, "vendor", "spd")
spd_exe = os.path.join(spd_dir, "spd_dump.exe")
if os.path.isfile(spd_exe):
    for name in sorted(os.listdir(spd_dir)):
        if name.lower().endswith((".exe", ".dll")):
            vendor.append((os.path.join(spd_dir, name), "vendor/spd"))
else:
    print("WARNING: vendor/spd/spd_dump.exe is missing; SPD will use PATH if installed")
qcom_dir = os.path.join(root, "vendor", "qcom")
qcom_exe = os.path.join(qcom_dir, "edl.exe")
if os.path.isfile(qcom_exe):
    for name in sorted(os.listdir(qcom_dir)):
        if name.lower().endswith((".exe", ".dll")):
            vendor.append((os.path.join(qcom_dir, name), "vendor/qcom"))

profiles = os.path.join(root, "config", "maintenance_profiles.json")
if not os.path.isfile(profiles):
    raise SystemExit(f"missing {profiles}")
usb_db = os.path.join(root, "config", "usb_devices.json")
models_db = os.path.join(root, "config", "models_db.json")
if not os.path.isfile(models_db):
    raise SystemExit(f"missing {models_db}")
ota_manifest = os.path.join(root, "config", "ota_manifest.json")
configs = (
    [(profiles, "config"), (models_db, "config")]
    + ([(usb_db, "config")] if os.path.isfile(usb_db) else [])
    + ([(ota_manifest, "config")] if os.path.isfile(ota_manifest) else [])
)

def _collect_tree(folder_name, exclude_dirs=(), exclude_names=()):
    items = []
    base = os.path.join(root, folder_name)
    if not os.path.isdir(base):
        return items
    skip_dirs = {d.lower() for d in exclude_dirs}
    skip_names = {n.lower() for n in exclude_names}
    for cur, dirs, files in os.walk(base):
        dirs[:] = [d for d in sorted(dirs) if d.lower() not in skip_dirs]
        rel = os.path.relpath(cur, root).replace("\\", "/")
        for name in sorted(files):
            if name.startswith(".") or name.lower() in skip_names:
                continue
            items.append((os.path.join(cur, name), rel))
    return items

bundled_loaders = _collect_tree(
    "loaders",
    exclude_dirs=("qualcomm",),
    exclude_names=("index.json", "mtk_chips_db.json", "qcom_edl_db.json"),
)
bundled_drivers = _collect_tree("drivers")

app = Analysis(
    [os.path.join(src, "sryatool", "app.py")],
    pathex=[src],
    datas=(vendor + usb_datas + meta + bundled_loaders + bundled_drivers
           + [(icon, "sryatool/assets")] + configs),
    binaries=usb_binaries,
    hiddenimports=["usb.backend.libusb1", "serial", "serial.tools.list_ports"] + usb_hidden,
)
mtk = Analysis(
    [os.path.join(SPECPATH, "mtk_cli.py")],
    pathex=[src],
    datas=mtk_datas,
    binaries=mtk_binaries,
    hiddenimports=["serial", "serial.tools.list_ports"] + mtk_hidden,
)

app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True,
              name="Syriatool", console=False, icon=icon)
mtk_exe = EXE(PYZ(mtk.pure), mtk.scripts, [], exclude_binaries=True,
              name="mtk", console=True)

dist = COLLECT(app_exe, app.binaries, app.datas,
        mtk_exe, mtk.binaries, mtk.datas,
        name="Syriatool")

# The filter above relies on mtkclient's current layout, so check the result too.
loaders = find_loaders(dist.name) + index_problems(dist.name)
if loaders:
    shutil.rmtree(dist.name)  # a tainted build must not be shippable
    raise SystemExit("BUILD FAILED, see packaging/loader_check.py:\n" + "\n".join(loaders))
