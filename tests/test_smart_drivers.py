"""Stage 2 tests: smart per-device driver matching, fast verified download, selective install & UI banner."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.driver_matcher import (
    DIRECT_DRIVER_DOWNLOADS,
    diagnose_connected_drivers,
    ensure_driver_spec,
    load_driver_manifest,
    required_driver_ids,
)
from sryatool.core.types import DeviceMode


def test_required_driver_ids_maps_modes_and_vids() -> None:
    assert required_driver_ids(0x0E8D, 0x0003, DeviceMode.MTK_BROM) == ("usbdk", "mtk_vcom")
    assert required_driver_ids(0x0E8D, 0x2000, DeviceMode.MTK_PRELOADER) == ("usbdk", "mtk_vcom")
    assert required_driver_ids(0x0E8D, 0x201D, DeviceMode.MTP) == ()
    assert required_driver_ids(0x04E8, 0x6860, DeviceMode.MTP) == ("samsung_usb",)
    assert required_driver_ids(0x04E8, 0x6860, DeviceMode.ADB) == ("samsung_usb", "android_adb")
    assert required_driver_ids(0x04E8, 0x685D, DeviceMode.SAMSUNG_DOWNLOAD) == ("samsung_usb",)
    assert required_driver_ids(0x1782, 0x4D00, DeviceMode.SPD_DOWNLOAD) == ("spd_diag",)
    assert required_driver_ids(0x05C6, 0x9008, DeviceMode.QUALCOMM_EDL) == ("qcom_9008",)
    assert required_driver_ids(0x18D1, 0x4EE7, DeviceMode.FASTBOOT) == ("android_adb",)
    assert required_driver_ids(0x04E8, 0x6860, DeviceMode.UNKNOWN) == ("samsung_usb",)
    assert required_driver_ids(0x0FCE, 0xF200, DeviceMode.UNKNOWN) == ("usbdk", "mtk_vcom")


def test_diagnose_connected_drivers_fast_pnp_and_usbdk(tmp_path: Path) -> None:
    broken_qcom = SimpleNamespace(name="QHSUSB_BULK", maker="", provider="", working=False)
    rep_qcom = diagnose_connected_drivers(
        0x05C6, 0x9008, DeviceMode.QUALCOMM_EDL, [broken_qcom], str(tmp_path), platform_name="win32",
    )
    assert rep_qcom.actionable and rep_qcom.missing_ids == ("qcom_9008",)

    rep_mtk_no_usbdk = diagnose_connected_drivers(
        0x0E8D, 0x0003, DeviceMode.MTK_BROM,
        [SimpleNamespace(name="MediaTek USB Port (COM44)", maker="MediaTek", provider="MediaTek", working=True)],
        str(tmp_path), platform_name="win32", usbdk_check=lambda _r: False,
    )
    assert rep_mtk_no_usbdk.actionable and rep_mtk_no_usbdk.missing_ids == ("usbdk",)
    assert "usbdk" in rep_mtk_no_usbdk.direct_downloadable

    rep_mtk_ok = diagnose_connected_drivers(
        0x0E8D, 0x0003, DeviceMode.MTK_BROM,
        [SimpleNamespace(name="MediaTek USB Port (COM44)", maker="MediaTek", provider="MediaTek", working=True)],
        str(tmp_path), platform_name="win32", usbdk_check=lambda _r: True,
    )
    assert not rep_mtk_ok.actionable

    rep_mtk_code28 = diagnose_connected_drivers(
        0x0E8D, 0x2000, DeviceMode.MTK_PRELOADER,
        [SimpleNamespace(name="Unknown Device", maker="", provider="", working=False)],
        str(tmp_path), platform_name="win32", usbdk_check=lambda _r: True,
    )
    assert rep_mtk_code28.missing_ids == ("mtk_vcom",)

    assert not diagnose_connected_drivers(
        0x0E8D, 0x0003, DeviceMode.MTK_BROM, [broken_qcom], "", platform_name="linux",
    ).actionable


def test_load_driver_manifest_rejects_insecure_or_invalid_entries(tmp_path: Path) -> None:
    (tmp_path / "drivers_manifest.json").write_text(json.dumps({"drivers": {
        "samsung_usb": {"url": "https://cdn.example.com/Samsung_USB.exe", "filename": "Samsung_USB.exe", "sha256": "a" * 64},
        "spd_diag": {"url": "http://insecure.example.com/spd.exe", "filename": "spd.exe", "sha256": "b" * 64},
        "qcom_9008": {"url": "https://cdn.example.com/qcom.exe", "filename": "../evil.exe", "sha256": "c" * 64},
        "android_adb": {"url": "https://cdn.example.com/adb.exe", "filename": "adb.exe", "sha256": "short"},
    }}), encoding="utf-8")
    m = load_driver_manifest(str(tmp_path))
    assert "samsung_usb" in m and "usbdk" in m
    assert "spd_diag" not in m and "qcom_9008" not in m and "android_adb" not in m


def test_ensure_driver_spec_selective_install_already_and_manual_url(tmp_path: Path) -> None:
    d_local = tmp_path / "local"
    d_local.mkdir()
    (d_local / "spd_u2s_diag.inf").write_text("[Version]", encoding="utf-8")
    (d_local / "samsung_usb.exe").write_bytes(b"MZ")
    calls = []

    def fake_run(argv, **_kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    res_spd = ensure_driver_spec("spd_diag", str(d_local), run=fake_run, platform_name="win32")
    assert res_spd.status == "installed" and res_spd.installed == ["spd_u2s_diag.inf"]
    assert len(calls) == 1 and calls[0][0] == "pnputil"

    res_already = ensure_driver_spec("usbdk", str(d_local), run=fake_run, platform_name="win32")
    assert res_already.status == "already"

    res_manual = ensure_driver_spec(
        "qcom_9008", str(tmp_path / "empty"), run=fake_run, platform_name="win32", manifest={},
    )
    assert res_manual.status == "manual_url" and res_manual.open_url.startswith("https://")


def test_ensure_driver_spec_downloads_verified_asset_and_installs(tmp_path: Path) -> None:
    dl_calls = []

    def fake_dl(url, dest, *, expected_sha256, require_sha256, connections, **kw):
        assert require_sha256 and len(expected_sha256) == 64 and connections == 8
        Path(dest).write_bytes(b"MSI")
        return dest, expected_sha256, 3, 0, 8, 100.0

    def fake_run(argv, **_kw):
        dl_calls.append(argv)
        return subprocess.CompletedProcess(argv, 1060 if argv[0] == "sc" else 0, "", "")

    res = ensure_driver_spec(
        "usbdk", str(tmp_path), run=fake_run, platform_name="win32", download_fn=fake_dl,
    )
    assert res.status == "installed" and res.reboot is True
    assert any(c[0] == "msiexec" for c in dl_calls)
    assert (tmp_path / "UsbDk_1.0.22_x64.msi").is_file()


def test_direct_usbdk_pin_matches_ci_workflow() -> None:
    root = Path(__file__).resolve().parents[1]
    bw = (root / ".github/workflows/build-windows.yml").read_text(encoding="utf-8")
    assert DIRECT_DRIVER_DOWNLOADS["usbdk"].sha256 in bw
    assert DIRECT_DRIVER_DOWNLOADS["usbdk"].filename in bw


def test_workspace_driver_banner_shows_and_emits_when_qt_available() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from sryatool.ui.workspace import WorkspaceWindow

    _app = QApplication.instance() or QApplication([])
    w = WorkspaceWindow()
    assert w._driver_banner.isHidden() is True

    diag = diagnose_connected_drivers(
        0x0E8D, 0x0003, DeviceMode.MTK_BROM,
        [SimpleNamespace(name="MediaTek USB Port", maker="MediaTek", provider="MediaTek", working=True)],
        "", platform_name="win32", usbdk_check=lambda _r: False,
    )
    asked = []
    w.smart_driver_requested.connect(asked.append)
    w.set_driver_diagnosis(diag)
    assert w._driver_banner.isHidden() is False
    w._driver_fix_button.click()
    assert asked == [["usbdk"]]

    w.set_driver_diagnosis(None)
    assert w._driver_banner.isHidden() is True
