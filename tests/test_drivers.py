"""Local driver discovery, Windows pnputil installation, and recursive template copying."""

import subprocess

from sryatool.core.drivers import (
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
