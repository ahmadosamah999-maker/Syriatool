"""SpdDumpBackend against a fake spd_dump; the real one and a phone are never used here.

The fake prints what the source of github.com/TomKing062/spreadtrum_flash prints.
"""

import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from sryatool.core.maintenance_profiles import Profile
from sryatool.core.maintenance_service import CancelToken, MaintenanceService
from sryatool.core.types import DeviceInfo, DeviceMode
from sryatool.engines.spd_backend import SpdDumpBackend
from sryatool.engines.spd_engine import SpdEngine
from sryatool.ui.strings import tr

FAKE = '''
import json, os, sys, time
args = sys.argv[1:]
log = lambda text, end="\\n": print(text, end=end, file=sys.stderr, flush=True)
json.dump([args, sorted(os.listdir("."))], open(CALLS, "w"))
mode = MODE
log("Waiting for dl_diag connection (180s)")
if mode == "hang": time.sleep(60)
if mode == "nophone": log("find port failed"); sys.exit(1)
log("CHECK_BAUD bootrom"); log('BSL_REP_VER: "SPRD3\\\\0"'); log("CMD_CONNECT bootrom")
if "--kick" in args: time.sleep(60)  # it stays at its prompt
log("SEND fdl1.bin to 0x5500"); log("EXEC FDL1"); log("EXEC FDL2")
log("Read Part Done: user_partition+0x0, target: 0x8000, read: 0x8000")
table = {"prodnv": 2048, "l_fixnv1_a": 2048, "fixnv1": 2048, "fixnv2": 2048, "boot": 2048}
if "path" not in args:
    log("Device is using slot a"); log("Storage is emmc")
    if "partition_list" in args and mode != "notable":
        log("  0 %36s     256KB" % "splloader")
        for n, (name, mb) in enumerate([("prodnv", 10), ("boot_a", 64), ("userdata", 20406)]):
            log("%3d %36s %7dMB" % (n + 1, name, mb))
    if mode == "noreset": log("FDL2 >"); time.sleep(60)
    sys.exit(0)
folder = args[args.index("path") + 1]
i = args.index("path") + 2
while args[i] == "r":
    name = asked = args[i + 1]; i += 2
    if name not in table and name + "_a" in table: name += "_a"
    if name not in table: log("part not exist"); continue
    size, start = table[name], 0
    if "nv1" in name: name = name[::-1].replace("1", "2", 1)[::-1]; start = 512; size -= 512
    log("Start to read partition %s, type CTRL + C to cancel..." % name)
    if mode == "refuse": log("unexpected response (0x0080)"); continue
    got = size // 2 if mode == "short" else size
    log("[=====     ]  50.0% Speed:  9.00Mb/s", end="\\r")
    open(os.path.join(folder, asked), "wb").write(b"n" * got)
    log("Read Part Done: %s+0x%x, target: 0x%x, read: 0x%x" % (name, start, size, got))
if mode == "stuck": time.sleep(60)
'''


@pytest.fixture
def spd(tmp_path):
    def make(mode="ok"):
        script = tmp_path / "fake.py"
        script.write_text(f"CALLS = {str(tmp_path / 'calls.json')!r}\nMODE = {mode!r}\n{FAKE}",
                          encoding="utf-8")
        tool = tmp_path / "spd_dump.exe"
        for path in (tool, tmp_path / "ملف fdl1.bin", tmp_path / "f2.bin"):
            path.write_bytes(b"x")
        backend = SpdDumpBackend(str(tmp_path / "work"), command=[sys.executable, str(script)])
        backend.set_files(str(tool), str(tmp_path / "ملف fdl1.bin"), "0x5500",
                          str(tmp_path / "f2.bin"), "0x9efffe00")
        return backend
    return make


def backup(backend, tmp_path, *names, stopped=lambda: False):
    lines, progress = [], []
    result = SpdEngine(backend).backup(list(names), str(tmp_path / "out"), lines.append,
                                       progress.append, stopped)
    return result, "\n".join(lines), progress


def test_partitions_are_saved_in_one_connection(spd, tmp_path):
    import json
    result, log, progress = backup(spd(), tmp_path, "prodnv", "l_fixnv1", "fixnv1", "nr_fixnv1")
    assert result.ok, result.error
    assert [Path(p).name for p in result.saved] == ["prodnv.bin", "l_fixnv1.bin", "fixnv1.bin"]
    assert [Path(p).stat().st_size for p in result.saved] == [2048, 1536, 1536]
    assert f"{tr('wipe_skipped')}: nr_fixnv1" in log
    args, files = json.loads((tmp_path / "calls.json").read_text())
    assert args[:10] == ["--wait", "180", "fdl", "fdl1.bin", "0x5500",
                         "fdl", "fdl2.bin", "0x9efffe00", "exec", "path"]
    assert args[-1] == "reset" and {"fdl1.bin", "fdl2.bin"} <= set(files)
    assert not {"e", "erase_part", "w", "write_part", "exec_addr"} & set(args)
    assert "Speed" not in log and "EXEC" not in log and tr("spd_step_ready") in log
    assert progress == sorted(progress) and progress[-1] == 100
    assert list((tmp_path / "work").iterdir()) == []  # the technician's files are not kept


@pytest.mark.parametrize("mode", ["short", "refuse"])
def test_an_incomplete_read_is_a_failure_and_leaves_no_file(spd, tmp_path, mode):
    result, _log, _progress = backup(spd(mode), tmp_path, "prodnv")
    assert not result.ok and "prodnv" in result.error and result.saved == []
    assert list(tmp_path.glob("out/**/*.bin")) == []


def test_none_of_the_partitions_on_the_phone_is_a_failure(spd, tmp_path):
    result, _log, _progress = backup(spd(), tmp_path, "nothere")
    assert not result.ok and "nothere" in result.error


def test_no_phone_is_said_plainly(spd, tmp_path):
    result, _log, _progress = backup(spd("nophone"), tmp_path, "prodnv")
    assert not result.ok and tr("status_no_spd") in result.error


def test_waiting_can_be_stopped(spd, tmp_path):
    stop = threading.Event()
    threading.Timer(0.7, stop.set).start()
    started = time.monotonic()
    result, _log, _progress = backup(spd("hang"), tmp_path, "prodnv", stopped=stop.is_set)
    assert not result.ok and tr("status_stopped") in result.error
    assert time.monotonic() - started < 20


def test_a_tool_that_never_ends_is_closed_once_everything_is_read(spd, tmp_path):
    backend = spd("stuck")
    backend.grace = 0.5
    started = time.monotonic()
    result, _log, _progress = backup(backend, tmp_path, "prodnv")
    assert result.ok and time.monotonic() - started < 20


def test_missing_files_and_addresses_are_named_before_anything_runs(spd, tmp_path):
    backend = spd()
    assert backend.problem() == ""
    good = [str(tmp_path / "spd_dump.exe"), str(tmp_path / "f2.bin"), "0x5500",
            str(tmp_path / "f2.bin"), "0x9efffe00"]
    for index, bad in ((0, ""), (1, str(tmp_path / "gone.bin")), (2, ""), (2, "5500; x"),
                       (3, ""), (4, "0x0")):
        backend.set_files(*good[:index], bad, *good[index + 1:])
        assert backend.problem()
        result, _log, _progress = backup(backend, tmp_path, "prodnv")
        assert not result.ok and result.error == backend.problem()
    assert not (tmp_path / "calls.json").exists()


def test_erasing_is_not_offered(spd, tmp_path):
    """spd_dump erases persist when it is asked for userdata, so it is never asked."""
    engine = SpdEngine(spd())
    assert engine.writing_enabled is False
    assert not engine.wipe(["cache"], lambda *a: None).ok
    assert not (tmp_path / "calls.json").exists()
    assert MaintenanceService(SimpleNamespace(spd=engine)).why_locked("spd", "erase")


def test_the_service_backs_up_spd_without_a_usb_event(spd, tmp_path):
    service = MaintenanceService(SimpleNamespace(spd=SpdEngine(spd())),
                                 backup_dir=str(tmp_path / "out"))
    assert service.why_locked("spd", "backup") == ""
    lines, phases = [], []
    result = service.run(
        Profile("b", "L", "", "spd", "backup", target_partitions=("prodnv",)), "",
        CancelToken(), lines.append, lambda p: None, phases.append)
    assert result.ok and tr("backup_ok") in result.lines[0] and phases == ["waiting"]


# --- information, diag and restarts -----------------------------------------


def calls(tmp_path):
    import json
    return json.loads((tmp_path / "calls.json").read_text())[0]


WRITES = {"w", "e", "write_part", "erase_part", "erase_all", "repartition", "dis_avb", "e_bl",
          "exec_addr", "set_active", "verity", "w_force", "chip_uid"}


def test_information_is_read_and_the_phone_restarted(spd, tmp_path):
    info = SpdEngine(spd()).read_info(lambda: False)
    assert info.mode is DeviceMode.SPD_DOWNLOAD
    assert info.storage == "eMMC 20.0 GB"
    assert info.extra == {"boot_rom": "SPRD3", "slot": "A", "part_count": 3,
                          "part_names": "prodnv, boot_a, userdata"}
    args = calls(tmp_path)
    assert args[8:] == ["exec", "partition_list", "parts.xml", "reset"]
    assert not WRITES & set(args)
    assert list((tmp_path / "work").iterdir()) == []


@pytest.mark.parametrize("mode, code", [("nophone", "E301"), ("notable", "E302")])
def test_information_that_can_not_be_read_is_an_error(spd, mode, code):
    from sryatool.ui.problems import explain
    info = SpdEngine(spd(mode)).read_info(lambda: False)
    assert info.extra["status"] == "error" and code in explain(info.extra["error"])


def test_reading_information_can_be_stopped(spd):
    stop = threading.Event()
    threading.Timer(0.7, stop.set).start()
    info = SpdEngine(spd("hang")).read_info(stop.is_set)
    assert info.extra == {"status": "cancelled"}


def test_diag_mode_needs_only_spd_dump_and_ends_once_connected(spd, tmp_path):
    backend = spd()
    backend.set_files(str(tmp_path / "spd_dump.exe"))
    engine = SpdEngine(backend)
    assert engine.diag_problem() == "" and engine.backup_problem()
    started = time.monotonic()
    info = engine.connect_diag(lambda: False)
    assert time.monotonic() - started < 20
    assert info.extra == {"boot_rom": "SPRD3"} and info.mode is DeviceMode.SPD_DOWNLOAD
    assert calls(tmp_path) == ["--wait", "180", "--kick"]


def test_diag_mode_without_the_tool_says_which_file_is_missing(spd):
    backend = spd()
    backend.set_files()
    info = SpdEngine(backend).connect_diag(lambda: False)
    assert tr("spd_dump_file") in info.extra["error"]


def test_restart_writes_nothing(spd, tmp_path):
    SpdEngine(spd()).restart(False, lambda: False)
    assert calls(tmp_path)[8:] == ["exec", "reset"]


def test_a_restart_the_phone_did_not_confirm_raises(spd):
    backend = spd("noreset")
    backend.grace = 0.5
    with pytest.raises(RuntimeError):
        SpdEngine(backend).restart(False, lambda: False)


def test_recovery_writes_misc_so_it_waits_for_writing_to_be_unlocked(spd, tmp_path):
    """spd_dump's reboot-recovery puts "boot-recovery" in the misc partition."""
    backend = spd()
    engine = SpdEngine(backend)
    assert engine.recovery_enabled is False
    with pytest.raises(RuntimeError):
        engine.restart(True, lambda: False)
    assert not (tmp_path / "calls.json").exists()
    backend.allow_recovery = True
    engine.restart(True, lambda: False)
    assert calls(tmp_path)[8:] == ["exec", "reboot-recovery"]
    assert engine.writing_enabled is False  # erasing stays locked all the same


def test_what_spd_told_is_shown_by_name():
    from sryatool.ui.present import info_lines, key_lines
    info = DeviceInfo(DeviceMode.SPD_DOWNLOAD, storage="eMMC 20.0 GB",
                      extra={"boot_rom": "SPRD3", "part_count": 3, "part_names": "a, b, c"})
    lines = info_lines(info)
    assert lines[0].endswith("[SPD]") and f"{tr('storage')}: eMMC 20.0 GB" in lines
    assert f"{tr('spd_boot_rom')}: SPRD3" in lines and f"{tr('spd_part_count')}: 3" in lines
    assert not any("boot_rom" in line for line in lines)
    assert f"{tr('spd_boot_rom')}: SPRD3" in key_lines(info)
