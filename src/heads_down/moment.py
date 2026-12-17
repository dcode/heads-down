"""Format a date with Moment.js tokens, the way Obsidian names daily notes.

Obsidian's Daily notes and the Periodic Notes plugin take a Moment.js format such as
`YYYY/MMM/YYYY-MM-DD`. This covers Moment's date tokens in its default English locale (weeks
from Sunday, week 1 holding January 1) and `[literal]` text. Any other character is copied as it
is, so time tokens (`HH`, `mm`, ...) are not supported: a daily note's name has no time of day.
"""

import re
from datetime import date, timedelta

_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
_WEEKDAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
_TOKEN = re.compile(
    r"\[[^\]]*\]|YYYY|YY|Q|MMMM|MMM|MM|M|DDDD|DDD|Do|DD|D|dddd|ddd|dd|d|E|e|WW|W|ww|w|GGGG|gggg"
)
_SATURDAY = 5  # date.weekday()


def _ordinal(number: int) -> str:
    if 11 <= number % 100 <= 13:  # noqa: PLR2004 - the English teens all take "th"
        return f"{number}th"
    suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def _locale_week(day: date) -> tuple[int, int]:
    """Return Moment's English week number and week year: Sunday to Saturday, week 1 holds Jan 1."""
    saturday = day + timedelta(days=(_SATURDAY - day.weekday()) % 7)
    january_first = date(saturday.year, 1, 1)
    first_saturday = january_first + timedelta(days=(_SATURDAY - january_first.weekday()) % 7)
    return (saturday - first_saturday).days // 7 + 1, saturday.year


def _field(day: date, token: str) -> str:
    if token.startswith("["):
        return token[1:-1]
    sunday_based = (day.weekday() + 1) % 7
    iso_year, iso_week, iso_weekday = day.isocalendar()
    week, week_year = _locale_week(day)
    fields = {
        "YYYY": f"{day.year:04d}",
        "YY": f"{day.year % 100:02d}",
        "Q": str((day.month - 1) // 3 + 1),
        "MMMM": _MONTHS[day.month - 1],
        "MMM": _MONTHS[day.month - 1][:3],
        "MM": f"{day.month:02d}",
        "M": str(day.month),
        "DDDD": f"{day.timetuple().tm_yday:03d}",
        "DDD": str(day.timetuple().tm_yday),
        "Do": _ordinal(day.day),
        "DD": f"{day.day:02d}",
        "D": str(day.day),
        "dddd": _WEEKDAYS[sunday_based],
        "ddd": _WEEKDAYS[sunday_based][:3],
        "dd": _WEEKDAYS[sunday_based][:2],
        "d": str(sunday_based),
        "e": str(sunday_based),
        "E": str(iso_weekday),
        "WW": f"{iso_week:02d}",
        "W": str(iso_week),
        "GGGG": f"{iso_year:04d}",
        "ww": f"{week:02d}",
        "w": str(week),
        "gggg": f"{week_year:04d}",
    }
    return fields[token]


def format_moment(day: date, pattern: str) -> str:
    """Format `day` with a Moment.js format string.

    Args:
        day: The date to format.
        pattern: A Moment.js format, such as `YYYY/MMM/YYYY-MM-DD`.

    Returns:
        The formatted text, such as `2026/Dec/2026-12-17`.
    """
    return _TOKEN.sub(lambda match: _field(day, match.group()), pattern)
