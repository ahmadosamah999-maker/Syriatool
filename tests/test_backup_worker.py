"""run_list and run_backup: the Qt-free core of the backup page."""

from pathlib import Path

from sryatool.core.backup_worker import run_backup, run_list
from sryatool.engines.mtk_engine import MtkEngine, ReadCancelled
from sryatool.ui.strings import tr


class FakeBackend:
    def __init__(self, fail=None):
        self.fail = fail  # an exception to raise, when reading "system" or listing
        self.reads = []

    def read_info(self):
        return {"chipset": "MT6765", "storage": "EMMC 64GB"}

    def list_partitions(self):
        if self.fail:
            raise self.fail
        return {"nvram": (0, 1000), "boot": (1000, 2000), "system": (3000, 7000)}

    def read_partition(self, name, out_path, progress_cb):
        progress_cb(name, 0)
        self.reads.append(name)
        if name == "system" and self.fail:
            raise self.fail
        Path(out_path).write_bytes(b"dump")
        progress_cb(name, 100)


NAMES = ["nvram", "boot", "system"]
PARTS = MtkEngine(FakeBackend()).list_partitions()


def backup(backend, out_dir, names=NAMES, free=10**9):
    progress, lines = [], []
    result = run_backup(MtkEngine(backend), PARTS, names, str(out_dir),
                        lambda name, pct: progress.append((name, pct)), lines.append,
                        free_space=lambda _path: free)
    return result, progress, "\n".join(lines)


def test_list_result():
    result = run_list(MtkEngine(FakeBackend()))
    assert [p.name for p in result.partitions] == NAMES and result.error is None


def test_list_failure_and_cancel_are_told_apart():
    failed = run_list(MtkEngine(FakeBackend(OSError("USB disconnected"))))
    assert failed.partitions == [] and "E411" in failed.error and "USB disconnected" not in failed.error
    assert tr("status_cancelled") not in failed.error
    cancelled = run_list(MtkEngine(FakeBackend(ReadCancelled())))
    assert cancelled.partitions == [] and cancelled.error == tr("status_cancelled")


def test_backup_saves_the_selection_and_reports_overall_progress(tmp_path):
    result, progress, lines = backup(FakeBackend(), tmp_path)
    assert result.ok and [Path(p).name for p in result.saved] == [
        "nvram.bin", "boot.bin", "system.bin"]
    # Weighted by size over the whole backup, not 0-100 for each partition.
    assert progress == [("nvram", 0), ("nvram", 10), ("boot", 10), ("boot", 30),
                        ("system", 30), ("system", 100)]
    assert all(path in lines for path in result.saved) and tr("backup_ok") in lines


def test_backup_failure_names_what_was_saved_before_it(tmp_path):
    result, _progress, lines = backup(FakeBackend(OSError("USB disconnected")), tmp_path)
    assert not result.ok and "E411" in lines
    assert [Path(p).name for p in result.saved] == ["nvram.bin", "boot.bin"]
    assert result.saved[1] in lines and tr("backup_ok") not in lines


def test_backup_that_does_not_fit_never_starts(tmp_path):
    backend = FakeBackend()
    result, _progress, _lines = backup(backend, tmp_path, free=9999)
    assert not result.ok and tr("disk_full") in result.error
    assert backend.reads == []


def test_only_the_selection_must_fit(tmp_path):
    assert backup(FakeBackend(), tmp_path, names=["nvram"], free=1000)[0].ok


def test_backup_reports_an_unusable_folder(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    result, _progress, lines = backup(FakeBackend(), blocker / "backups")
    assert not result.ok and tr("backup_error") in lines


def test_real_free_space_check_accepts_a_folder_that_does_not_exist_yet(tmp_path):
    result = run_backup(MtkEngine(FakeBackend()), PARTS, ["nvram"],
                        str(tmp_path / "new" / "backups"), lambda *a: None, lambda _t: None)
    assert result.ok
