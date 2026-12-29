"""run_flash: the Qt-free core that FlashWorker wraps."""

from pathlib import Path

import pytest

from sryatool.core.flash_worker import run_flash
from sryatool.core.maintenance_service import CancelToken
from sryatool.core.types import Partition
from sryatool.engines.mtk_engine import MtkEngine
from sryatool.ui.strings import tr


class FakeBackend:
    """Records device calls in order; ``fail`` is (operation, partition)."""

    def __init__(self, fail=None):
        self.fail = fail
        self.calls = []

    def read_info(self):
        return {"chipset": "MT6765", "hwcode": "0x766", "storage": "EMMC 64GB"}

    def read_partition(self, name, out_path, progress_cb):
        self._call("read", name)
        Path(out_path).write_bytes(b"dump")
        progress_cb(name, 100)

    def write_partition(self, name, path, size, progress_cb):
        self._call("write", name)
        progress_cb(name, 100)

    def _call(self, operation, name):
        if self.fail == (operation, name):
            raise OSError("USB disconnected")
        self.calls.append((operation, name))


def part(name, index, is_download=True):
    return Partition(name=name, start=index * 0x100000, size=0x100000, index=index,
                     region="EMMC_USER", is_download=is_download,
                     file_name=f"{name}.img" if is_download else None)


@pytest.fixture
def mtk_parts():
    return [part("preloader", 0), part("boot", 1), part("system", 2)]


@pytest.fixture
def firmware_dir(tmp_path):
    directory = tmp_path / "fw"
    directory.mkdir()
    for name in ("preloader", "boot", "system"):
        (directory / f"{name}.img").write_bytes(b"x")
    return str(directory)


def run(backend, parts, names, firmware_dir, platform="MT6765", **kwargs):
    events = []
    res = run_flash(MtkEngine(backend), parts, names, firmware_dir,
                    on_progress=lambda n, p: events.append((n, p)),
                    on_line=events.append, platform=platform, **kwargs)
    return res, events


def lines(events):
    return [e for e in events if isinstance(e, str)]


def test_run_flash_streams_progress_and_result(firmware_dir, mtk_parts):
    res, events = run(FakeBackend(), mtk_parts, ["boot"], firmware_dir)
    assert res.ok is True and res.written == ["boot"]
    assert ("boot", 100) in events  # progress reached 100
    assert lines(events)


def test_no_backup_dir_means_no_reads(firmware_dir, mtk_parts):
    backend = FakeBackend()
    run(backend, mtk_parts, ["boot"], firmware_dir)
    assert backend.calls == [("write", "boot")]


def test_backup_of_the_planned_names_runs_before_writing(
        firmware_dir, mtk_parts, tmp_path):
    backend = FakeBackend()
    res, _ = run(backend, mtk_parts, ["system", "preloader", "boot"], firmware_dir,
                 backup_dir=str(tmp_path / "backups"))
    assert res.ok is True and res.skipped == ["preloader"]
    assert backend.calls == [("read", "boot"), ("read", "system"),
                             ("write", "boot"), ("write", "system")]


def test_what_the_phone_would_refuse_is_found_before_the_long_backup(
        firmware_dir, mtk_parts, tmp_path):
    class Locked(FakeBackend):
        def check_writes(self, items):
            raise OSError("writing is disabled")

    backend = Locked()
    res, events = run(backend, mtk_parts, ["boot"], firmware_dir,
                      backup_dir=str(tmp_path / "backups"))
    assert res.ok is False and "writing is disabled" in res.error
    assert backend.calls == [] and not (tmp_path / "backups").exists()
    assert any("writing is disabled" in line for line in lines(events))


def test_a_backup_that_does_not_fit_stops_the_flash_before_it_starts(
        firmware_dir, mtk_parts, tmp_path, monkeypatch):
    monkeypatch.setattr("sryatool.core.flash_worker.free_bytes", lambda _path: 0x100000 - 1)
    backend = FakeBackend()
    res, _events = run(backend, mtk_parts, ["boot"], firmware_dir, backup_dir=str(tmp_path))
    assert res.ok is False and tr("disk_full") in res.error and backend.calls == []


def test_failed_backup_aborts_the_flash(firmware_dir, mtk_parts, tmp_path):
    backend = FakeBackend(fail=("read", "system"))
    res, events = run(backend, mtk_parts, ["preloader", "boot", "system"],
                      firmware_dir, backup_dir=str(tmp_path / "backups"))
    assert res.ok is False and res.written == []
    assert "USB disconnected" in res.error and res.skipped == ["preloader"]
    assert all(operation == "read" for operation, _ in backend.calls)
    assert any("USB disconnected" in line for line in lines(events))


def test_mid_flash_failure_is_reported_in_result_and_log(firmware_dir, mtk_parts):
    res, events = run(FakeBackend(fail=("write", "system")), mtk_parts,
                      ["boot", "system"], firmware_dir)
    assert res.ok is False and res.written == ["boot"]
    assert any("USB disconnected" in line for line in lines(events))


@pytest.mark.parametrize("backup", [False, True])
def test_unexpected_exception_becomes_a_failed_result(
        firmware_dir, mtk_parts, tmp_path, backup):
    class BrokenEngine(MtkEngine):
        def backup(self, *args, **kwargs):
            raise RuntimeError("boom")

        def flash(self, *args, **kwargs):
            raise RuntimeError("boom")

    events = []
    res = run_flash(BrokenEngine(FakeBackend()), mtk_parts, ["boot"], firmware_dir,
                    platform="MT6765", on_progress=lambda *a: None, on_line=events.append,
                    backup_dir=str(tmp_path) if backup else None)
    assert res.ok is False and "boom" in res.error
    assert any("boom" in line for line in events)


def test_missing_engine_becomes_a_failed_result(firmware_dir, mtk_parts):
    res = run_flash(None, mtk_parts, ["boot"], firmware_dir,
                    platform="MT6765", on_progress=lambda *a: None, on_line=lambda m: None)
    assert res.ok is False and res.error and res.written == []


@pytest.mark.parametrize("damage", [
    lambda image: image.unlink(),
    lambda image: image.write_bytes(b"x" * (0x100000 + 1)),
])
def test_bad_image_fails_before_anything_is_dumped(
        firmware_dir, mtk_parts, tmp_path, damage):
    damage(Path(firmware_dir) / "system.img")
    backend = FakeBackend()
    res, events = run(backend, mtk_parts, ["boot", "system"], firmware_dir,
                      backup_dir=str(tmp_path / "backups"))
    assert res.ok is False and "system.img" in res.error and res.written == []
    assert backend.calls == []
    assert not (tmp_path / "backups").exists()
    assert any("system.img" in line for line in lines(events))


def test_firmware_for_another_chip_fails_before_the_backup(firmware_dir, mtk_parts, tmp_path):
    backend = FakeBackend()
    res, events = run(backend, mtk_parts, ["boot"], firmware_dir, platform="MT6768",
                      backup_dir=str(tmp_path / "backups"))
    assert res.ok is False and "MT6768" in res.error and backend.calls == []
    assert any("MT6768" in line for line in lines(events))


@pytest.mark.parametrize("with_backup", [False, True])
def test_a_cancel_during_the_checks_writes_nothing(
        firmware_dir, mtk_parts, tmp_path, with_backup):
    """The checks ask the phone more than once, and a cancel can fall between."""
    token = CancelToken()

    class Checking(FakeBackend):
        def check_writes(self, items):
            token.cancel()

    backend = Checking()
    res, events = run(backend, mtk_parts, ["boot"], firmware_dir, may_start=token.commit,
                      backup_dir=str(tmp_path / "b") if with_backup else None)
    assert res.ok is False and backend.calls == []
    assert tr("status_cancelled") in res.error


def test_a_flash_that_has_started_can_not_be_cancelled(firmware_dir, mtk_parts):
    token = CancelToken()
    res, _events = run(FakeBackend(), mtk_parts, ["boot"], firmware_dir, may_start=token.commit)
    assert res.ok and token.cancel() is False
