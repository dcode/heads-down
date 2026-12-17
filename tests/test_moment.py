"""Moment.js date formatting, as Obsidian names daily notes."""

from datetime import date

import pytest

from heads_down.moment import format_moment

THURSDAY = date(2026, 12, 17)


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        ("YYYY-MM-DD", "2026-12-17"),
        ("YYYY/MMM/YYYY-MM-DD", "2026/Dec/2026-12-17"),
        ("YY M D", "26 12 17"),
        ("MMMM Do, dddd", "December 17th, Thursday"),
        ("ddd dd d E e", "Thu Th 4 4 4"),
        ("Q DDD DDDD", "4 351 351"),
        ("[Week] ww gggg", "Week 51 2026"),
        ("[W]W GGGG WW", "W51 2026 51"),
        ("[Daily] YYYY [notes]", "Daily 2026 notes"),
        ("YYYY_MM-DD", "2026_12-17"),
    ],
)
def test_formats_moment_tokens(pattern: str, expected: str) -> None:
    assert format_moment(THURSDAY, pattern) == expected


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (1, "1st"),
        (2, "2nd"),
        (3, "3rd"),
        (4, "4th"),
        (11, "11th"),
        (12, "12th"),
        (13, "13th"),
        (21, "21st"),
        (22, "22nd"),
        (23, "23rd"),
        (31, "31st"),
    ],
)
def test_ordinal_days(day: int, expected: str) -> None:
    assert format_moment(date(2026, 1, day), "Do") == expected


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        # US locale weeks run Sunday to Saturday, and week 1 holds January 1.
        (date(2026, 12, 31), "01 2027"),
        (date(2026, 1, 3), "01 2026"),
        (date(2026, 1, 4), "02 2026"),
        (date(2027, 1, 1), "01 2027"),
        (date(2022, 1, 1), "01 2022"),
        (date(2021, 12, 26), "01 2022"),
        (date(2021, 12, 25), "52 2021"),
    ],
)
def test_locale_weeks_follow_moments_english_rules(day: date, expected: str) -> None:
    assert format_moment(day, "ww gggg") == expected


def test_iso_weeks_can_belong_to_the_neighboring_year() -> None:
    assert format_moment(date(2027, 1, 1), "GGGG-[W]WW-E") == "2026-W53-5"
    assert format_moment(date(2027, 1, 3), "dd d") == "Su 0"
