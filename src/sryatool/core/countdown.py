"""Elapsed-time progress toward a deadline, for the waiting bar.

A long operation (a WhatsApp backup, an install, a maintenance task) blocks on
the phone or on its owner tapping the screen, so the step count alone leaves the
bar still. This fills it smoothly from the time that has passed, up to a deadline
the technician can see, while the engine's own timeout stays the real limit.
"""

# The visible deadline the bar fills toward; the technician's reference while
# waiting. The engine timeout of each operation is what actually ends it.
DEADLINE_SECONDS = 120


def elapsed_percent(elapsed_seconds: float, total_seconds: float) -> int:
    """How far ``elapsed`` is toward ``total``, as 0..100; clamped, never past 100."""
    if total_seconds <= 0:
        return 100
    percent = int(100 * elapsed_seconds / total_seconds)
    return max(0, min(100, percent))


def remaining_seconds(elapsed_seconds: float, total_seconds: float) -> int:
    """Whole seconds left before the deadline, never below zero."""
    return max(0, int(round(total_seconds - elapsed_seconds)))
