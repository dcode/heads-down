"""How TaskNotes' Pomodoro status is read."""

from typing import Any

import pytest

from heads_down.pomodoro import BreakStatus, PomodoroStatus, parse_break, parse_status


def status(**session: Any) -> dict[str, Any]:
    base = {"taskPath": "Tasks/A.md", "plannedDuration": 25, "type": "work"}
    return {"isRunning": True, "timeRemaining": 600, "currentSession": base | session}


def test_a_running_work_pomodoro_is_read() -> None:
    assert parse_status(status()) == PomodoroStatus("Tasks/A.md", 1500, False, 600)  # noqa: FBT003


def test_a_paused_pomodoro_has_remaining_time_capped_at_its_length() -> None:
    data = status() | {"isRunning": False, "timeRemaining": 99999}
    assert parse_status(data) == PomodoroStatus("Tasks/A.md", 1500, True, 1500)  # noqa: FBT003


@pytest.mark.parametrize(
    "data",
    [
        None,
        {"currentSession": None},
        status(type="short-break"),
        status(taskPath=""),
        status(taskPath=None),
        status(plannedDuration="25"),
        status(completed=True),
        status(interrupted=True),
        status() | {"timeRemaining": None},
    ],
)
def test_anything_that_is_not_a_work_pomodoro_in_progress_is_none(data: object) -> None:
    assert parse_status(data) is None


def rest(**session: Any) -> dict[str, Any]:
    base = {"plannedDuration": 5, "type": "short-break"}
    return {"isRunning": True, "timeRemaining": 240, "currentSession": base | session}


@pytest.mark.parametrize("kind", ["short-break", "long-break"])
def test_a_break_session_is_read(kind: str) -> None:
    assert parse_break(rest(type=kind)) == BreakStatus(300, 240)


def test_break_remaining_time_is_capped_at_its_length() -> None:
    assert parse_break(rest() | {"timeRemaining": 99999}) == BreakStatus(300, 300)


@pytest.mark.parametrize(
    "data",
    [
        None,
        {"currentSession": None},
        status(),
        rest(type="rest"),
        rest(plannedDuration="5"),
        rest(completed=True),
        rest(interrupted=True),
        rest() | {"timeRemaining": None},
    ],
)
def test_anything_that_is_not_a_break_in_progress_is_none(data: object) -> None:
    assert parse_break(data) is None
