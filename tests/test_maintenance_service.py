import threading
from types import SimpleNamespace

import pytest

from sryatool.core.maintenance_profiles import Profile
from sryatool.core.maintenance_service import CancelToken, MaintenanceService
from sryatool.core.types import DeviceMode
from sryatool.detect.monitor import Connected, Disconnected
from sryatool.engines.adb_engine import TaskResult
from sryatool.engines.mtk_engine import MtkEngine, ReadCancelled
from sryatool.engines.spd_engine import SpdEngine
from sryatool.ui.strings import tr


class Backend:
    """Flash storage behind the real MtkEngine or SpdEngine."""

    def __init__(self, names=("cache", "userdata", "metadata", "misc", "nvram"),
                 writing=True, on_list=lambda: None):
        self.table = {name: (0, 1) for name in names}
        self.writing_enabled = writing
        self.on_list = on_list
        self.erased, self.listed, self.cancelled = [], 0, False

    def list_partitions(self):
        self.listed += 1
        self.on_list()
        if self.cancelled:
            raise ReadCancelled("cancelled")
        return self.table

    def cancel_read(self):
        self.cancelled = True

    def erasable(self, names):
        return [n for n in names if n in self.table]

    def erase_partition(self, name, progress_cb):
        progress_cb(name, 100)
        self.erased.append(name)


class Tool:
    """adb or fastboot: gives one status after another, then keeps the last."""

    def __init__(self, *statuses):
        self.statuses = list(statuses)
        self.ran = []

    def status(self):
        return self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]

    def run_task(self, task, on_line, on_progress, *value):
        self.ran.append((task.commands, *value))
        on_line("output")
        on_progress(100)
        return TaskResult(True, 1)


def service(**engines):
    return MaintenanceService(SimpleNamespace(**engines), poll_interval=0.001)


def erase(platform, *names):
    return Profile("e", "L", "D", platform, "erase", target_partitions=names)


def commands(platform, *lines, **kwargs):
    return Profile("c", "L", "D", platform, "commands",
                   commands=tuple(tuple(line.split()) for line in lines), **kwargs)


class Run:
    def __init__(self, service, profile, value="", token=None, timeout=0.02):
        self.lines, self.progress, self.phases = [], [], []
        self.result = service.run(
            profile, value, token or CancelToken(), self.lines.append,
            self.progress.append, self.phases.append, wait_timeout=timeout)
        self.log = "\n".join(self.lines)


SPD_PHONE = Connected(DeviceMode.SPD_DOWNLOAD, 0x1782, 0x4D00)


@pytest.mark.parametrize("mode,platform", [
    (DeviceMode.MTK_BROM, "mtk"), (DeviceMode.MTK_PRELOADER, "mtk"),
    (DeviceMode.SPD_DOWNLOAD, "spd"), (DeviceMode.ADB, "adb"),
    (DeviceMode.FASTBOOT, "fastboot"), (DeviceMode.QUALCOMM_EDL, None),
    (DeviceMode.UNKNOWN, None)])
def test_usb_events_tell_the_platform(mode, platform):
    s = service()
    s.on_event(Connected(mode, 1, 2))
    assert s.connected() == platform
    s.on_event(Disconnected(1, 2))
    assert s.connected() is None


def test_waiting_finds_whichever_phone_comes_first():
    s = service(adb=Tool("none"), fastboot=Tool("none", "none", "device"))
    assert s.wait_for_device(timeout=5) == ("fastboot", "device")
    s = service(adb=Tool("none"))
    threading.Timer(0.02, s.on_event, [SPD_PHONE]).start()
    assert s.wait_for_device(timeout=5) == ("spd", "device")


def test_waiting_goes_on_until_the_customer_authorizes_adb():
    seen = []
    s = service(adb=Tool("none", "unauthorized", "unauthorized", "device"))
    assert s.wait_for_device("adb", 5, on_status=seen.append) == ("adb", "device")
    assert seen == ["none", "unauthorized"]


def test_waiting_ends_with_the_reason():
    assert service(adb=Tool("unauthorized")).wait_for_device("adb", 0.01) == (None, "unauthorized")
    assert service(adb=Tool("several")).wait_for_device("adb", 60) == (None, "several")
    token = CancelToken()
    token.cancel()
    assert service(adb=Tool("none")).wait_for_device("adb", 60, token) == (None, "cancelled")


def test_mtk_erase_checks_the_table_then_erases():
    backend = Backend()
    run = Run(service(mtk=MtkEngine(backend)), erase("mtk", "userdata", "metadata"))
    assert run.result.ok and backend.erased == ["userdata", "metadata"]
    assert backend.listed == 1 and run.phases == ["waiting", "running"]
    assert run.progress == sorted(run.progress) and run.progress[-1] == 100
    assert tr("wipe_ok") in run.log


def test_a_partition_the_phone_lacks_is_skipped_and_named():
    backend = Backend(names=("userdata", "boot"))
    run = Run(service(mtk=MtkEngine(backend)), erase("mtk", "userdata", "metadata"))
    assert run.result.ok and backend.erased == ["userdata"]
    assert f"{tr('wipe_skipped')}: metadata" in run.log


def test_nothing_runs_when_the_table_has_none_of_them():
    backend = Backend(names=("boot",))
    run = Run(service(mtk=MtkEngine(backend)), erase("mtk", "cache"))
    assert not run.result.ok and backend.erased == [] and run.phases == ["waiting"]


@pytest.mark.parametrize("platform,engine,names", [
    ("mtk", MtkEngine, ["preloader", "nvram", "nvdata", "protect1", "protect2", "nvcfg",
                        "proinfo", "seccfg", "frp"]),
    ("spd", SpdEngine, ["splloader", "uboot", "fixnv1", "fixnv2", "runtimenv1",
                        "runtimenv2", "prodnv", "frp"])])
def test_a_guarded_partition_never_reaches_the_phone(platform, engine, names):
    for name in names:
        backend = Backend(names=("cache", name))
        s = service(**{platform: engine(backend)})
        s.on_event(SPD_PHONE)
        run = Run(s, erase(platform, "cache", name))
        assert not run.result.ok and name in run.log
        assert backend.erased == [] and backend.listed == 0


def test_erasing_stays_locked_until_writing_is_enabled():
    backend = Backend(writing=False)
    run = Run(service(mtk=MtkEngine(backend)), erase("mtk", "cache"))
    assert not run.result.ok and tr("writing_locked") in run.log
    assert backend.listed == 0 and backend.erased == []


def test_spd_erases_once_the_phone_is_there():
    backend = Backend()
    s = service(spd=SpdEngine(backend))
    assert not Run(s, erase("spd", "cache")).result.ok and backend.listed == 0
    s.on_event(SPD_PHONE)
    run = Run(s, erase("spd", "userdata", "metadata", "misc"))
    assert run.result.ok and backend.erased == ["userdata", "metadata", "misc"]


def test_a_build_without_an_spd_engine_says_so():
    s = service(adb=None, spd=None)
    assert s.why_locked("spd") == tr("spd_no_engine") and s.why_locked("adb")
    run = Run(s, erase("spd", "cache"))
    assert not run.result.ok and tr("spd_no_engine") in run.log


def test_cancelling_the_wait_erases_nothing():
    token = CancelToken()
    backend = Backend(on_list=lambda: s.cancel("mtk", token))
    s = service(mtk=MtkEngine(backend))
    run = Run(s, erase("mtk", "cache"), token=token)
    assert not run.result.ok and backend.erased == []
    assert tr("status_cancelled") in run.log and run.phases == ["waiting"]


def test_a_cancel_that_misses_the_read_still_stops_the_erase():
    token = CancelToken()
    backend = Backend(on_list=token.cancel)
    run = Run(service(mtk=MtkEngine(backend)), erase("mtk", "cache"), token=token)
    assert not run.result.ok and backend.erased == []


def test_a_started_operation_can_no_longer_be_cancelled():
    token = CancelToken()
    assert token.commit() and not token.cancel()
    token = CancelToken()
    assert token.cancel() and not token.commit()


def test_adb_and_fastboot_commands_wait_then_run():
    adb, fastboot = Tool("none", "device"), Tool("none", "device")
    s = service(adb=adb, fastboot=fastboot)
    run = Run(s, commands("adb", "shell dumpsys battery"), timeout=5)
    assert run.result.ok and adb.ran == [((("shell", "dumpsys", "battery"),),)]
    assert "output" in run.log and tr("task_ok") in run.log
    assert run.phases == ["waiting", "running"]
    run = Run(s, commands("fastboot", "oem device-info {input}", requires_input=True),
              "KEY", timeout=5)
    assert run.result.ok and fastboot.ran[0][1] == "KEY" and "KEY" not in run.log


@pytest.mark.parametrize("platform", ["adb", "fastboot"])
def test_no_phone_in_time_is_a_failure(platform):
    tool = Tool("none")
    run = Run(service(**{platform: tool}), commands(platform, "reboot"))
    assert not run.result.ok and tool.ran == []
    key = "status_none" if platform == "adb" else "status_fastboot_none"
    assert tr(key) in run.result.lines[0]


def test_an_engine_that_raises_is_a_failure_not_a_crash():
    class Broken(Tool):
        def status(self):
            raise FileNotFoundError(2, "No such file or directory", "adb.exe")
    run = Run(service(adb=Broken("none")), commands("adb", "reboot"))
    assert not run.result.ok and "E601" in run.log and "No such file" not in run.log


def test_mtk_backup_saves_what_the_phone_has_and_never_needs_writing(tmp_path):
    class Reader(Backend):
        def read_info(self):
            return {}

        def read_partition(self, name, out_path, progress_cb):
            progress_cb(name, 0)
            with open(out_path, "wb") as handle:
                handle.write(b"x")
            progress_cb(name, 100)

    s = MaintenanceService(SimpleNamespace(mtk=MtkEngine(Reader(writing=False))),
                           backup_dir=str(tmp_path))
    assert s.why_locked("mtk", "backup") == "" and s.why_locked("mtk", "erase")
    run = Run(s, Profile("b", "L", "", "mtk", "backup", target_partitions=("nvram", "proinfo")))
    assert run.result.ok and [p.name for p in tmp_path.rglob("*.bin")] == ["nvram.bin"]
    assert f"{tr('wipe_skipped')}: proinfo" in run.log

    run = Run(s, Profile("b", "L", "", "mtk", "backup", target_partitions=("proinfo",)))
    assert not run.result.ok


def test_a_stop_during_an_mtk_backup_ends_it_before_the_next_partition(tmp_path):
    token, read = CancelToken(), []

    class Reader(Backend):
        def read_info(self):
            return {}

        def read_partition(self, name, out_path, progress_cb):
            progress_cb(name, 0)
            read.append(name)
            with open(out_path, "wb") as handle:
                handle.write(b"x")
            token.cancel()

    s = MaintenanceService(SimpleNamespace(mtk=MtkEngine(Reader())), backup_dir=str(tmp_path))
    run = Run(s, Profile("b", "L", "", "mtk", "backup", target_partitions=("cache", "nvram")),
              token=token)
    assert not run.result.ok and read == ["cache"]
    assert tr("status_stopped") in run.result.lines[0]
