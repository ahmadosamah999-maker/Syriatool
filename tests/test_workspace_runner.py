"""Tests for the Workspace maintenance dispatch layer (no Qt needed)."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.maintenance_profiles import load_profiles
from sryatool.core.maintenance_service import MaintenanceResult
from sryatool.ui.workspace_runner import (
    ConfirmationRequired,
    WorkspaceRunner,
    needs_confirmation,
)

PROFILES_PATH = str(Path(__file__).parents[1] / "config" / "maintenance_profiles.json")


class _FakeService:
    """Records the run call and returns a fixed result."""

    def __init__(self):
        self.calls = []

    def run(self, profile, value, token, on_line, on_progress, on_phase,
            wait_timeout=None):
        self.calls.append(profile.id)
        on_line("done")
        return MaintenanceResult(True, ["ok"])


def _runner():
    return WorkspaceRunner(_FakeService(), load_profiles(PROFILES_PATH))


def test_profiles_are_filtered_by_platform():
    runner = _runner()
    mtk = {p.id for p in runner.profiles_for("mtk")}
    assert {"mtk_erase_frp", "mtk_unlock_bootloader"} <= mtk
    assert all(not p.id.startswith("spd_") for p in runner.profiles_for("mtk"))
    assert {p.id for p in runner.profiles_for("adb")} == {"adb_frp_reset", "adb_wipe_storage"}


def test_destructive_and_frp_profiles_need_confirmation():
    runner = _runner()
    for pid in ("mtk_erase_frp", "mtk_fix_logo_hang", "mtk_unlock_bootloader",
                "spd_reset_data", "qcom_erase_frp", "adb_frp_reset",
                "fastboot_erase_frp", "fastboot_unlock_bootloader"):
        assert runner.needs_confirmation(runner.by_id(pid)), pid


def test_read_and_reboot_profiles_do_not_need_confirmation():
    runner = _runner()
    assert not runner.needs_confirmation(runner.by_id("fastboot_getvar_all"))
    assert not runner.needs_confirmation(runner.by_id("fastboot_reboot"))


def test_run_without_confirmation_is_refused():
    runner = _runner()
    frp = runner.by_id("mtk_erase_frp")
    with pytest.raises(ConfirmationRequired):
        runner.run_profile(frp, confirmed=False, token=SimpleNamespace())
    assert runner._service.calls == []  # nothing ran


def test_confirmed_run_delegates_to_service():
    runner = _runner()
    frp = runner.by_id("mtk_erase_frp")
    seen = []
    result = runner.run_profile(
        frp, confirmed=True, token=SimpleNamespace(), on_line=seen.append)
    assert result.ok and result.lines == ["ok"]
    assert runner._service.calls == ["mtk_erase_frp"]
    assert "done" in seen


def test_non_gated_profile_runs_without_confirmation():
    runner = _runner()
    getvar = runner.by_id("fastboot_getvar_all")
    result = runner.run_profile(getvar, confirmed=False, token=SimpleNamespace())
    assert result.ok
    assert runner._service.calls == ["fastboot_getvar_all"]


def test_needs_confirmation_is_independent_of_service():
    frp = SimpleNamespace(id="x_erase_frp", action_type="commands")
    cache = SimpleNamespace(id="x_clear_cache", action_type="erase")
    info = SimpleNamespace(id="x_getvar_all", action_type="commands")
    assert needs_confirmation(frp)
    assert needs_confirmation(cache)
    assert not needs_confirmation(info)


class _AllowGate:
    def __init__(self):
        self.calls = []

    def authorize(self, op, device):
        self.calls.append((op, device))
        return object()  # a (fake) voucher


class _DenyGate:
    def authorize(self, op, device):
        from sryatool.core.licensing import LicenseError
        raise LicenseError("insufficient_credits", "no credits")


def test_gate_authorizes_before_a_paid_operation_runs():
    gate = _AllowGate()
    runner = WorkspaceRunner(_FakeService(), load_profiles(PROFILES_PATH), gate=gate)
    frp = runner.by_id("mtk_erase_frp")
    runner.run_profile(frp, confirmed=True, token=SimpleNamespace(), device="dev-1")
    assert gate.calls == [("mtk_erase_frp", "dev-1")]
    assert runner._service.calls == ["mtk_erase_frp"]


def test_license_denial_blocks_the_operation():
    from sryatool.core.licensing import LicenseError
    runner = WorkspaceRunner(_FakeService(), load_profiles(PROFILES_PATH), gate=_DenyGate())
    frp = runner.by_id("mtk_erase_frp")
    with pytest.raises(LicenseError):
        runner.run_profile(frp, confirmed=True, token=SimpleNamespace(), device="d")
    assert runner._service.calls == []  # nothing reached the device


def test_free_profile_skips_the_license_gate():
    gate = _AllowGate()
    runner = WorkspaceRunner(_FakeService(), load_profiles(PROFILES_PATH), gate=gate)
    getvar = runner.by_id("fastboot_getvar_all")
    runner.run_profile(getvar, confirmed=False, token=SimpleNamespace())
    assert gate.calls == []  # getvar is not a paid operation
    assert runner._service.calls == ["fastboot_getvar_all"]
