"""run_wipe: the Qt-free core of the maintenance page."""

from sryatool.core.wipe_worker import run_wipe
from sryatool.engines.mtk_engine import MtkEngine
from sryatool.ui.strings import tr


class Backend:
    def __init__(self, fail_at=None):
        self.fail_at = fail_at

    def erasable(self, names):
        return [n for n in names if n != "metadata"]

    def erase_partition(self, name, progress_cb):
        progress_cb(name, 0)
        if name == self.fail_at:
            raise OSError("USB disconnected")
        progress_cb(name, 100)


def wipe(engine, names=("cache", "userdata", "metadata")):
    progress, lines = [], []
    result = run_wipe(engine, list(names), lambda *a: progress.append(a), lines.append)
    return result, progress, "\n".join(lines)


def test_progress_covers_the_whole_wipe_and_the_log_tells_the_outcome():
    result, progress, log = wipe(MtkEngine(Backend()), ["cache", "userdata", "metadata"])
    assert result.ok
    pcts = [pct for _name, pct in progress]
    assert pcts == sorted(pcts) and pcts[0] == 0 and pcts[-1] == 100
    assert tr("wipe_started") in log and tr("wipe_ok") in log
    assert f"{tr('wipe_erased')}: cache, userdata" in log
    assert f"{tr('wipe_skipped')}: metadata" in log


def test_failure_reaches_the_log_with_what_was_already_erased():
    result, progress, log = wipe(MtkEngine(Backend(fail_at="userdata")))
    assert not result.ok and "E411" in log and tr("wipe_ok") not in log
    assert f"{tr('wipe_erased')}: cache" in log
    assert progress[-1][1] < 100


def test_an_engine_that_raises_is_a_failure_not_a_crash():
    class Broken:
        def wipe(self, names, progress_cb):
            raise RuntimeError("boom")

    result, _progress, log = wipe(Broken())
    assert not result.ok and "E999" in log and "boom" not in log
