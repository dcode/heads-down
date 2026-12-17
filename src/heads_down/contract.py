"""The Bridge contract: typed, validated State, Command and finished messages.

This is the only interface between the display and the Bridge. The wire format is JSON, version 1;
see ``docs/CONTRACT.md`` for topics, QoS, retained-message rules and the Link timing defaults.
Parsing never trusts its input: every violation raises `ContractError`.
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from heads_down.errors import HeadsDownError

if TYPE_CHECKING:
    from collections.abc import Callable

VERSION = 1


class ContractError(HeadsDownError):
    """A message does not satisfy the Bridge contract."""


@dataclass(frozen=True, slots=True)
class TopicRule:
    """Delivery rules for one MQTT topic.

    Attributes:
        name: The topic name.
        qos: The QoS level both sides use.
        retain: Whether the sender sets the retained flag.
    """

    name: str
    qos: int
    retain: bool


STATE_TOPIC = TopicRule("focus/desk/state", qos=1, retain=True)
COMMAND_TOPIC = TopicRule("focus/desk/command", qos=1, retain=False)
FINISHED_TOPIC = TopicRule("focus/desk/finished", qos=1, retain=False)
BRIDGE_TOPIC = TopicRule("focus/desk/bridge", qos=1, retain=True)
HEARTBEAT_TOPIC = TopicRule("focus/desk/heartbeat", qos=0, retain=False)

BRIDGE_ONLINE = "online"
BRIDGE_OFFLINE = "offline"

KEEPALIVE_S = 15
HEARTBEAT_S = 10
STALENESS_TIMEOUT_S = 30


class Mode(StrEnum):
    """What the desk is doing right now."""

    FOCUS = "focus"
    BREAK = "break"
    IDLE = "idle"
    MEETING_SOON = "meeting-soon"
    AFTER_MEETING = "after-meeting"
    DISCONNECTED = "disconnected"


class TimerKind(StrEnum):
    """What a countdown is counting toward."""

    POMODORO = "pomodoro"
    BREAK = "break"


class TimerStatus(StrEnum):
    """Whether a countdown is running or paused."""

    RUNNING = "running"
    PAUSED = "paused"


class CommandName(StrEnum):
    """A user intent sent from the display."""

    PAUSE = "pause"
    RESUME = "resume"
    START_POMODORO = "start_pomodoro"
    DISMISS = "dismiss"
    SKIP_BREAK = "skip_break"
    NOT_NOW = "not_now"


class AgendaKind(StrEnum):
    """The two kinds of agenda entry."""

    MEETING = "meeting"
    TIME_BLOCK = "timeblock"


def _utc(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _need_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None:
        msg = f"{name} must carry a UTC offset"
        raise ContractError(msg)


def _obj(data: object, name: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        msg = f"{name} must be an object"
        raise ContractError(msg)
    return data


def _str(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        msg = f"{key} must be a non-empty string"
        raise ContractError(msg)
    return value


def _opt_str(data: dict[str, Any], key: str) -> str | None:
    return None if data.get(key) is None else _str(data, key)


def _int(data: dict[str, Any], key: str) -> int:
    value = data.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        msg = f"{key} must be a non-negative integer"
        raise ContractError(msg)
    return value


def _opt_int(data: dict[str, Any], key: str) -> int | None:
    return None if data.get(key) is None else _int(data, key)


def _opt_bool(data: dict[str, Any], key: str) -> bool:
    value = data.get(key, False)
    if not isinstance(value, bool):
        msg = f"{key} must be a boolean"
        raise ContractError(msg)
    return value


def _ts(text: str, key: str) -> datetime:
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        msg = f"{key} must be an ISO 8601 timestamp"
        raise ContractError(msg) from None
    _need_aware(value, key)
    return value


def _enum[E: StrEnum](kind: type[E], data: dict[str, Any], key: str) -> E:
    text = _str(data, key)
    try:
        return kind(text)
    except ValueError:
        msg = f"{key} has unknown value {text!r}"
        raise ContractError(msg) from None


def _local(text: str, key: str, fmt: str) -> str:
    try:
        datetime.strptime(text, fmt)  # noqa: DTZ007 - local wall-clock text, no zone by design
    except ValueError:
        msg = f"{key} must match {fmt}"
        raise ContractError(msg) from None
    return text


def _list(data: dict[str, Any], key: str) -> list[Any]:
    value = data.get(key, [])
    if not isinstance(value, list):
        msg = f"{key} must be a list"
        raise ContractError(msg)
    return value


def _load(payload: bytes | str, name: str) -> dict[str, Any]:
    try:
        parsed = json.loads(payload)
    except ValueError:  # JSONDecodeError and UnicodeDecodeError are both ValueErrors
        msg = f"{name} is not valid JSON"
        raise ContractError(msg) from None
    data = _obj(parsed, name)
    if data.get("v") != VERSION:
        msg = f"{name} version must be {VERSION}"
        raise ContractError(msg)
    return data


def _dump(data: dict[str, Any]) -> str:
    return json.dumps({"v": VERSION, **data}, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class TaskRef:
    """A Task by id (its TaskNotes path) and display title."""

    id: str
    title: str

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form."""
        return {"id": self.id, "title": self.title}

    @classmethod
    def from_dict(cls, data: object) -> TaskRef:
        """Parse and validate a task reference."""
        obj = _obj(data, "task")
        return cls(_str(obj, "id"), _str(obj, "title"))


@dataclass(frozen=True, slots=True)
class MeetingRef:
    """A Meeting shown in `meeting-soon` or `after-meeting`.

    Attributes:
        title: The Meeting title.
        start: Local start, `YYYY-MM-DDTHH:MM`.
        end: Local end, `YYYY-MM-DDTHH:MM` (the Bridge applies its default when the note has none).
    """

    title: str
    start: str
    end: str

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form."""
        return {"title": self.title, "start": self.start, "end": self.end}

    @classmethod
    def from_dict(cls, data: object) -> MeetingRef:
        """Parse and validate a meeting reference."""
        obj = _obj(data, "meeting")
        fmt = "%Y-%m-%dT%H:%M"
        return cls(
            _str(obj, "title"),
            _local(_str(obj, "start"), "start", fmt),
            _local(_str(obj, "end"), "end", fmt),
        )


@dataclass(frozen=True, slots=True)
class AgendaItem:
    """One entry on the idle agenda Page.

    Attributes:
        kind: A Meeting or a Time block.
        title: What to show.
        start: Local `HH:MM`.
        end: Local `HH:MM`.
        task_id: The TaskNotes path of the Task scheduled at this time, for a Time block that
            stands for one; None otherwise. Optional on the wire, so older displays show it as
            a plain Time block.
    """

    kind: AgendaKind
    title: str
    start: str
    end: str
    task_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form; `task_id` only when set."""
        data = {"kind": self.kind.value, "title": self.title, "start": self.start, "end": self.end}
        return data if self.task_id is None else data | {"task_id": self.task_id}

    @classmethod
    def from_dict(cls, data: object) -> AgendaItem:
        """Parse and validate an agenda item."""
        obj = _obj(data, "agenda item")
        return cls(
            _enum(AgendaKind, obj, "kind"),
            _str(obj, "title"),
            _local(_str(obj, "start"), "start", "%H:%M"),
            _local(_str(obj, "end"), "end", "%H:%M"),
            _opt_str(obj, "task_id"),
        )


@dataclass(frozen=True, slots=True)
class Timer:
    """A countdown.

    A running timer has `ends_at` (UTC) and no `remaining_s`, so the display counts down locally.
    A paused timer has `remaining_s` and no `ends_at`. `duration_s` is the full length.
    """

    kind: TimerKind
    status: TimerStatus
    duration_s: int
    ends_at: datetime | None = None
    remaining_s: int | None = None

    def __post_init__(self) -> None:
        """Reject a timer whose fields do not match its status."""
        if self.status is TimerStatus.RUNNING:
            if self.ends_at is None or self.remaining_s is not None:
                msg = "a running timer needs ends_at and no remaining_s"
                raise ContractError(msg)
            _need_aware(self.ends_at, "ends_at")
        elif self.remaining_s is None or self.ends_at is not None:
            msg = "a paused timer needs remaining_s and no ends_at"
            raise ContractError(msg)
        elif self.remaining_s > self.duration_s:
            msg = "remaining_s cannot exceed duration_s"
            raise ContractError(msg)

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form."""
        out: dict[str, Any] = {
            "kind": self.kind.value,
            "status": self.status.value,
            "duration_s": self.duration_s,
        }
        if self.ends_at is not None:
            out["ends_at"] = _utc(self.ends_at)
        if self.remaining_s is not None:
            out["remaining_s"] = self.remaining_s
        return out

    @classmethod
    def from_dict(cls, data: object) -> Timer:
        """Parse and validate a timer."""
        obj = _obj(data, "timer")
        ends_at = _opt_str(obj, "ends_at")
        return cls(
            _enum(TimerKind, obj, "kind"),
            _enum(TimerStatus, obj, "status"),
            _int(obj, "duration_s"),
            None if ends_at is None else _ts(ends_at, "ends_at"),
            _opt_int(obj, "remaining_s"),
        )


@dataclass(frozen=True, slots=True)
class State:
    """The single snapshot the Bridge publishes. The display renders it and decides nothing.

    Attributes:
        mode: The active Mode.
        sent_at: When the Bridge built this State (UTC).
        timer: The countdown. Required in `focus` (a Pomodoro) and `break` (a Break); allowed in
            `meeting-soon`, where a Pomodoro keeps running until a tap pauses it; absent otherwise.
            A paused Pomodoro is `focus` with a paused timer.
        task: The current Task. Required in `focus`; in `after-meeting` it is the Task on offer.
        meeting: The Meeting. Required in `meeting-soon` and `after-meeting`.
        agenda: Today's agenda for the idle Page.
        tasks: Startable Tasks for the idle Page.
        skip_break_allowed: Whether a `skip_break` Command would be honored. Only ever true in
            `break`; the display shows its Skip break button when it is true.
    """

    mode: Mode
    sent_at: datetime
    timer: Timer | None = None
    task: TaskRef | None = None
    meeting: MeetingRef | None = None
    agenda: tuple[AgendaItem, ...] = ()
    tasks: tuple[TaskRef, ...] = ()
    skip_break_allowed: bool = False

    def __post_init__(self) -> None:
        """Reject a State whose fields do not fit its Mode."""
        _need_aware(self.sent_at, "sent_at")
        timer_kind = None if self.timer is None else self.timer.kind
        problem = None
        match self.mode:
            case Mode.FOCUS if timer_kind is not TimerKind.POMODORO or self.task is None:
                problem = "focus needs a pomodoro timer and a task"
            case Mode.BREAK if timer_kind is not TimerKind.BREAK:
                problem = "break needs a break timer"
            case Mode.MEETING_SOON if self.meeting is None:
                problem = "meeting-soon needs a meeting"
            case Mode.AFTER_MEETING if self.meeting is None or self.timer is not None:
                problem = "after-meeting needs a meeting and no timer"
            case Mode.IDLE | Mode.DISCONNECTED if self.timer is not None:
                problem = f"{self.mode.value} cannot carry a timer"
        if problem is None and self.skip_break_allowed and self.mode is not Mode.BREAK:
            problem = "only break can allow skipping the break"
        if problem is not None:
            raise ContractError(problem)

    def to_json(self) -> str:
        """Serialize to the wire format."""
        data: dict[str, Any] = {
            "mode": self.mode.value,
            "sent_at": _utc(self.sent_at),
            "timer": None if self.timer is None else self.timer.to_dict(),
            "task": None if self.task is None else self.task.to_dict(),
            "meeting": None if self.meeting is None else self.meeting.to_dict(),
            "agenda": [item.to_dict() for item in self.agenda],
            "tasks": [task.to_dict() for task in self.tasks],
            "skip_break_allowed": self.skip_break_allowed,
        }
        return _dump(data)


def _opt[T](data: dict[str, Any], key: str, parse: Callable[[object], T]) -> T | None:
    return None if data.get(key) is None else parse(data[key])


def parse_state(payload: bytes | str) -> State:
    """Parse and validate a State message.

    Args:
        payload: The raw MQTT payload.

    Returns:
        The validated State.

    Raises:
        ContractError: If the payload is not a valid version 1 State.
    """
    data = _load(payload, "state")
    return State(
        mode=_enum(Mode, data, "mode"),
        sent_at=_ts(_str(data, "sent_at"), "sent_at"),
        timer=_opt(data, "timer", Timer.from_dict),
        task=_opt(data, "task", TaskRef.from_dict),
        meeting=_opt(data, "meeting", MeetingRef.from_dict),
        agenda=tuple(AgendaItem.from_dict(item) for item in _list(data, "agenda")),
        tasks=tuple(TaskRef.from_dict(item) for item in _list(data, "tasks")),
        skip_break_allowed=_opt_bool(data, "skip_break_allowed"),
    )


@dataclass(frozen=True, slots=True)
class Command:
    """A user intent from the display.

    Attributes:
        command: What the user asked for.
        sent_at: When the display sent it (UTC).
        task_id: The Task to start; required for `start_pomodoro`, forbidden otherwise.
    """

    command: CommandName
    sent_at: datetime
    task_id: str | None = None

    def __post_init__(self) -> None:
        """Reject a Command whose fields do not fit its name."""
        _need_aware(self.sent_at, "sent_at")
        if (self.command is CommandName.START_POMODORO) != (self.task_id is not None):
            msg = "only start_pomodoro carries a task_id, and it requires one"
            raise ContractError(msg)

    def to_json(self) -> str:
        """Serialize to the wire format."""
        data: dict[str, Any] = {"command": self.command.value, "sent_at": _utc(self.sent_at)}
        if self.task_id is not None:
            data["task_id"] = self.task_id
        return _dump(data)


def parse_command(payload: bytes | str) -> Command:
    """Parse and validate a Command message.

    Args:
        payload: The raw MQTT payload.

    Returns:
        The validated Command.

    Raises:
        ContractError: If the payload is not a valid version 1 Command.
    """
    data = _load(payload, "command")
    return Command(
        _enum(CommandName, data, "command"),
        _ts(_str(data, "sent_at"), "sent_at"),
        _opt_str(data, "task_id"),
    )


@dataclass(frozen=True, slots=True)
class Finished:
    """The display's record of a countdown that ran out while the Link was down.

    Attributes:
        kind: A Pomodoro or a Break.
        started_at: When it started (UTC).
        ended_at: When it ran out (UTC).
        task_id: The Task the Pomodoro was on, if any.
    """

    kind: TimerKind
    started_at: datetime
    ended_at: datetime
    task_id: str | None = None

    def __post_init__(self) -> None:
        """Reject a record that ends before it starts."""
        _need_aware(self.started_at, "started_at")
        _need_aware(self.ended_at, "ended_at")
        if self.ended_at < self.started_at:
            msg = "ended_at cannot precede started_at"
            raise ContractError(msg)

    def to_json(self) -> str:
        """Serialize to the wire format."""
        data: dict[str, Any] = {
            "kind": self.kind.value,
            "started_at": _utc(self.started_at),
            "ended_at": _utc(self.ended_at),
            "task_id": self.task_id,
        }
        return _dump(data)


def parse_finished(payload: bytes | str) -> Finished:
    """Parse and validate a "finished" message.

    Args:
        payload: The raw MQTT payload.

    Returns:
        The validated finished record.

    Raises:
        ContractError: If the payload is not a valid version 1 finished message.
    """
    data = _load(payload, "finished")
    return Finished(
        _enum(TimerKind, data, "kind"),
        _ts(_str(data, "started_at"), "started_at"),
        _ts(_str(data, "ended_at"), "ended_at"),
        _opt_str(data, "task_id"),
    )
