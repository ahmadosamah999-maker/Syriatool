"""Tests for the Samsung Odin flash flow brain (pure Python, no Qt, no device)."""
import pytest

from sryatool.engines.samsung_engine import SamsungFlashPlan
from sryatool.ui.samsung_flash_flow import SLOTS, FlashFlowError, SamsungFlashFlow


class FakeEngine:
    """Stand-in for SamsungEngine: records the paths it was planned with and
    returns a scripted plan."""

    def __init__(self, plan: SamsungFlashPlan, writing_enabled: bool = True):
        self._plan = plan
        self.writing_enabled = writing_enabled
        self.planned_with: list[str] | None = None

    def plan_flash(self, paths, device_info=None, verify_md5=True):
        self.planned_with = list(paths)
        return self._plan


GOOD_PLAN = SamsungFlashPlan(
    ok=True, slots=("BL", "AP", "CP", "CSC"),
    writable_partitions=("boot", "system", "vendor"),
    excluded_protected=("efs", "nv_data"),
    model="SM-A260F", bit_version=3)


def _ready_flow(**kw):
    """A flow with every gate satisfied and Heimdall present."""
    flow = SamsungFlashFlow(
        engine=FakeEngine(GOOD_PLAN),
        confirmed_ownership=True,
        license_token="voucher-xyz",
        heimdall_locator=lambda _bundle: ["heimdall"],
        **kw)
    flow.set_archive("AP", "/fw/AP.tar.md5")
    flow.plan()
    return flow


def test_archives_are_returned_in_odin_order():
    flow = SamsungFlashFlow(engine=FakeEngine(GOOD_PLAN))
    flow.set_archive("CSC", "/fw/CSC.tar.md5")
    flow.set_archive("BL", "/fw/BL.tar.md5")
    flow.set_archive("AP", "/fw/AP.tar.md5")
    assert flow.archive_paths() == ["/fw/BL.tar.md5", "/fw/AP.tar.md5", "/fw/CSC.tar.md5"]
    assert list(SLOTS) == ["BL", "AP", "CP", "CSC"]


def test_set_archive_rejects_unknown_slot():
    flow = SamsungFlashFlow(engine=FakeEngine(GOOD_PLAN))
    with pytest.raises(FlashFlowError) as exc:
        flow.set_archive("MODEM", "/fw/x.tar")
    assert exc.value.reason == "bad_slot"


def test_clearing_an_archive_and_invalidating_the_plan():
    flow = SamsungFlashFlow(engine=FakeEngine(GOOD_PLAN))
    flow.set_archive("AP", "/fw/AP.tar.md5")
    flow.plan()
    assert flow.current_plan is not None
    flow.set_archive("AP", None)              # remove it
    assert flow.has_firmware() is False
    assert flow.current_plan is None          # plan invalidated


def test_plan_requires_firmware():
    flow = SamsungFlashFlow(engine=FakeEngine(GOOD_PLAN))
    with pytest.raises(FlashFlowError) as exc:
        flow.plan()
    assert exc.value.reason == "no_firmware"


def test_plan_passes_paths_through_to_engine():
    engine = FakeEngine(GOOD_PLAN)
    flow = SamsungFlashFlow(engine=engine)
    flow.set_archive("BL", "/fw/BL.tar.md5")
    flow.set_archive("AP", "/fw/AP.tar.md5")
    flow.plan()
    assert engine.planned_with == ["/fw/BL.tar.md5", "/fw/AP.tar.md5"]


def test_fully_satisfied_flow_is_ready():
    flow = _ready_flow()
    assert flow.blocking_reasons() == []
    assert flow.ready_to_write() is True


def test_read_only_engine_blocks_write():
    flow = SamsungFlashFlow(
        engine=FakeEngine(GOOD_PLAN, writing_enabled=False),
        confirmed_ownership=True, license_token="t",
        heimdall_locator=lambda _b: ["heimdall"])
    flow.set_archive("AP", "/fw/AP.tar.md5")
    flow.plan()
    assert flow.ready_to_write() is False
    assert any("القراءة فقط" in r for r in flow.blocking_reasons())


def test_unconfirmed_ownership_blocks_write():
    flow = _ready_flow()
    flow.confirmed_ownership = False
    assert flow.ready_to_write() is False
    assert any("ملك العميل" in r for r in flow.blocking_reasons())


def test_missing_license_blocks_write():
    flow = _ready_flow()
    flow.license_token = ""
    assert flow.ready_to_write() is False
    assert any("الترخيص" in r for r in flow.blocking_reasons())


def test_missing_heimdall_blocks_write():
    flow = SamsungFlashFlow(
        engine=FakeEngine(GOOD_PLAN), confirmed_ownership=True,
        license_token="t", heimdall_locator=lambda _b: None)
    flow.set_archive("AP", "/fw/AP.tar.md5")
    flow.plan()
    assert flow.ready_to_write() is False
    assert any("Heimdall" in r for r in flow.blocking_reasons())


def test_bad_md5_plan_surfaces_its_error_and_blocks():
    bad = SamsungFlashPlan(ok=False, errors=("AP.tar.md5: فشل التحقق من بصمة MD5",))
    flow = SamsungFlashFlow(
        engine=FakeEngine(bad), confirmed_ownership=True,
        license_token="t", heimdall_locator=lambda _b: ["heimdall"])
    flow.set_archive("AP", "/fw/AP.tar.md5")
    flow.plan()
    assert flow.ready_to_write() is False
    assert any("MD5" in r for r in flow.blocking_reasons())


def test_print_pit_argv_is_read_only():
    flow = _ready_flow()
    assert flow.print_pit_argv() == ["heimdall", "print-pit", "--no-reboot"]


def test_print_pit_requires_heimdall():
    flow = _ready_flow()
    flow.heimdall_locator = lambda _b: None
    with pytest.raises(FlashFlowError) as exc:
        flow.print_pit_argv()
    assert exc.value.reason == "no_heimdall"


def test_flash_argv_only_writes_plan_partitions():
    flow = _ready_flow()
    argv = flow.flash_argv({"boot": "/x/boot.img", "system": "/x/system.img"})
    assert argv == ["heimdall", "flash", "--boot", "/x/boot.img",
                    "--system", "/x/system.img", "--no-reboot"]


def test_flash_argv_refuses_protected_partition():
    flow = _ready_flow()  # plan writable = boot/system/vendor; efs is excluded
    with pytest.raises(FlashFlowError) as exc:
        flow.flash_argv({"efs": "/x/efs.img"})
    assert exc.value.reason == "protected"


def test_flash_argv_blocked_when_not_ready():
    flow = _ready_flow()
    flow.license_token = ""  # a gate fails
    with pytest.raises(FlashFlowError) as exc:
        flow.flash_argv({"boot": "/x/boot.img"})
    assert exc.value.reason == "not_ready"


def test_only_protected_partitions_blocks_write():
    only_protected = SamsungFlashPlan(
        ok=True, writable_partitions=(), excluded_protected=("efs", "nv_data"))
    flow = SamsungFlashFlow(
        engine=FakeEngine(only_protected), confirmed_ownership=True,
        license_token="t", heimdall_locator=lambda _b: ["heimdall"])
    flow.set_archive("AP", "/fw/AP.tar.md5")
    flow.plan()
    assert flow.ready_to_write() is False
    assert any("محمية فقط" in r for r in flow.blocking_reasons())
