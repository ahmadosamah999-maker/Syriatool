"""The elapsed-time maths behind the waiting bar."""

import pytest

from sryatool.core.countdown import (
    DEADLINE_SECONDS,
    elapsed_percent,
    remaining_seconds,
)


def test_the_visible_deadline_is_two_minutes():
    assert DEADLINE_SECONDS == 120


@pytest.mark.parametrize("elapsed, total, expected", [
    (0, 120, 0),
    (60, 120, 50),
    (120, 120, 100),
    (90, 120, 75),
    (200, 120, 100),   # never past full, even well over the deadline
    (-5, 120, 0),      # never below zero
])
def test_elapsed_percent(elapsed, total, expected):
    assert elapsed_percent(elapsed, total) == expected


def test_a_zero_or_negative_deadline_is_already_full():
    assert elapsed_percent(0, 0) == 100
    assert elapsed_percent(5, -1) == 100


def test_percent_rises_monotonically_with_time():
    values = [elapsed_percent(t, DEADLINE_SECONDS) for t in range(0, 130, 10)]
    assert values == sorted(values)
    assert values[0] == 0 and values[-1] == 100


@pytest.mark.parametrize("elapsed, total, expected", [
    (0, 120, 120),
    (30, 120, 90),
    (119.4, 120, 1),
    (120, 120, 0),
    (200, 120, 0),     # never negative
])
def test_remaining_seconds(elapsed, total, expected):
    assert remaining_seconds(elapsed, total) == expected
