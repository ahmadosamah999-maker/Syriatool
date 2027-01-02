"""The gate every processor and every operation must pass, on a simulated phone.

The cases come from the app's own registries, so:

* a new processor (MTK hwcode, Qualcomm HWID, SPD preset) is tested as soon as it is added;
* a new operation or a newly wired Workspace button fails here until it is declared below
  and works on the simulated phone.

Nothing may be skipped (see ``test_the_gate_has_no_way_out``). Passing proves the app's
logic against the tools' assumed output, not that a real phone works: see
docs/hardware-verification.md.
"""

from __future__ import annotations

import ast
import json
import tomllib
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from support.bench import PROTECTED, TYPICAL, make_bench
from sryatool.core import maintenance_profiles
from sryatool.core.chips import _PLATFORMS as MTK_CHIPS
from sryatool.core.chips import normalize_platform
from sryatool.core.maintenance_profiles import load_profiles
from sryatool.core.models_db import VALID_OPERATIONS
from sryatool.core.pac_extractor import load_spd_profiles
from sryatool.core.qcom_loaders import QCOM_SOC_HWIDS, normalize_hwid
from sryatool.core.types import Partition
from sryatool.engines.adb_engine import FRP_RESET_COMMANDS, AdbTask
from sryatool.engines.service_tools import CHROME_URL, YOUTUBE_URL, open_youtube_or_chrome
from sryatool.ui import workspace_catalog
from sryatool.ui.workspace_builtins import resolve_builtin

ROOT = Path(__file__).resolve().parents[1]
PROFILES = {p.id: p for p in load_profiles(str(ROOT / "config" / "maintenance_profiles.json"))}
# The file itself: load_spd_profiles silently drops a preset with a bad address.
SPD_PRESETS = json.loads(
    (ROOT / "loaders" / "spd_profiles.json").read_text(encoding="utf-8-sig"))["presets"]


def ignore(*_args):
    pass


def refuse_protected(bench) -> None:
    """Every protected partition is on the phone, and neither layer will erase it."""
    for name in PROTECTED[bench.platform]:
        assert name in bench.phone.sizes
        assert not bench.engine.wipe([name], ignore).ok, name
        with pytest.raises(Exception, match="not allowed"):
            bench.backend.erase_partition(name, ignore)
    assert bench.phone.changes == []


def erase_cache(bench) -> None:
    result = bench.engine.wipe(["cache"], ignore)
    assert result.ok, result.error
    assert bench.phone.changes == [("erase", "cache")]
    assert bench.phone.is_blank("cache")


# --- Processors --------------------------------------------------------------------------

@pytest.mark.parametrize("code", MTK_CHIPS, ids=lambda code: f"{code:#06x}")
def test_mtk_processor(code, tmp_path):
    names = MTK_CHIPS[code]
    assert names and [normalize_platform(n) for n in names] == list(names)
    bench = make_bench(tmp_path, "mtk", {"hwcode": f"{code:#x}"})

    info = bench.engine.read_info()
    assert info.chipset == "/".join(names), info.extra
    assert info.extra["hwcode"] == f"{code:#x}"
    refuse_protected(bench)
    erase_cache(bench)

    other = next(n for chip in MTK_CHIPS.values() for n in chip if n not in names)
    assert not flash_mtk(bench, tmp_path, platform=other).ok
    assert bench.phone.changes == [("erase", "cache")], "firmware of another chip was written"
    for name in names:
        result = flash_mtk(bench, tmp_path, platform=name)
        assert result.ok, result.error
    assert bench.phone.read("boot").startswith(IMAGE)


@pytest.mark.parametrize("hwid", QCOM_SOC_HWIDS)
def test_qualcomm_processor(hwid, tmp_path):
    assert normalize_hwid(hwid) == hwid, "it could never match a phone"
    assert QCOM_SOC_HWIDS[hwid]
    bench = make_bench(tmp_path, "qcom", {"hwid": hwid})

    info = bench.engine.read_info()
    assert info.chipset == "/".join(QCOM_SOC_HWIDS[hwid]), info.extra
    assert hwid in info.extra["loader_files"]
    refuse_protected(bench)
    erase_cache(bench)

    result = flash_qualcomm(bench, tmp_path)
    assert result.ok, result.error
    assert (result.written, result.skipped) == (["boot_a"], ["xbl_a"])
    assert bench.phone.changes == [("erase", "cache"), ("write", "boot_a")]
    assert bench.phone.read("boot_a").startswith(IMAGE)


@pytest.mark.parametrize("preset", SPD_PRESETS, ids=lambda preset: preset["chip"])
def test_spd_processor(preset, tmp_path):
    loaded = [p for p in load_spd_profiles(str(ROOT / "loaders")) if p["chip"] == preset["chip"]]
    assert len(loaded) == 1, "the app drops this preset, or it is listed twice"
    addresses = [hex(int(preset[key], 16)) for key in ("fdl1_addr", "fdl2_addr")]
    names = [name.strip() for name in preset["chip"].split("/")]
    assert all(names)
    for index, name in enumerate(names):
        bench = make_bench(tmp_path / str(index), "spd", {
            "chip": f"Unisoc {name}", "preset": preset["chip"], "fdl": addresses,
            "sent": [loaded[0]["fdl1_addr"], loaded[0]["fdl2_addr"]],
        })
        info = bench.engine.read_info()
        assert info.chipset == f"Unisoc {name}", info.extra
    refuse_protected(bench)
    erase_cache(bench)


def test_no_mtk_processor_is_listed_twice():
    """Python keeps only the last of two equal keys, so a chip would vanish unnoticed."""
    tree = ast.parse((ROOT / "src/sryatool/core/chips.py").read_text(encoding="utf-8"))
    table = next(node.value for node in tree.body
                 if isinstance(node, ast.AnnAssign) and node.target.id == "_PLATFORMS")
    codes = Counter(key.value for key in table.keys)
    assert [hex(code) for code, count in codes.items() if count > 1] == []


def test_every_platform_has_a_simulated_phone():
    simulated = set(TYPICAL)
    assert set(maintenance_profiles.PLATFORMS) == simulated
    # Samsung download mode has no processor registry; its flow is tested on its own.
    assert set(workspace_catalog.PLATFORMS) == simulated | {"samsung"}
    # MTP is a running phone with debugging off: read and browser only. It may not
    # gain a maintenance profile or a full-control slot without a simulated phone here.
    assert "mtp" in workspace_catalog.ALL_PLATFORMS and "mtp" not in workspace_catalog.PLATFORMS
    assert "mtp" not in {p.platform for p in PROFILES.values()}


# --- Operations --------------------------------------------------------------------------

@dataclass(frozen=True)
class Erase:
    """Erases exactly these partitions and reads them back."""
    platform: str
    targets: tuple[str, ...]


@dataclass(frozen=True)
class Command:
    """Sends exactly these commands; the tool's exit code is the only evidence."""
    platform: str
    changes: tuple[tuple[str, ...], ...]
    write_lock: bool = False


@dataclass(frozen=True)
class Read:
    """Must never change the phone."""


@dataclass(frozen=True)
class Flash:
    """Writes partitions and reads them back."""


OPERATIONS = {
    "read_info": Read(),
    "backup_partitions": Read(),
    "fastboot_getvar_all": Read(),
    "mtk_flash_scatter": Flash(),
    "mtk_erase_frp": Erase("mtk", ("frp", "persistent")),
    "mtk_clear_cache": Erase("mtk", ("cache",)),
    "mtk_fix_logo_hang": Erase("mtk", ("userdata", "metadata")),
    "spd_erase_frp": Erase("spd", ("persist", "frp")),
    "spd_clear_cache": Erase("spd", ("cache",)),
    "spd_reset_data": Erase("spd", ("userdata", "metadata", "misc")),
    "qcom_erase_frp": Erase("qcom", ("frp", "config")),
    "qcom_clear_cache": Erase("qcom", ("cache",)),
    "qcom_reset_data": Erase("qcom", ("userdata", "metadata")),
    "mtk_unlock_bootloader": Command("mtk", (("command", "da", "seccfg", "unlock"),), True),
    "mtk_lock_bootloader": Command("mtk", (("command", "da", "seccfg", "lock"),), True),
    "adb_frp_reset": Command("adb", tuple(("command", *c) for c in FRP_RESET_COMMANDS)),
    "adb_wipe_storage": Command("adb", (("command", "shell", "rm", "-rf", "/sdcard/*"),)),
    "fastboot_erase_frp": Command("fastboot", (("erase", "frp"),)),
    "fastboot_erase_config": Command("fastboot", (("erase", "config"),)),
    "fastboot_unlock_bootloader": Command("fastboot", (("command", "flashing", "unlock"),)),
    "fastboot_reboot": Command("fastboot", (("command", "reboot"),)),
}
# CLAUDE.md wants every erase read back. Fastboot cannot read partitions, so these two
# report success on the tool's word alone. Do not add to this list.
UNVERIFIED_ERASES = {"fastboot_erase_frp", "fastboot_erase_config"}

# What each wired Workspace button does. Unwired ones only show a message.
WORKSPACE = {
    "read_info": {p: "info" for p in ("mtk", "spd", "qcom", "adb", "fastboot", "samsung", "mtp")},
    "partition_map": {"mtk": "partition_map", "qcom": "partition_map", "spd": "partition_map"},
    "bootloader_status": {p: "info" for p in ("mtk", "qcom", "fastboot", "adb")},
    "read_imei": {p: "info" for p in ("mtk", "qcom", "spd", "adb")},
    "battery_health": {"adb": "info"},
    "save_report": {p: "save_report" for p in ("mtk", "spd", "qcom", "adb", "fastboot", "samsung", "mtp")},
    "open_youtube": {"mtp": "browser", "adb": "browser"},
    "open_chrome": {"mtp": "browser", "adb": "browser"},
    "samsung_enable_adb": {"mtp": "service_tool", "adb": "service_tool", "samsung": "service_tool"},
    "mtk_meta_info": {"mtk": "service_tool"},
    "mtk_meta_adb": {"mtk": "service_tool"},
    "flash_firmware": {"mtk": "mtk_flash", "spd": "spd_hub", "qcom": "qcom_flash"},
    "flash_four_files": {"samsung": "samsung_flash"},
    "write_partition": {"mtk": "mtk_flash", "spd": "spd_hub", "qcom": "qcom_flash"},
    "write_boot": {"mtk": "mtk_flash", "qcom": "qcom_flash"},
    "write_vbmeta": {"mtk": "mtk_flash", "qcom": "qcom_flash"},
    "verify_flash": {"mtk": "mtk_flash", "spd": "spd_hub", "qcom": "qcom_flash",
                     "samsung": "samsung_flash"},
    "full_backup": {p: "backup" for p in ("mtk", "spd", "qcom", "fastboot")},
    "read_partition": {p: "backup" for p in ("mtk", "spd", "qcom", "fastboot")},
    "backup_nvram": {"mtk": "backup", "spd": "backup"},
    "restore_nvram": {"mtk": "backup", "spd": "backup"},
    "backup_efs": {"qcom": "backup"},
    "restore_efs": {"qcom": "backup"},
    "backup_userdata": {"adb": "backup", "samsung": "backup"},
    "restore_userdata": {"adb": "backup", "samsung": "backup"},
    "reboot_system": {"mtk": "reboot", "samsung": "reboot",
                      "adb": "adb_reboot", "fastboot": "adb_reboot"},
    "reboot_fastboot": {"adb": "adb_reboot", "fastboot": "adb_reboot"},
    "reboot_recovery": {"adb": "adb_reboot", "fastboot": "adb_reboot"},
    "reboot_download": {"adb": "adb_reboot"},
    "reboot_edl": {"adb": "adb_reboot", "fastboot": "adb_reboot"},
    "reboot_meta": {"mtk": "service_tool"},
}
# The fastboot engine does not allow "reboot edl", so this button always reports failure.
REFUSED_BUTTONS = {("reboot_edl", "fastboot")}

IMAGE = b"SIMULATED FIRMWARE IMAGE" * 100


def of_kind(*kinds) -> list[str]:
    return [name for name, spec in OPERATIONS.items() if isinstance(spec, kinds)]


def flash_mtk(bench, tmp_path, platform="MT6765", names=("boot",)):
    parts = []
    for index, name in enumerate(names):
        (tmp_path / f"{name}.img").write_bytes(IMAGE)
        parts.append(Partition(name, index * 0x100000, bench.phone.sizes[name], index,
                               "EMMC_USER", True, f"{name}.img"))
    return bench.engine.flash(parts, list(names), str(tmp_path), ignore, platform=platform)


def flash_qualcomm(bench, tmp_path):
    rows = []
    for name in ("boot_a", "xbl_a"):
        (tmp_path / f"{name}.img").write_bytes(IMAGE)
        rows.append(f'<program SECTOR_SIZE_IN_BYTES="4096" filename="{name}.img" label="{name}" '
                    'num_partition_sectors="32" physical_partition_number="4" start_sector="8"/>')
    xml = tmp_path / "rawprogram4.xml"
    xml.write_text(f"<data>{''.join(rows)}</data>", encoding="utf-8")
    return bench.engine.flash_rawprogram(str(xml), str(tmp_path), None, ignore)


def test_every_operation_is_declared():
    """If this fails you added an operation: declare it in OPERATIONS, exactly."""
    assert set(OPERATIONS) == set(VALID_OPERATIONS) | set(PROFILES)


@pytest.mark.parametrize("name", of_kind(Erase, Command))
def test_operation_does_exactly_what_is_declared(name, tmp_path):
    spec = OPERATIONS[name]
    assert PROFILES[name].platform == spec.platform
    bench = make_bench(tmp_path, spec.platform)
    result = bench.run(PROFILES[name])
    assert result.ok, result.lines
    if isinstance(spec, Erase):
        assert bench.phone.changes == [("erase", target) for target in spec.targets]
        blank = {part for part in bench.phone.sizes if bench.phone.is_blank(part)}
        assert blank == set(spec.targets)
    else:
        assert bench.phone.changes == list(spec.changes)


@pytest.mark.parametrize("name", of_kind(Erase, Command))
def test_operation_reports_a_failing_tool(name, tmp_path):
    bench = make_bench(tmp_path, OPERATIONS[name].platform, fault="tool_error")
    assert not bench.run(PROFILES[name]).ok
    assert len(bench.phone.changes) == 1, "it went on after a failure"


@pytest.mark.parametrize("name", [
    name for name in of_kind(Erase, Command)
    if isinstance(OPERATIONS[name], Erase) or OPERATIONS[name].write_lock])
def test_operation_is_refused_while_writing_is_locked(name, tmp_path):
    spec = OPERATIONS[name]
    bench = make_bench(tmp_path, spec.platform, writing=False)
    assert not bench.run(PROFILES[name]).ok
    # The service asks first, so its refusal says nothing about the layers below it.
    if isinstance(spec, Erase):
        assert not bench.engine.wipe(list(spec.targets), ignore).ok
        with pytest.raises(Exception, match="disabled"):
            bench.backend.erase_partition(spec.targets[0], ignore)
    else:
        for command in PROFILES[name].commands:
            with pytest.raises(Exception, match="disabled"):
                bench.backend.run_service_command(list(command))
    assert bench.phone.changes == []


@pytest.mark.parametrize("name", of_kind(Erase))
def test_erase_that_did_nothing_is_reported(name, tmp_path):
    bench = make_bench(tmp_path, OPERATIONS[name].platform, fault="ignored")
    assert not bench.run(PROFILES[name]).ok
    assert bench.phone.changes, "nothing was tried"


# SpdBackend only reads back the first 64 KiB, so it cannot notice this.
@pytest.mark.parametrize("name", [
    name for name in of_kind(Erase) if OPERATIONS[name].platform != "spd"])
def test_erase_that_stopped_half_way_is_reported(name, tmp_path):
    bench = make_bench(tmp_path, OPERATIONS[name].platform, fault="partial")
    assert not bench.run(PROFILES[name]).ok


@pytest.mark.parametrize("name", of_kind(Erase))
def test_erase_operation_can_never_reach_a_protected_partition(name, tmp_path):
    profile, spec = PROFILES[name], OPERATIONS[name]
    bench = make_bench(tmp_path, spec.platform)
    for protected in PROTECTED[spec.platform]:
        for targets in ((protected,), (*spec.targets, protected)):
            assert not bench.run(replace(profile, target_partitions=targets)).ok, targets
    assert bench.phone.changes == []


FORBIDDEN_COMMANDS = {
    "mtk": (("e", "nvram"), ("w", "preloader", "x.bin"), ("da", "seccfg", "unlock", "nvram")),
    "adb": (("shell", "dd", "if=/dev/zero", "of=/dev/block/by-name/nvram"),
            ("shell", "settings", "put", "global", "adb_enabled", "0"),
            ("reboot", "recovery", ";", "rm")),
    "fastboot": (("erase", "modemst1"), ("erase", "persist_a"), ("flash", "xbl", "x.elf"),
                 ("oem", "writeimei", "0")),
}


@pytest.mark.parametrize("name", of_kind(Command))
def test_command_operation_sends_nothing_outside_the_whitelist(name, tmp_path):
    profile = PROFILES[name]
    bench = make_bench(tmp_path, profile.platform)
    for command in FORBIDDEN_COMMANDS[profile.platform]:
        # Nothing runs, not even the allowed commands before it.
        assert not bench.run(replace(profile, commands=(*profile.commands, command))).ok, command
    assert bench.phone.changes == []


def test_only_the_known_erases_go_unverified(tmp_path):
    believed = set()
    for name in of_kind(Command):
        spec = OPERATIONS[name]
        if any(change[0] == "erase" for change in spec.changes):
            bench = make_bench(tmp_path / name, spec.platform, fault="ignored")
            if bench.run(PROFILES[name]).ok:
                believed.add(name)
    assert believed == UNVERIFIED_ERASES


# --- Reading and writing files -----------------------------------------------------------

@pytest.mark.parametrize("platform", ["mtk", "spd", "qcom", "adb"])
def test_read_info(platform, tmp_path):
    bench = make_bench(tmp_path, platform, writing=False)
    info = bench.engine.read_info()
    assert "status" not in info.extra, info.extra
    if platform == "adb":
        assert (info.brand, info.model, info.battery) == ("Simulated", "SIM-1", 77)
    else:
        assert info.chipset and info.storage
    assert bench.phone.changes == []


def test_fastboot_getvar_all(tmp_path):
    bench = make_bench(tmp_path / "ok", "fastboot")
    assert bench.run(PROFILES["fastboot_getvar_all"]).ok
    assert bench.phone.changes == []
    bench = make_bench(tmp_path / "bad", "fastboot", fault="tool_error")
    assert not bench.run(PROFILES["fastboot_getvar_all"]).ok


@pytest.mark.parametrize("platform", ["mtk", "spd", "qcom"])
def test_backup_partitions(platform, tmp_path):
    identity = PROTECTED[platform][-1]
    wanted = ["boot_a" if platform == "qcom" else "boot", identity]
    bench = make_bench(tmp_path / "ok", platform, writing=False)
    result = bench.engine.backup(bench.engine.list_partitions(), wanted, str(tmp_path / "out"), ignore)
    assert result.ok, result.error
    saved = {Path(path).stem: Path(path).read_bytes() for path in result.saved}
    assert saved == {name: bench.phone.read(name) for name in wanted}
    assert bench.phone.changes == []

    bench = make_bench(tmp_path / "bad", platform, fault="short_read")
    result = bench.engine.backup(bench.engine.list_partitions(), wanted, str(tmp_path / "bad"), ignore)
    assert not result.ok and result.saved == []


def test_mtk_flash_scatter(tmp_path):
    bench = make_bench(tmp_path / "ok", "mtk")
    result = flash_mtk(bench, tmp_path, names=("preloader", "boot", "nvram"))
    assert result.ok, result.error
    assert (result.written, result.skipped) == (["boot"], ["preloader", "nvram"])
    assert bench.phone.changes == [("write", "boot")]

    bench = make_bench(tmp_path / "locked", "mtk", writing=False)
    assert not flash_mtk(bench, tmp_path).ok
    assert bench.phone.changes == []


@pytest.mark.parametrize("fault", ["tool_error", "ignored", "partial"])
def test_failed_flash_is_reported(fault, tmp_path):
    for platform, flash in (("mtk", flash_mtk), ("qcom", flash_qualcomm)):
        bench = make_bench(tmp_path / platform, platform, fault=fault)
        result = flash(bench, tmp_path)
        assert not result.ok and result.written == [], platform
        assert len(bench.phone.changes) == 1


def test_qualcomm_flash_is_refused_while_writing_is_locked(tmp_path):
    bench = make_bench(tmp_path, "qcom", writing=False)
    assert not flash_qualcomm(bench, tmp_path).ok
    assert bench.phone.changes == []


# --- Workspace buttons -------------------------------------------------------------------

def test_every_wired_workspace_button_is_declared():
    """If this fails you wired a button: declare it in WORKSPACE."""
    wired: dict[str, dict[str, str]] = {}
    for op in workspace_catalog.OPERATIONS:
        for platform in op.platforms:
            action = resolve_builtin(op.key, platform)
            if action.kind != "unavailable":
                wired.setdefault(op.key, {})[platform] = action.page or action.kind
    assert wired == WORKSPACE


@pytest.mark.parametrize("key,platform", [
    (key, platform) for key, kinds in WORKSPACE.items()
    for platform, kind in kinds.items() if kind == "adb_reboot"])
def test_reboot_button(key, platform, tmp_path):
    command = resolve_builtin(key, platform).args
    for fault in (None, "tool_error"):
        bench = make_bench(tmp_path / str(fault), platform, fault=fault)
        result = bench.engine.run_task(AdbTask(key, "", (command,)), ignore)
        if (key, platform) in REFUSED_BUTTONS:
            assert not result.ok and bench.phone.changes == []
        else:
            assert result.ok == (fault is None)
            assert bench.phone.changes == [("command", *command)]


BROWSER_URLS = {"open_youtube": YOUTUBE_URL, "open_chrome": CHROME_URL}


def test_browser_button_opens_the_url_over_adb(tmp_path):
    """The browser buttons, run for real over ADB. Their MTP path is Windows WPD /
    raw USB, which is not simulated, so only the ADB seam runs here."""
    assert {key for key, places in WORKSPACE.items()
            if "browser" in places.values()} == set(BROWSER_URLS)
    for key, url in BROWSER_URLS.items():
        assert WORKSPACE[key] == {"adb": "browser", "mtp": "browser"}
        view = ("command", "shell", "am", "start", "-a",
                "android.intent.action.VIEW", "-d", url)
        for fault in (None, "tool_error"):
            bench = make_bench(tmp_path / f"{key}-{fault}", "adb", fault=fault)
            result = open_youtube_or_chrome(
                url, bench.engine, ignore,
                mtp_send_fn=lambda _u: False,               # never touch real USB
                wpd_send_fn=lambda _u, _emit: (False, ""))  # never touch real WPD
            assert result.ok == (fault is None)
            assert bench.phone.changes == [view]


@pytest.mark.parametrize("platform", ["mtk", "spd", "qcom"])
def test_partition_map_is_read_only(platform, tmp_path):
    bench = make_bench(tmp_path, platform, writing=False)
    parts = bench.engine.list_partitions()
    assert parts and all(p.size > 0 for p in parts)
    assert bench.phone.changes == []


def test_mtk_reboot_button(tmp_path):
    for fault in (None, "tool_error"):
        bench = make_bench(tmp_path / str(fault), "mtk", fault=fault)
        assert bench.engine.reboot_normal().ok == (fault is None)
        assert bench.phone.changes == [("command", "reset")]


# --- No way around -----------------------------------------------------------------------

WAYS_OUT = {
    "skip", "skipif", "xfail", "importorskip", "SkipTest", "__test__",
    "collect_ignore", "collect_ignore_glob", "pytest_ignore_collect",
    "pytest_collection_modifyitems", "pytest_collection_finish", "pytest_deselected",
    "pytest_runtest_makereport", "pytest_runtest_protocol", "pytest_pyfunc_call",
}


def ways_out(source: str) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(source)):
        for field in ("id", "attr", "name"):
            value = getattr(node, field, None)
            if isinstance(value, str) and value in WAYS_OUT:
                found.add(value)
    return found


def test_the_gate_has_no_way_out():
    files = [Path(__file__), *(ROOT / "tests" / "support").glob("*.py"),
             *(p for p in (ROOT / "conftest.py", ROOT / "tests" / "conftest.py") if p.exists())]
    found = {path.name: ways_out(path.read_text(encoding="utf-8")) for path in files}
    assert {name: ways for name, ways in found.items() if ways} == {}


@pytest.mark.parametrize("source", [
    "@pytest.mark.skip\ndef test_a(): pass",
    "@pytest.mark.skipif(True, reason='')\ndef test_a(): pass",
    "@pytest.mark.xfail\ndef test_a(): pass",
    "from pytest import skip as later",
    "def test_a(): pytest.skip('later')",
    "def pytest_collection_modifyitems(items): items.clear()",
    "__test__ = False",
])
def test_the_guard_sees_each_way_out(source):
    assert ways_out(source)


def test_pytest_is_not_configured_around_the_gate():
    options = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pytest_options = options["tool"]["pytest"]["ini_options"]
    assert pytest_options["testpaths"] == ["tests"]
    assert "addopts" not in pytest_options
    # Any of these would take the place of pyproject.toml.
    assert [n for n in ("pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml")
            if (ROOT / n).exists()] == []


def test_pull_requests_run_the_gate():
    workflow = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
    assert "\n  pull_request:\n" in workflow
    assert "pytest -q -o addopts= tests/test_conformance_gate.py\n" in workflow
    assert "continue-on-error" not in workflow and "paths-ignore" not in workflow
