"""The guard of SpdEngine; no real SPD backend exists yet."""

import pytest

from sryatool.engines.mtk_engine import unsafe_to_wipe
from sryatool.engines.spd_engine import SpdEngine

TABLE = {"cache": (0, 8), "userdata": (8, 64), "metadata": (72, 8), "misc": (80, 1),
         "uboot": (81, 1), "l_fixnv1": (82, 1), "persist": (83, 1)}


class SpdBackend:
    writing_enabled = True

    def __init__(self, table=TABLE):
        self.table = table
        self.erased = []

    def list_partitions(self):
        return self.table

    def erasable(self, names):
        return [n for n in names if n in self.table]

    def erase_partition(self, name, progress_cb):
        progress_cb(name, 100)
        self.erased.append(name)


def test_spd_erases_persist_or_frp():
    backend = SpdBackend()
    result = SpdEngine(backend).wipe(["persist", "frp"], lambda *a: None)
    assert result.ok and backend.erased == ["persist"] and result.skipped == ["frp"]


@pytest.mark.parametrize("name", [
    "splloader", "uboot", "fixnv1", "fixnv2", "runtimenv1", "runtimenv2", "prodnv",
    "l_fixnv1", "miscdata", "MISC", ""])
def test_one_forbidden_name_refuses_the_whole_request(name):
    backend = SpdBackend()
    result = SpdEngine(backend).wipe(["cache", name], lambda *a: None)
    assert not result.ok and backend.erased == []


def test_data_partitions_are_erased_and_missing_ones_skipped():
    backend = SpdBackend({k: v for k, v in TABLE.items() if k != "metadata"})
    result = SpdEngine(backend).wipe(["userdata", "metadata", "misc"], lambda *a: None)
    assert result.ok and backend.erased == ["userdata", "misc"]
    assert result.skipped == ["metadata"]


def test_misc_is_allowed_on_spd_only():
    assert unsafe_to_wipe(["misc"], "spd") == []
    assert unsafe_to_wipe(["misc"]) == ["misc"]


def test_writing_is_locked_unless_the_backend_says_otherwise():
    assert SpdEngine(object()).writing_enabled is False
    assert SpdEngine(SpdBackend()).writing_enabled is True


def test_partitions_are_listed_by_name():
    assert [p.name for p in SpdEngine(SpdBackend()).list_partitions()] == list(TABLE)
