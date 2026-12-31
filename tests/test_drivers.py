"""Local driver discovery, Windows pnputil installation, and recursive template copying."""

import os
import re
import subprocess

from sryatool.core.drivers import (
    describe_install,
    install_all_drivers,
    install_driver_installers,
    install_inf_drivers,
    scan_driver_folder,
)
from sryatool.core.loaders import ensure_folder


def test_scan_driver_folder_finds_inf_and_installers(tmp_path):
    (tmp_path / "mtk").mkdir()
    (tmp_path / "mtk" / "mtk_vcom.inf").write_text("[Version]", encoding="utf-8")
    (tmp_path / "UsbDk_x64.msi").write_bytes(b"msi")
    (tmp_path / "README.txt").write_text("help", encoding="utf-8")

    found = scan_driver_folder(str(tmp_path))
    assert [(p.name, p.kind) for p in found] == [
        ("UsbDk_x64.msi", "installer"),
        ("mtk/mtk_vcom.inf", "inf"),
    ]


def test_install_inf_drivers_runs_pnputil_on_windows(tmp_path):
    inf = tmp_path / "spd" / "sprd_vcom.inf"
    inf.parent.mkdir()
    inf.write_text("[Version]", encoding="utf-8")
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "Driver package added successfully.", "")

    res = install_inf_drivers(str(tmp_path), run=fake_run, platform_name="win32")
    assert res.ok and res.installed == ["spd/sprd_vcom.inf"] and not res.failed
    assert calls == [["pnputil", "/add-driver", str(inf), "/install"]]


def test_install_inf_drivers_reports_non_windows_and_failures(tmp_path):
    assert not install_inf_drivers(str(tmp_path), platform_name="linux").ok
    assert not install_inf_drivers(str(tmp_path), platform_name="win32").ok

    inf = tmp_path / "bad.inf"
    inf.write_text("x", encoding="utf-8")

    def fail_run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 5, "", "Access denied")

    res = install_inf_drivers(str(tmp_path), run=fail_run, platform_name="win32")
    assert not res.ok and any("bad.inf" in f for f in res.failed)


def test_install_driver_installers_runs_msi_via_msiexec_on_windows(tmp_path):
    msi = tmp_path / "UsbDk_1.0.22_x64.msi"
    msi.write_bytes(b"msi")
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    res = install_driver_installers(str(tmp_path), run=fake_run, platform_name="win32")
    assert res.ok and res.installed == ["UsbDk_1.0.22_x64.msi"] and not res.failed
    assert calls == [["msiexec", "/i", str(msi), "/passive", "/norestart"]]


def test_install_driver_installers_handles_no_files_cancel_and_non_windows(tmp_path):
    # Non-Windows and empty folder both report not-ok without raising.
    assert not install_driver_installers(str(tmp_path), platform_name="linux").ok
    assert not install_driver_installers(str(tmp_path), platform_name="win32").ok

    (tmp_path / "UsbDk.msi").write_bytes(b"msi")

    def cancel_run(argv, **kwargs):  # 1602 = user cancelled the UAC/wizard
        return subprocess.CompletedProcess(argv, 1602, "", "")

    res = install_driver_installers(str(tmp_path), run=cancel_run, platform_name="win32")
    assert not res.ok and any("UsbDk.msi" in f for f in res.failed)


def _fake_windows(calls, usbdk_present=False, msi_code=0):
    def run(argv, **kwargs):
        calls.append(argv[0])
        code = {"sc": 0 if usbdk_present else 1060, "msiexec": msi_code}.get(argv[0], 0)
        return subprocess.CompletedProcess(argv, code, "", "")
    return run


def test_install_all_drivers_installs_inf_and_usbdk_and_reports_reboot(tmp_path):
    (tmp_path / "mtk.inf").write_text("inf", encoding="utf-8")
    (tmp_path / "UsbDk_1.0.22_x64.msi").write_bytes(b"msi")
    calls = []
    res = install_all_drivers(
        str(tmp_path), run=_fake_windows(calls, msi_code=3010), platform_name="win32")
    assert res.ok and res.reboot
    assert res.installed == ["mtk.inf", "UsbDk_1.0.22_x64.msi"]
    assert "pnputil" in calls and "msiexec" in calls
    assert any("أعد تشغيل" in text for text, _level in describe_install(res))


def test_msi_path_is_absolute_and_native(tmp_path, monkeypatch):
    """msiexec takes "/" for a switch and answers 1619."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "UsbDk.msi").write_bytes(b"msi")
    monkeypatch.chdir(tmp_path)
    paths = []

    def run(argv, **kwargs):
        paths.append(argv[2])
        return subprocess.CompletedProcess(argv, 0, "", "")

    install_driver_installers("./sub", run=run, platform_name="win32")
    assert paths == [os.path.abspath(os.path.join("sub", "UsbDk.msi"))]


def test_install_all_drivers_skips_usbdk_when_already_installed(tmp_path):
    (tmp_path / "UsbDk_1.0.22_x64.msi").write_bytes(b"msi")
    calls = []
    res = install_all_drivers(
        str(tmp_path), run=_fake_windows(calls, usbdk_present=True), platform_name="win32")
    assert res.ok and res.already == ["UsbDk_1.0.22_x64.msi"] and not res.installed
    assert "msiexec" not in calls  # no pointless UAC prompt


def test_install_all_drivers_keeps_real_failures_and_drops_empty_kinds(tmp_path):
    empty = install_all_drivers(str(tmp_path), run=_fake_windows([]), platform_name="win32")
    assert not empty.ok and not empty.failed
    assert describe_install(empty)[0][1] == "WARN"

    (tmp_path / "UsbDk.msi").write_bytes(b"msi")
    res = install_all_drivers(
        str(tmp_path), run=_fake_windows([], msi_code=1603), platform_name="win32")
    assert not res.ok and res.failed == ["UsbDk.msi (exit 1603)"]


def test_ci_downloads_usbdk_from_the_real_tag_with_a_pinned_hash():
    """The upstream tag is v1.00-22 while the file says 1.0.22; guessing one from
    the other gave a 404."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, ".github", "workflows", "build-windows.yml"),
              encoding="utf-8") as handle:
        text = handle.read()
    assert "USBDK_TAG: 'v1.00-22'" in text
    assert "USBDK_FILE: 'UsbDk_1.0.22_x64.msi'" in text
    assert re.search(r"USBDK_SHA256: '[0-9a-f]{64}'", text)


def test_ensure_folder_copies_subdirectories_without_overwriting(tmp_path):
    template = tmp_path / "template"
    (template / "MT6765").mkdir(parents=True)
    (template / "compatibility.json").write_text('{"entries": []}', encoding="utf-8")
    (template / "MT6765" / "da.bin").write_bytes(b"original")

    target = tmp_path / "user" / "loaders"
    ensure_folder(str(target), str(template))
    assert (target / "MT6765" / "da.bin").read_bytes() == b"original"

    (target / "MT6765" / "da.bin").write_bytes(b"custom")
    ensure_folder(str(target), str(template))
    assert (target / "MT6765" / "da.bin").read_bytes() == b"custom"
