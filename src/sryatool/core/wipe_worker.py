"""Data wipe for a phone stuck at its logo. No Qt here."""

from collections.abc import Callable

from sryatool.engines.mtk_engine import ProgressCallback, WipeResult
from sryatool.ui.present import wipe_result_lines
from sryatool.ui.strings import tr


def run_wipe(engine, names: list[str], on_progress: ProgressCallback,
             on_line: Callable[[str], None]) -> WipeResult:
    """Erase ``names`` and log the outcome; never raises.

    ``on_progress`` gets the partition being erased and the overall percentage.
    """
    unique_names = list(dict.fromkeys(names))
    total = max(1, len(unique_names))
    seen_order: list[str] = []

    def overall(name: str, pct: int) -> None:
        if name not in seen_order:
            seen_order.append(name)
        idx = seen_order.index(name)
        clamped = max(0, min(100, pct))
        on_progress(name, min(100, (100 * idx + clamped) // total))

    on_line(f"{tr('wipe_started')}: {', '.join(names)}")
    try:
        result = engine.wipe(names, overall)
    except Exception as exc:
        result = WipeResult(False, [], str(exc) or type(exc).__name__)
    if result.ok and result.erased:
        on_progress(result.erased[-1], 100)  # skipped ones never report
    for text in wipe_result_lines(result):
        on_line(text)
    return result
