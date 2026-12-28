from pathlib import Path

import pytest

from sryatool.core.types import DeviceMode, Partition
from sryatool.engines.mtk_engine import MtkEngine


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


def test_plan_flash_allows_protected_when_optin(mtk_parts):
    eng = MtkEngine(backend=FakeBackend())
    plan = eng.plan_flash(mtk_parts, ["preloader"], allow_protected=True)
    assert [p.name for p in plan] == ["preloader"]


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


def test_flash_writes_protected_only_with_optin(mtk_parts, firmware_dir):
    res = MtkEngine(FakeBackend()).flash(
        mtk_parts, ["preloader"], firmware_dir, ignore, allow_protected=True)
    assert res.ok is True and res.written == ["preloader"]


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


@pytest.mark.parametrize("selected, allow, message", [
    (["boot", "metadata"], False, "metadata"),      # not a download partition
    (["nvram"], True, "nvram"),                      # protected, no image
    (["boot", "vendor"], False, "vendor"),           # not in the scatter
    (["preloader", "nvram"], False, "nothing"),      # all guarded away
    ([], False, "nothing"),
])
def test_flash_refuses_before_writing(mtk_parts, firmware_dir, selected, allow, message):
    res = MtkEngine(FakeBackend()).flash(
        mtk_parts, selected, firmware_dir, ignore, allow_protected=allow)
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


def test_flash_skips_nothing_with_optin(mtk_parts, firmware_dir):
    res = MtkEngine(FakeBackend()).flash(
        mtk_parts, ["preloader"], firmware_dir, ignore, allow_protected=True)
    assert res.ok is True and res.skipped == []


def test_flash_refuses_oversized_image(mtk_parts, firmware_dir):
    (Path(firmware_dir) / "system.img").write_bytes(b"x" * (0x100000 + 1))
    res = MtkEngine(FakeBackend()).flash(
        mtk_parts, ["boot", "system"], firmware_dir, ignore)
    assert res.ok is False and "larger" in res.error
    assert res.written == [] and FakeBackend.writes == []


class ListingBackend(FakeBackend):
    def list_partitions(self):
        return {"nvram": 0x500000, "boot": 0x2000000}


def test_listed_partitions_can_be_backed_up_but_never_flashed(tmp_path):
    engine = MtkEngine(ListingBackend())
    parts = engine.list_partitions()
    assert [(p.name, p.size) for p in parts] == [("nvram", 0x500000), ("boot", 0x2000000)]
    assert engine.backup(parts, ["nvram", "boot"], str(tmp_path), lambda *a: None).ok
    res = engine.flash(parts, ["nvram", "boot"], str(tmp_path), lambda *a: None,
                       allow_protected=True)
    assert not res.ok and FakeBackend.writes == []
