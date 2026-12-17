import json
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from heads_down import contract
from heads_down.contract import (
    AgendaItem,
    AgendaKind,
    Command,
    CommandName,
    ContractError,
    Finished,
    MeetingRef,
    Mode,
    State,
    TaskRef,
    Timer,
    TimerKind,
    TimerStatus,
    parse_command,
    parse_finished,
    parse_state,
)

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
TASK = TaskRef("TaskNotes/Tasks/write.md", "Write")
MEETING = MeetingRef("Standup", "2026-01-05T09:30", "2026-01-05T10:00")
RUNNING = Timer(TimerKind.POMODORO, TimerStatus.RUNNING, 1500, ends_at=T0 + timedelta(minutes=25))
PAUSED = Timer(TimerKind.POMODORO, TimerStatus.PAUSED, 1500, remaining_s=600)
BREAK = Timer(TimerKind.BREAK, TimerStatus.RUNNING, 300, ends_at=T0 + timedelta(minutes=5))

STATES = {
    "idle": State(
        Mode.IDLE,
        T0,
        agenda=(
            AgendaItem(AgendaKind.MEETING, "Standup", "09:30", "10:00"),
            AgendaItem(AgendaKind.TIME_BLOCK, "Deep work", "10:00", "12:00"),
            AgendaItem(AgendaKind.TIME_BLOCK, "Docs", "13:30", "14:00", task_id="Tasks/Docs.md"),
        ),
        tasks=(TASK,),
    ),
    "focus running": State(Mode.FOCUS, T0, timer=RUNNING, task=TASK),
    "focus paused": State(Mode.FOCUS, T0, timer=PAUSED, task=TASK),
    "break": State(Mode.BREAK, T0, timer=BREAK),
    "break with the next task and skipping allowed": State(
        Mode.BREAK, T0, timer=BREAK, task=TASK, skip_break_allowed=True
    ),
    "meeting-soon": State(Mode.MEETING_SOON, T0, meeting=MEETING),
    "meeting-soon over a running pomodoro": State(
        Mode.MEETING_SOON, T0, timer=RUNNING, task=TASK, meeting=MEETING
    ),
    "after-meeting": State(Mode.AFTER_MEETING, T0, task=TASK, meeting=MEETING),
    "disconnected": State(Mode.DISCONNECTED, T0),
}


@pytest.mark.parametrize("state", STATES.values(), ids=STATES.keys())
def test_state_round_trips(state: State) -> None:
    assert parse_state(state.to_json()) == state
    assert parse_state(state.to_json().encode()) == state


def test_task_id_is_sent_only_for_a_scheduled_task() -> None:
    plain, scheduled = json.loads(STATES["idle"].to_json())["agenda"][1:]
    assert "task_id" not in plain
    assert scheduled["task_id"] == "Tasks/Docs.md"


def test_running_countdown_carries_ends_at_and_paused_carries_remaining() -> None:
    running = json.loads(STATES["focus running"].to_json())["timer"]
    paused = json.loads(STATES["focus paused"].to_json())["timer"]
    assert running["ends_at"] == "2026-01-05T09:25:00Z"
    assert "remaining_s" not in running
    assert paused["remaining_s"] == 600
    assert "ends_at" not in paused


def test_timestamps_are_normalized_to_utc() -> None:
    offset = timezone(timedelta(hours=-6))
    state = State(Mode.IDLE, datetime(2026, 1, 5, 3, 0, tzinfo=offset))
    assert json.loads(state.to_json())["sent_at"] == "2026-01-05T09:00:00Z"
    assert parse_state(state.to_json()).sent_at == T0


def test_unknown_fields_are_ignored() -> None:
    data = json.loads(STATES["idle"].to_json()) | {"future": 1}
    assert parse_state(json.dumps(data)) == STATES["idle"]


def test_a_state_without_skip_break_allowed_means_not_allowed() -> None:
    data = json.loads(STATES["break"].to_json())
    del data["skip_break_allowed"]
    assert parse_state(json.dumps(data)).skip_break_allowed is False


def test_absent_lists_default_to_empty() -> None:
    data = json.loads(STATES["disconnected"].to_json())
    del data["agenda"], data["tasks"]
    assert parse_state(json.dumps(data)) == STATES["disconnected"]


def _state_data(**changes: Any) -> str:
    data = json.loads(STATES["focus running"].to_json()) | changes
    return json.dumps({k: v for k, v in data.items() if v != "DROP"})


BAD_STATES = {
    "not json": "{nope",
    "not utf-8": b"\xff\xfe",
    "not an object": "[]",
    "wrong version": _state_data(v=2),
    "missing version": _state_data(v="DROP"),
    "unknown mode": _state_data(mode="party"),
    "mode not a string": _state_data(mode=3),
    "naive sent_at": _state_data(sent_at="2026-01-05T09:00:00"),
    "garbled sent_at": _state_data(sent_at="yesterday"),
    "timer not an object": _state_data(timer=1),
    "running without ends_at": _state_data(
        timer={"kind": "pomodoro", "status": "running", "duration_s": 60}
    ),
    "running with remaining": _state_data(
        timer={
            "kind": "pomodoro",
            "status": "running",
            "duration_s": 60,
            "ends_at": "2026-01-05T09:25:00Z",
            "remaining_s": 5,
        }
    ),
    "naive ends_at": _state_data(
        timer={
            "kind": "pomodoro",
            "status": "running",
            "duration_s": 60,
            "ends_at": "2026-01-05T09:25:00",
        }
    ),
    "paused without remaining": _state_data(
        timer={"kind": "pomodoro", "status": "paused", "duration_s": 60}
    ),
    "paused with ends_at": _state_data(
        timer={
            "kind": "pomodoro",
            "status": "paused",
            "duration_s": 60,
            "remaining_s": 5,
            "ends_at": "2026-01-05T09:25:00Z",
        }
    ),
    "remaining over duration": _state_data(
        timer={"kind": "pomodoro", "status": "paused", "duration_s": 60, "remaining_s": 61}
    ),
    "negative duration": _state_data(
        timer={"kind": "pomodoro", "status": "paused", "duration_s": -1, "remaining_s": 0}
    ),
    "boolean duration": _state_data(
        timer={"kind": "pomodoro", "status": "paused", "duration_s": True, "remaining_s": 0}
    ),
    "focus without task": _state_data(task=None),
    "focus with break timer": _state_data(
        timer={
            "kind": "break",
            "status": "running",
            "duration_s": 60,
            "ends_at": "2026-01-05T09:25:00Z",
        }
    ),
    "break without timer": _state_data(mode="break", timer=None),
    "meeting-soon without meeting": _state_data(mode="meeting-soon", meeting=None),
    "after-meeting without meeting": _state_data(mode="after-meeting", timer=None, meeting=None),
    "after-meeting with timer": _state_data(
        mode="after-meeting",
        meeting={"title": "x", "start": "2026-01-05T09:30", "end": "2026-01-05T10:00"},
    ),
    "idle with timer": _state_data(mode="idle"),
    "meeting with bad start": _state_data(
        meeting={"title": "x", "start": "9:30", "end": "2026-01-05T10:00"}
    ),
    "agenda not a list": _state_data(agenda={}),
    "agenda item with bad time": _state_data(
        agenda=[{"kind": "meeting", "title": "x", "start": "25:00", "end": "10:00"}]
    ),
    "agenda item with unknown kind": _state_data(
        agenda=[{"kind": "party", "title": "x", "start": "09:00", "end": "10:00"}]
    ),
    "agenda item not an object": _state_data(agenda=["x"]),
    "agenda item with an empty task_id": _state_data(
        agenda=[
            {"kind": "timeblock", "title": "x", "start": "09:00", "end": "10:00", "task_id": ""}
        ]
    ),
    "task without title": _state_data(task={"id": "a"}),
    "skip_break_allowed not a boolean": _state_data(skip_break_allowed="yes"),
    "skip_break_allowed outside a break": _state_data(skip_break_allowed=True),
}


@pytest.mark.parametrize("payload", BAD_STATES.values(), ids=BAD_STATES.keys())
def test_bad_state_is_rejected(payload: str | bytes) -> None:
    with pytest.raises(ContractError):
        parse_state(payload)


def test_naive_datetimes_cannot_be_constructed() -> None:
    with pytest.raises(ContractError, match="UTC offset"):
        State(Mode.IDLE, datetime(2026, 1, 5, 9, 0))  # noqa: DTZ001 - the point of the test


COMMANDS = {
    "pause": Command(CommandName.PAUSE, T0),
    "resume": Command(CommandName.RESUME, T0),
    "dismiss": Command(CommandName.DISMISS, T0),
    "skip_break": Command(CommandName.SKIP_BREAK, T0),
    "not_now": Command(CommandName.NOT_NOW, T0),
    "start_pomodoro": Command(CommandName.START_POMODORO, T0, task_id=TASK.id),
}


@pytest.mark.parametrize("command", COMMANDS.values(), ids=COMMANDS.keys())
def test_command_round_trips(command: Command) -> None:
    assert parse_command(command.to_json()) == command


@pytest.mark.parametrize(
    "payload",
    [
        {"v": 1, "command": "start_pomodoro", "sent_at": "2026-01-05T09:00:00Z"},
        {"v": 1, "command": "pause", "sent_at": "2026-01-05T09:00:00Z", "task_id": "a"},
        {"v": 1, "command": "dance", "sent_at": "2026-01-05T09:00:00Z"},
        {"v": 1, "command": "pause", "sent_at": "2026-01-05T09:00:00"},
        {"v": 1, "command": "pause"},
        {"v": 1, "command": "pause", "sent_at": "2026-01-05T09:00:00Z", "task_id": 3},
    ],
)
def test_bad_command_is_rejected(payload: dict[str, Any]) -> None:
    with pytest.raises(ContractError):
        parse_command(json.dumps(payload))


def test_finished_round_trips_with_and_without_task() -> None:
    for task_id in (TASK.id, None):
        done = Finished(TimerKind.POMODORO, T0, T0 + timedelta(minutes=25), task_id)
        assert parse_finished(done.to_json()) == done


@pytest.mark.parametrize(
    "payload",
    [
        {
            "v": 1,
            "kind": "pomodoro",
            "started_at": "2026-01-05T09:10:00Z",
            "ended_at": "2026-01-05T09:00:00Z",
        },
        {"v": 1, "kind": "pomodoro", "started_at": "2026-01-05T09:00:00Z"},
        {
            "v": 1,
            "kind": "nap",
            "started_at": "2026-01-05T09:00:00Z",
            "ended_at": "2026-01-05T09:10:00Z",
        },
        {
            "v": 1,
            "kind": "pomodoro",
            "started_at": "2026-01-05T09:00:00",
            "ended_at": "2026-01-05T09:10:00Z",
        },
    ],
)
def test_bad_finished_is_rejected(payload: dict[str, Any]) -> None:
    with pytest.raises(ContractError):
        parse_finished(json.dumps(payload))


def test_finished_with_naive_construction_is_rejected() -> None:
    with pytest.raises(ContractError, match="UTC offset"):
        Finished(TimerKind.BREAK, datetime(2026, 1, 5, 9, 0), T0)  # noqa: DTZ001 - the point


def test_topic_rules_follow_the_documented_table() -> None:
    assert (contract.STATE_TOPIC.qos, contract.STATE_TOPIC.retain) == (1, True)
    assert (contract.COMMAND_TOPIC.qos, contract.COMMAND_TOPIC.retain) == (1, False)
    assert (contract.FINISHED_TOPIC.qos, contract.FINISHED_TOPIC.retain) == (1, False)
    assert (contract.BRIDGE_TOPIC.qos, contract.BRIDGE_TOPIC.retain) == (1, True)
    assert (contract.HEARTBEAT_TOPIC.qos, contract.HEARTBEAT_TOPIC.retain) == (0, False)
    assert (contract.KEEPALIVE_S, contract.HEARTBEAT_S, contract.STALENESS_TIMEOUT_S) == (
        15,
        10,
        30,
    )
