from pathlib import Path

import pytest

from sryatool.core.types import DeviceMode, Partition
from sryatool.engines.mtk_engine import SAFE_WIPE_PARTITIONS
from sryatool.engines.mtk_engine import MtkEngine as RealMtkEngine
from sryatool.engines.mtk_engine import ReadCancelled
from sryatool.scatter.parser import PROTECTED_PARTITIONS, is_protected
from sryatool.ui.strings import tr


class MtkEngine(RealMtkEngine):
    """Flashes firmware made for the fake phone's own chip, unless told otherwise."""

    def flash(self, *args, platform="MT6765", **kwargs):
        return super().flash(*args, platform=platform, **kwargs)


class FakeBackend:
    writes: list = []  # reset for every test

    def __init__(self):
        self.reads = []

    def read_info(self):
        return {"chipset": "MT6765", "storage": "EMMC 64GB", "hwcode": "0x766"}

    def read_partition(self, name, out_path, progress_cb):
        self.reads.append(name)
        Path(out_path).write_bytes(b"dump")
        progress_cb(name, 100)

    def write_partition(self, name, path, size, progress_cb):
        FakeBackend.writes.append((name, path, size))
        progress_cb(name, 100)


class FailingBackend(FakeBackend):
    """Writes the first partition, then drops the USB link."""

    def write_partition(self, name, path, size, progress_cb):
        if FakeBackend.writes:
            raise OSError("USB disconnected")
        super().write_partition(name, path, size, progress_cb)

    def read_partition(self, name, out_path, progress_cb):
        raise OSError("USB disconnected")


class RaisingBackend(FakeBackend):
    def write_partition(self, name, path, size, progress_cb):
        raise RuntimeError()

    def read_info(self):
        raise OSError("no device")


class FalseBackend(FakeBackend):
    """Reports failure by return value, as a careless adapter might."""

    def write_partition(self, name, path, size, progress_cb):
        return False

    def read_partition(self, name, out_path, progress_cb):
        Path(out_path).write_bytes(b"dump")
        return False


class SilentBackend(FakeBackend):
    def read_partition(self, name, out_path, progress_cb):
        pass  # returns normally without producing a dump


def part(name, index, is_download=True, file_name=""):
    if file_name == "":
        file_name = f"{name}.img" if is_download else None
    return Partition(name=name, start=index * 0x100000, size=0x100000, index=index,
                     region="EMMC_USER", is_download=is_download, file_name=file_name)


@pytest.fixture(autouse=True)
def reset_writes():
    FakeBackend.writes = []


@pytest.fixture
def mtk_parts():
    return [
        part("preloader", 0),
        part("nvram", 1, is_download=False),
        part("boot", 2),
        part("system", 3),
        part("metadata", 4, is_download=False),
    ]


@pytest.fixture
def firmware_dir(tmp_path):
    directory = tmp_path / "fw"
    directory.mkdir()
    for name in ("preloader", "boot", "system"):
        (directory / f"{name}.img").write_bytes(b"x")
    return str(directory)


def ignore(*args):
    pass


def test_plan_flash_drops_protected(mtk_parts):
    eng = MtkEngine(backend=FakeBackend())
    plan = eng.plan_flash(mtk_parts, selected_names=["preloader", "nvram", "boot", "system"])
    names = [p.name for p in plan]
    assert "boot" in names and "system" in names
    assert "preloader" not in names and "nvram" not in names


def test_flash_writes_plan_in_scatter_order(mtk_parts, firmware_dir):
    progress = []
    res = MtkEngine(FakeBackend()).flash(
        mtk_parts, ["system", "boot", "preloader", "nvram"], firmware_dir,
        progress_cb=lambda *a: progress.append(a))
    assert res.ok is True and res.error is None
    assert res.written == ["boot", "system"]
    assert FakeBackend.writes == [
        ("boot", str(Path(firmware_dir) / "boot.img"), 0x100000),
        ("system", str(Path(firmware_dir) / "system.img"), 0x100000),
    ]
    assert progress == [("boot", 100), ("system", 100)]


@pytest.mark.parametrize("name", [*sorted(PROTECTED_PARTITIONS), "nvram_a", "protect_f"])
def test_a_protected_partition_is_never_flashed(tmp_path, name):
    # Even if the firmware marks it as downloadable and ships an image for it.
    (tmp_path / f"{name}.img").write_bytes(b"x")
    res = MtkEngine(FakeBackend()).flash([part(name, 0)], [name], str(tmp_path), ignore)
    assert res.ok is False and res.skipped == [name]
    assert FakeBackend.writes == []


def test_flash_aborts_on_missing_image(mtk_parts, tmp_path):
    eng = MtkEngine(backend=FakeBackend())
    res = eng.flash(mtk_parts, ["boot"], str(tmp_path), progress_cb=lambda *a: None)
    assert res.ok is False and "boot.img" in res.error
    assert FakeBackend.writes == []


def test_flash_writes_nothing_if_a_later_image_is_missing(mtk_parts, firmware_dir):
    (Path(firmware_dir) / "system.img").unlink()
    res = MtkEngine(FakeBackend()).flash(mtk_parts, ["boot", "system"], firmware_dir, ignore)
    assert res.ok is False and "system.img" in res.error
    assert res.written == [] and FakeBackend.writes == []


def test_flash_ignores_images_of_unselected_partitions(mtk_parts, firmware_dir):
    (Path(firmware_dir) / "system.img").unlink()
    res = MtkEngine(FakeBackend()).flash(mtk_parts, ["boot"], firmware_dir, ignore)
    assert res.ok is True and res.written == ["boot"]


@pytest.mark.parametrize("selected, message", [
    (["boot", "metadata"], "metadata"),      # not a download partition
    (["boot", "vendor"], "vendor"),           # not in the scatter
    (["preloader", "nvram"], "nothing"),      # all guarded away
    ([], "nothing"),
])
def test_flash_refuses_before_writing(mtk_parts, firmware_dir, selected, message):
    res = MtkEngine(FakeBackend()).flash(
        mtk_parts, selected, firmware_dir, ignore)
    assert res.ok is False and message in res.error
    assert FakeBackend.writes == []


def test_flash_refuses_duplicate_partition_names(mtk_parts, firmware_dir):
    res = MtkEngine(FakeBackend()).flash(
        mtk_parts + [part("boot", 9)], ["boot"], firmware_dir, ignore)
    assert res.ok is False and "boot" in res.error
    assert FakeBackend.writes == []


def test_flash_reports_backend_failure(mtk_parts, firmware_dir):
    eng = MtkEngine(backend=FailingBackend())
    res = eng.flash(mtk_parts, ["boot", "system"], firmware_dir, progress_cb=lambda *a: None)
    assert res.ok is False and "USB disconnected" in res.error and "system" in res.error
    assert res.written == ["boot"]


@pytest.mark.parametrize("backend", [RaisingBackend, FalseBackend])
def test_flash_never_reports_success_on_failed_write(mtk_parts, firmware_dir, backend):
    res = MtkEngine(backend()).flash(mtk_parts, ["boot"], firmware_dir, ignore)
    assert res.ok is False and res.error and res.written == []


def test_backup_reads_selected_before_write(mtk_parts, tmp_path):
    eng = MtkEngine(backend=FakeBackend())
    res = eng.backup(mtk_parts, ["boot"], str(tmp_path), progress_cb=lambda *a: None)
    assert res.ok is True and any("boot" in s for s in res.saved)
    saved = Path(res.saved[0])
    assert saved.read_bytes() == b"dump"
    assert saved.parent.parent == tmp_path
    assert saved.parent.name.startswith("unknown_unknown_")
    assert FakeBackend.writes == []


def test_backup_includes_selected_protected_partitions(mtk_parts, tmp_path):
    # backup has no opt-in flag, so it must cover a later dead-boot flash.
    backend = FakeBackend()
    res = MtkEngine(backend).backup(mtk_parts, ["preloader", "boot"], str(tmp_path), ignore)
    assert res.ok is True and backend.reads == ["preloader", "boot"]


def test_backup_never_overwrites_an_earlier_one(mtk_parts, tmp_path):
    eng = MtkEngine(FakeBackend())
    first = eng.backup(mtk_parts, ["boot"], str(tmp_path), ignore)
    second = eng.backup(mtk_parts, ["boot"], str(tmp_path), ignore)
    assert first.ok and second.ok and first.saved != second.saved


@pytest.mark.parametrize("backend", [FailingBackend, FalseBackend, SilentBackend, RaisingBackend])
def test_backup_reports_failure(mtk_parts, tmp_path, backend):
    res = MtkEngine(backend()).backup(mtk_parts, ["boot"], str(tmp_path), ignore)
    assert res.ok is False and res.error and res.saved == []


@pytest.mark.parametrize("selected", [[], ["boot", "vendor"]])
def test_backup_refuses_bad_selection(mtk_parts, tmp_path, selected):
    res = MtkEngine(FakeBackend()).backup(mtk_parts, selected, str(tmp_path), ignore)
    assert res.ok is False and res.error and res.saved == []


def test_backup_refuses_partition_name_with_path(tmp_path):
    res = MtkEngine(FakeBackend()).backup(
        [part("../evil", 0)], ["../evil"], str(tmp_path / "out"), ignore)
    assert res.ok is False and "evil" in res.error
    assert list(tmp_path.rglob("*.bin")) == []


def test_read_info_is_flash_mode_only():
    info = MtkEngine(FakeBackend()).read_info()
    assert info.mode is DeviceMode.MTK_BROM
    assert info.chipset == "MT6765" and info.storage == "EMMC 64GB"
    assert info.extra == {"hwcode": "0x766"}
    assert info.imei is None and info.battery is None
    assert info.android_version is None and info.build is None


def test_read_info_reports_backend_error():
    info = MtkEngine(RaisingBackend()).read_info()
    assert info.mode is DeviceMode.MTK_BROM and info.chipset is None
    assert info.extra["status"] == "error" and "no device" in info.extra["error"]


class PartialReadBackend(FakeBackend):
    """Writes part of a dump, then drops the USB link."""

    def read_partition(self, name, out_path, progress_cb):
        Path(out_path).write_bytes(b"du")
        raise OSError("USB disconnected")


class EmptyDumpBackend(FakeBackend):
    def read_partition(self, name, out_path, progress_cb):
        Path(out_path).write_bytes(b"")


@pytest.mark.parametrize("backend", [PartialReadBackend, EmptyDumpBackend, FalseBackend])
def test_failed_backup_leaves_no_dump_behind(mtk_parts, tmp_path, backend):
    res = MtkEngine(backend()).backup(mtk_parts, ["boot"], str(tmp_path), ignore)
    assert res.ok is False and res.saved == []
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


def test_failed_backup_keeps_only_the_completed_dumps(mtk_parts, tmp_path):
    class SecondReadFails(FakeBackend):
        def read_partition(self, name, out_path, progress_cb):
            super().read_partition(name, out_path, progress_cb)
            if name == "system":
                raise OSError("USB disconnected")

    res = MtkEngine(SecondReadFails()).backup(
        mtk_parts, ["boot", "system"], str(tmp_path), ignore)
    assert res.ok is False and [Path(s).name for s in res.saved] == ["boot.bin"]
    assert [p.name for p in tmp_path.rglob("*") if p.is_file()] == ["boot.bin"]


def test_flash_reports_skipped_protected_partitions(mtk_parts, firmware_dir):
    res = MtkEngine(FakeBackend()).flash(
        mtk_parts, ["preloader", "boot"], firmware_dir, ignore)
    assert res.ok is True and res.written == ["boot"]
    assert res.skipped == ["preloader"]


def test_flash_refuses_oversized_image(mtk_parts, firmware_dir):
    (Path(firmware_dir) / "system.img").write_bytes(b"x" * (0x100000 + 1))
    res = MtkEngine(FakeBackend()).flash(
        mtk_parts, ["boot", "system"], firmware_dir, ignore)
    assert res.ok is False and "larger" in res.error
    assert res.written == [] and FakeBackend.writes == []


class ListingBackend(FakeBackend):
    def list_partitions(self):
        return {"nvram": (0x8000, 0x500000), "boot": (0x508000, 0x2000000)}


def test_listed_partitions_can_be_backed_up_but_never_flashed(tmp_path):
    engine = MtkEngine(ListingBackend())
    parts = engine.list_partitions()
    assert [(p.name, p.start, p.size) for p in parts] == [
        ("nvram", 0x8000, 0x500000), ("boot", 0x508000, 0x2000000)]
    assert engine.backup(parts, ["nvram", "boot"], str(tmp_path), lambda *a: None).ok
    res = engine.flash(parts, ["nvram", "boot"], str(tmp_path), lambda *a: None)
    assert not res.ok and FakeBackend.writes == []


class ErasingBackend(FakeBackend):
    """A careless one: it would erase whatever it is told to."""

    def __init__(self, present=("cache", "userdata", "metadata"), fail_at=None):
        super().__init__()
        self.present, self.fail_at, self.erased = present, fail_at, []

    def erasable(self, names):
        return [n for n in names if n in self.present]

    def erase_partition(self, name, progress_cb):
        if name == self.fail_at:
            raise OSError("USB disconnected")
        self.erased.append(name)
        progress_cb(name, 100)


def test_the_safe_list_is_exactly_the_data_and_frp_partitions():
    assert SAFE_WIPE_PARTITIONS == ("cache", "userdata", "metadata", "frp", "persistent")
    assert not any(is_protected(name) for name in SAFE_WIPE_PARTITIONS)
    assert not PROTECTED_PARTITIONS & set(SAFE_WIPE_PARTITIONS)


def test_wipe_erases_frp_or_persistent_and_skips_missing():
    backend = ErasingBackend(present=("frp", "cache"))
    result = MtkEngine(backend).wipe(["frp", "persistent"], ignore)
    assert result.ok and result.erased == ["frp"] and result.skipped == ["persistent"]


def test_wipe_erases_only_what_was_asked_for():
    backend = ErasingBackend()
    result = MtkEngine(backend).wipe(["cache"], ignore)
    assert result.ok and result.erased == ["cache"] == backend.erased


@pytest.mark.parametrize("name", [*sorted(PROTECTED_PARTITIONS), "nvram_a",
                                  "persist", "boot", "CACHE", "cache,nvram"])
def test_wipe_refuses_the_whole_request_if_one_name_is_not_safe(name):
    backend = ErasingBackend(present=("cache", name))
    result = MtkEngine(backend).wipe(["cache", name], ignore)
    assert not result.ok and name in result.error
    assert backend.erased == [] and result.erased == []


def test_wipe_still_obeys_is_protected_if_the_safe_list_is_ever_wrong(monkeypatch):
    monkeypatch.setattr("sryatool.engines.mtk_engine.SAFE_WIPE_PARTITIONS",
                        ("cache", "nvram"))
    backend = ErasingBackend(present=("cache", "nvram"))
    assert not MtkEngine(backend).wipe(["cache", "nvram"], ignore).ok
    assert backend.erased == []


@pytest.mark.parametrize("names", [["userdata"], ["metadata"], ["cache", "metadata"]])
def test_userdata_and_metadata_go_together(names):
    # metadata holds the keys of userdata: one without the other is unusable.
    backend = ErasingBackend()
    result = MtkEngine(backend).wipe(names, ignore)
    assert not result.ok and "together" in result.error and backend.erased == []


def test_wipe_skips_and_names_what_the_phone_does_not_have():
    backend = ErasingBackend(present=("userdata",))
    result = MtkEngine(backend).wipe(["cache", "userdata", "metadata"], ignore)
    assert result.ok and result.erased == ["userdata"]
    assert result.skipped == ["cache", "metadata"]


@pytest.mark.parametrize("names, present", [([], ("cache",)), (["cache"], ())])
def test_wiping_nothing_is_not_a_success(names, present):
    assert not MtkEngine(ErasingBackend(present=present)).wipe(names, ignore).ok


def test_wipe_failure_says_what_was_erased_before_it():
    result = MtkEngine(ErasingBackend(fail_at="userdata")).wipe(
        ["cache", "userdata", "metadata"], ignore)
    assert not result.ok and result.erased == ["cache"]
    assert "userdata" in result.error and "USB disconnected" in result.error


def test_a_false_return_from_an_erase_is_a_failure():
    backend = ErasingBackend()
    backend.erase_partition = lambda name, cb: False
    assert not MtkEngine(backend).wipe(["cache"], ignore).ok


@pytest.mark.parametrize("platform, hwcode", [
    ("MT6765", "0x766"), ("mt6765", "0x766"), ("MT6768", "0x707"), ("MT6769", "0x707")])
def test_firmware_for_the_phones_chip_is_flashed(mtk_parts, firmware_dir, platform, hwcode):
    backend = FakeBackend()
    backend.read_info = lambda: {"hwcode": hwcode}
    res = MtkEngine(backend).flash(mtk_parts, ["boot"], firmware_dir, ignore, platform=platform)
    assert res.ok, res.error


@pytest.mark.parametrize("platform, info", [
    ("MT6768", {"hwcode": "0x766", "chipset": "MT6765"}),   # another chip
    ("MT6765", {"hwcode": "0x707", "chipset": "MT6768"}),
    (None, {"hwcode": "0x766"}),                            # the scatter does not say
    ("MT6765", {"hwcode": "0xffff"}),                       # unknown chip
    ("MT6765", {"chipset": "MT6765"}),                      # no hw code was read
])
def test_firmware_that_is_not_proven_to_fit_the_chip_is_refused(
        mtk_parts, firmware_dir, platform, info):
    backend = FakeBackend()
    backend.read_info = lambda: info
    res = MtkEngine(backend).flash(mtk_parts, ["boot"], firmware_dir, ignore, platform=platform)
    assert res.ok is False and res.written == [] and FakeBackend.writes == []


def test_a_mismatch_names_both_chips(mtk_parts, firmware_dir):
    res = MtkEngine(FakeBackend()).flash(
        mtk_parts, ["boot"], firmware_dir, ignore, platform="MT6768")
    assert "MT6768" in res.error and "MT6765" in res.error and "0x766" in res.error


def test_waiting_for_the_phone_before_a_flash_can_be_cancelled(mtk_parts, firmware_dir):
    class Cancelled(FakeBackend):
        def read_info(self):
            raise ReadCancelled("cancelled")

    res = MtkEngine(Cancelled()).flash(mtk_parts, ["boot"], firmware_dir, ignore)
    assert res.ok is False and tr("status_cancelled") in res.error


def test_missing_loader_files_stop_a_flash_at_once(mtk_parts, firmware_dir):
    class NoFiles(FakeBackend):
        def read_info(self):
            return {"hwcode": "0x766", "loader_error": "no DA for MT6765"}

        def check_writes(self, items):
            raise AssertionError("would wait for a phone that must be reconnected")

    res = MtkEngine(NoFiles()).flash(mtk_parts, ["boot"], firmware_dir, ignore)
    assert res.ok is False and "no DA for MT6765" in res.error
