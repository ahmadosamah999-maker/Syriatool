"""Tests for the Workspace builtin action resolver (pure Python, no Qt)."""
from sryatool.ui import workspace_catalog as cat
from sryatool.ui.workspace_builtins import BuiltinAction, resolve_builtin


def test_no_device_is_unavailable():
    a = resolve_builtin("reboot_system", None)
    assert a.kind == "unavailable" and a.reason == "no_device"


def test_read_info_is_info():
    assert resolve_builtin("read_info", cat.MTK) == BuiltinAction("info")


def test_reboot_uses_reboot_normal_on_mtk_and_samsung():
    assert resolve_builtin("reboot_system", cat.MTK) == BuiltinAction("reboot", engine_attr="mtk")
    assert resolve_builtin("reboot_system", cat.SAMSUNG) == BuiltinAction("reboot", engine_attr="samsung")


def test_reboot_on_other_platforms_is_unavailable_not_wrong():
    for p in (cat.QCOM, cat.SPD, cat.ADB, cat.FASTBOOT):
        a = resolve_builtin("reboot_system", p)
        assert a.kind == "unavailable" and a.reason == "reboot_mode"


def test_samsung_flash_goes_to_the_flow():
    assert resolve_builtin("flash_four_files", cat.SAMSUNG).kind == "samsung_flash"
    assert resolve_builtin("flash_firmware", cat.SAMSUNG).kind == "samsung_flash"


def test_mtk_and_spd_flash_open_their_proven_pages():
    assert resolve_builtin("flash_firmware", cat.MTK) == BuiltinAction("open_page", page="mtk_flash")
    assert resolve_builtin("flash_firmware", cat.SPD) == BuiltinAction("open_page", page="spd_hub")


def test_qcom_flash_goes_to_the_qcom_flow():
    assert resolve_builtin("flash_firmware", cat.QCOM).kind == "qcom_flash"
    assert resolve_builtin("write_partition", cat.QCOM).kind == "qcom_flash"


def test_backup_ops_open_the_backup_page():
    for key in ("full_backup", "read_partition", "backup_nvram", "backup_efs",
                "restore_nvram", "backup_userdata"):
        assert resolve_builtin(key, cat.MTK) == BuiltinAction("open_page", page="backup")


def test_unknown_key_is_unavailable():
    a = resolve_builtin("teleport", cat.MTK)
    assert a.kind == "unavailable" and a.reason == "not_wired"
