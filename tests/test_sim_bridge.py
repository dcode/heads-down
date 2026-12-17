import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from heads_down import sim_bridge
from heads_down.contract import (
    Command,
    CommandName,
    Finished,
    Mode,
    TimerKind,
    TimerStatus,
    parse_state,
)
from heads_down.sim_bridge import FakeBridge, Outage

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
TASK_ID = sim_bridge.SAMPLE_TASKS[1].id


def cmd(name: CommandName, task_id: str | None = None, at: datetime = T0) -> Command:
    return Command(name, at, task_id)


@pytest.fixture
def bridge() -> FakeBridge:
    return FakeBridge()


# --- the fake Bridge's state machine ---------------------------------------------------


def test_starts_idle_with_tasks_and_agenda(bridge: FakeBridge) -> None:
    state = bridge.state(T0)
    assert state.mode is Mode.IDLE
    assert state.tasks == sim_bridge.SAMPLE_TASKS
    assert state.agenda == sim_bridge.SAMPLE_AGENDA


@pytest.mark.parametrize(
    "mode", [Mode.FOCUS, Mode.BREAK, Mode.MEETING_SOON, Mode.AFTER_MEETING, Mode.IDLE]
)
def test_every_mode_carries_the_agenda_and_tasks(bridge: FakeBridge, mode: Mode) -> None:
    bridge.set_mode(mode, T0)
    state = bridge.state(T0)
    assert state.mode is mode
    assert state.tasks == sim_bridge.SAMPLE_TASKS
    assert state.agenda == sim_bridge.SAMPLE_AGENDA


def test_sent_at_only_moves_when_the_state_changes(bridge: FakeBridge) -> None:
    first = bridge.state(T0)
    assert bridge.state(T0 + timedelta(seconds=7)).sent_at == first.sent_at
    later = T0 + timedelta(seconds=30)
    bridge.apply(cmd(CommandName.START_POMODORO, TASK_ID, later), later)
    assert bridge.state(later + timedelta(seconds=1)).sent_at == later
    bridge.apply(cmd(CommandName.RESUME), later + timedelta(seconds=5))  # ignored: no change
    assert bridge.state(later + timedelta(seconds=9)).sent_at == later


def test_expiry_stamps_the_moment_the_timer_ran_out(bridge: FakeBridge) -> None:
    bridge.apply(cmd(CommandName.START_POMODORO, TASK_ID), T0)
    ended = T0 + timedelta(seconds=sim_bridge.POMODORO_S)
    assert bridge.state(ended + timedelta(seconds=3)).sent_at == ended


def test_start_pomodoro_enters_focus(bridge: FakeBridge) -> None:
    assert bridge.apply(cmd(CommandName.START_POMODORO, TASK_ID), T0)
    state = bridge.state(T0)
    assert state.mode is Mode.FOCUS
    assert state.task == sim_bridge.SAMPLE_TASKS[1]
    assert state.timer is not None
    assert state.timer.kind is TimerKind.POMODORO
    assert state.timer.ends_at == T0 + timedelta(seconds=sim_bridge.POMODORO_S)


def test_start_pomodoro_on_unknown_task_uses_the_id_as_title(bridge: FakeBridge) -> None:
    bridge.apply(cmd(CommandName.START_POMODORO, "Other/Task.md"), T0)
    task = bridge.state(T0).task
    assert task is not None
    assert task.title == "Task"


def test_pause_then_resume(bridge: FakeBridge) -> None:
    bridge.apply(cmd(CommandName.START_POMODORO, TASK_ID), T0)
    later = T0 + timedelta(seconds=100)
    assert bridge.apply(cmd(CommandName.PAUSE, at=later), later)
    paused = bridge.state(later + timedelta(hours=1))
    assert paused.mode is Mode.FOCUS
    assert paused.timer is not None
    assert paused.timer.status is TimerStatus.PAUSED
    assert paused.timer.remaining_s == sim_bridge.POMODORO_S - 100

    resumed_at = later + timedelta(minutes=10)
    assert bridge.apply(cmd(CommandName.RESUME, at=resumed_at), resumed_at)
    running = bridge.state(resumed_at)
    assert running.timer is not None
    assert running.timer.ends_at == resumed_at + timedelta(seconds=sim_bridge.POMODORO_S - 100)


def test_commands_that_do_not_fit_the_mode_are_ignored(bridge: FakeBridge) -> None:
    assert not bridge.apply(cmd(CommandName.PAUSE), T0)
    assert not bridge.apply(cmd(CommandName.RESUME), T0)
    assert not bridge.apply(cmd(CommandName.DISMISS), T0)
    bridge.apply(cmd(CommandName.START_POMODORO, TASK_ID), T0)
    assert not bridge.apply(cmd(CommandName.RESUME), T0)
    assert not bridge.apply(cmd(CommandName.DISMISS), T0)
    bridge.apply(cmd(CommandName.PAUSE), T0)
    assert not bridge.apply(cmd(CommandName.PAUSE), T0)


def test_dismiss_leaves_after_meeting(bridge: FakeBridge) -> None:
    bridge.set_mode(Mode.AFTER_MEETING, T0)
    assert bridge.state(T0).mode is Mode.AFTER_MEETING
    assert bridge.apply(cmd(CommandName.DISMISS), T0)
    assert bridge.state(T0).mode is Mode.IDLE


def test_a_break_can_be_skipped_and_says_so(bridge: FakeBridge) -> None:
    assert not bridge.apply(cmd(CommandName.SKIP_BREAK), T0)
    assert not bridge.state(T0).skip_break_allowed
    bridge.set_mode(Mode.BREAK, T0)
    assert bridge.state(T0).skip_break_allowed
    assert bridge.apply(cmd(CommandName.SKIP_BREAK), T0)
    assert bridge.state(T0).mode is Mode.IDLE


def test_stop_pomodoro_ends_a_running_or_paused_pomodoro_with_no_break(
    bridge: FakeBridge,
) -> None:
    bridge.apply(cmd(CommandName.START_POMODORO, TASK_ID), T0)
    assert bridge.apply(cmd(CommandName.STOP_POMODORO), T0)
    assert bridge.state(T0).mode is Mode.IDLE
    bridge.apply(cmd(CommandName.START_POMODORO, TASK_ID), T0)
    bridge.apply(cmd(CommandName.PAUSE), T0)
    assert bridge.apply(cmd(CommandName.STOP_POMODORO), T0)
    state = bridge.state(T0 + timedelta(seconds=sim_bridge.POMODORO_S))
    assert state.mode is Mode.IDLE
    assert state.timer is None


@pytest.mark.parametrize("mode", [Mode.IDLE, Mode.BREAK, Mode.MEETING_SOON, Mode.AFTER_MEETING])
def test_stop_pomodoro_is_ignored_outside_focus(bridge: FakeBridge, mode: Mode) -> None:
    bridge.set_mode(mode, T0)
    assert not bridge.apply(cmd(CommandName.STOP_POMODORO), T0)
    assert bridge.state(T0).mode is mode


def test_not_now_dismisses_the_break_in_and_keeps_the_pomodoro(bridge: FakeBridge) -> None:
    bridge.set_mode(Mode.MEETING_SOON, T0)
    assert not bridge.apply(cmd(CommandName.DISMISS), T0)
    assert bridge.apply(cmd(CommandName.NOT_NOW), T0)
    state = bridge.state(T0)
    assert state.mode is Mode.FOCUS
    assert state.meeting is None
    assert state.timer is not None
    assert not bridge.apply(cmd(CommandName.NOT_NOW), T0)


def test_start_pomodoro_leaves_after_meeting(bridge: FakeBridge) -> None:
    bridge.set_mode(Mode.AFTER_MEETING, T0)
    assert bridge.apply(cmd(CommandName.START_POMODORO, TASK_ID), T0)
    assert bridge.state(T0).mode is Mode.FOCUS


def test_pomodoro_ends_into_a_break_then_idle(bridge: FakeBridge) -> None:
    bridge.apply(cmd(CommandName.START_POMODORO, TASK_ID), T0)
    after_focus = T0 + timedelta(seconds=sim_bridge.POMODORO_S)
    state = bridge.state(after_focus)
    assert state.mode is Mode.BREAK
    assert state.timer is not None
    assert state.timer.kind is TimerKind.BREAK
    assert state.timer.ends_at == after_focus + timedelta(seconds=sim_bridge.BREAK_S)

    after_break = after_focus + timedelta(seconds=sim_bridge.BREAK_S)
    assert bridge.state(after_break).mode is Mode.IDLE


@pytest.mark.parametrize("mode", list(Mode))
def test_every_mode_can_be_forced_and_is_valid(bridge: FakeBridge, mode: Mode) -> None:
    bridge.set_mode(mode, T0)
    state = bridge.state(T0)
    assert state.mode is mode
    assert parse_state(state.to_json()) == state


def test_meeting_soon_carries_a_running_pomodoro(bridge: FakeBridge) -> None:
    bridge.set_mode(Mode.MEETING_SOON, T0)
    state = bridge.state(T0)
    assert state.meeting is not None
    assert state.timer is not None
    assert state.timer.status is TimerStatus.RUNNING


def test_pause_during_meeting_soon_keeps_the_mode(bridge: FakeBridge) -> None:
    bridge.set_mode(Mode.MEETING_SOON, T0)
    assert bridge.apply(cmd(CommandName.PAUSE), T0)
    state = bridge.state(T0)
    assert state.mode is Mode.MEETING_SOON
    assert state.timer is not None
    assert state.timer.status is TimerStatus.PAUSED


def test_break_state_is_a_break_when_forced(bridge: FakeBridge) -> None:
    bridge.set_mode(Mode.BREAK, T0)
    assert bridge.state(T0).timer is not None
    assert not bridge.apply(cmd(CommandName.PAUSE), T0)


# --- the console ------------------------------------------------------------------------


def test_console_switches_mode(bridge: FakeBridge) -> None:
    assert "focus" in sim_bridge.console_line(bridge, "mode focus", T0)
    assert bridge.state(T0).mode is Mode.FOCUS


def test_console_rejects_unknown_input(bridge: FakeBridge) -> None:
    assert "unknown mode" in sim_bridge.console_line(bridge, "mode nope", T0)
    assert "Type" in sim_bridge.console_line(bridge, "hello", T0)
    assert sim_bridge.console_line(bridge, "   ", T0) == ""
    assert bridge.state(T0).mode is Mode.IDLE


# --- the HTTP interface ------------------------------------------------------------------


def request(bridge: FakeBridge, method: str, path: str, body: str = "") -> tuple[int, str]:
    return sim_bridge.handle(bridge, method, path, body.encode(), T0)


def test_get_state_returns_the_current_state(bridge: FakeBridge) -> None:
    status, body = request(bridge, "GET", "/state")
    assert status == 200
    assert parse_state(body) == bridge.state(T0)


def test_post_command_applies_it(bridge: FakeBridge) -> None:
    command = cmd(CommandName.START_POMODORO, TASK_ID)
    status, _ = request(bridge, "POST", "/command", command.to_json())
    assert status == 202
    assert bridge.state(T0).mode is Mode.FOCUS
    assert bridge.received == [command]


def test_post_stop_pomodoro_returns_to_idle(bridge: FakeBridge) -> None:
    request(bridge, "POST", "/command", cmd(CommandName.START_POMODORO, TASK_ID).to_json())
    status, _ = request(bridge, "POST", "/command", cmd(CommandName.STOP_POMODORO).to_json())
    assert status == 202
    assert bridge.state(T0).mode is Mode.IDLE


def test_ignored_command_is_still_accepted_and_recorded(bridge: FakeBridge) -> None:
    command = cmd(CommandName.PAUSE)
    status, _ = request(bridge, "POST", "/command", command.to_json())
    assert status == 202
    assert bridge.state(T0).mode is Mode.IDLE
    assert bridge.received == [command]


def test_invalid_command_is_rejected(bridge: FakeBridge) -> None:
    status, body = request(bridge, "POST", "/command", "{}")
    assert status == 400
    assert "version" in body
    assert bridge.received == []


def test_unknown_route_and_method(bridge: FakeBridge) -> None:
    assert request(bridge, "GET", "/nope")[0] == 404
    assert request(bridge, "DELETE", "/state")[0] == 405


# --- simulated outages and the Finished sink -----------------------------------------------


def finished(kind: TimerKind = TimerKind.POMODORO, task_id: str | None = TASK_ID) -> Finished:
    return Finished(kind, T0, T0 + timedelta(seconds=sim_bridge.POMODORO_S), task_id)


def test_a_live_bridge_answers_state_normally(bridge: FakeBridge) -> None:
    assert bridge.outage is Outage.LIVE
    assert request(bridge, "GET", "/state")[0] == 200


def test_offline_bridge_answers_503_like_a_retained_offline_status(bridge: FakeBridge) -> None:
    bridge.outage = Outage.OFFLINE
    status, body = request(bridge, "GET", "/state")
    assert (status, body) == (503, "offline")


def test_silent_bridge_answers_204_so_the_display_hears_nothing(bridge: FakeBridge) -> None:
    bridge.outage = Outage.SILENT
    assert request(bridge, "GET", "/state") == (204, "")


def test_the_bridge_keeps_running_through_an_outage(bridge: FakeBridge) -> None:
    bridge.apply(cmd(CommandName.START_POMODORO, TASK_ID), T0)
    bridge.outage = Outage.OFFLINE
    bridge.outage = Outage.LIVE
    later = T0 + timedelta(seconds=sim_bridge.POMODORO_S)
    assert bridge.state(later).mode is Mode.BREAK


def test_finished_is_recorded_even_during_an_outage(bridge: FakeBridge) -> None:
    bridge.outage = Outage.OFFLINE
    record = finished()
    status, _ = request(bridge, "POST", "/finished", record.to_json())
    assert status == 202
    assert bridge.finished == [record]


def test_a_break_finished_has_no_task(bridge: FakeBridge) -> None:
    record = finished(TimerKind.BREAK, None)
    request(bridge, "POST", "/finished", record.to_json())
    assert bridge.finished[0].task_id is None


def test_invalid_finished_is_rejected(bridge: FakeBridge) -> None:
    status, _ = request(bridge, "POST", "/finished", "{}")
    assert status == 400
    assert bridge.finished == []


def test_finished_route_only_takes_posts(bridge: FakeBridge) -> None:
    assert request(bridge, "GET", "/finished")[0] == 405


def test_console_sets_the_link(bridge: FakeBridge) -> None:
    assert "offline" in sim_bridge.console_line(bridge, "link offline", T0)
    assert bridge.outage is Outage.OFFLINE
    assert "silent" in sim_bridge.console_line(bridge, "link silent", T0)
    assert bridge.outage is Outage.SILENT
    assert "live" in sim_bridge.console_line(bridge, "link live", T0)
    assert bridge.outage is Outage.LIVE


def test_console_rejects_an_unknown_link(bridge: FakeBridge) -> None:
    assert "unknown link" in sim_bridge.console_line(bridge, "link nope", T0)
    assert bridge.outage is Outage.LIVE


async def test_server_reports_offline_and_silent_over_http(bridge: FakeBridge) -> None:
    bridge.outage = Outage.OFFLINE
    raw = await exchange(bridge, b"GET /state HTTP/1.1\r\n\r\n")
    assert raw.startswith(b"HTTP/1.1 503 Service Unavailable")
    bridge.outage = Outage.SILENT
    raw = await exchange(bridge, b"GET /state HTTP/1.1\r\n\r\n")
    assert raw.startswith(b"HTTP/1.1 204 No Content")


async def test_server_accepts_a_finished_post(bridge: FakeBridge) -> None:
    payload = finished().to_json().encode()
    raw = await exchange(
        bridge,
        b"POST /finished HTTP/1.1\r\nContent-Length: %d\r\n\r\n%s" % (len(payload), payload),
    )
    assert raw.startswith(b"HTTP/1.1 202 Accepted")
    assert len(bridge.finished) == 1


# --- the asyncio server -------------------------------------------------------------------


class FakeWriter:
    def __init__(self) -> None:
        self.data = b""
        self.closed = False

    def write(self, data: bytes) -> None:
        self.data += data

    async def drain(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        pass


async def exchange(bridge: FakeBridge, raw: bytes) -> bytes:
    reader = asyncio.StreamReader()
    reader.feed_data(raw)
    reader.feed_eof()
    writer = FakeWriter()
    await sim_bridge.serve_connection(bridge, lambda: T0, reader, writer)
    assert writer.closed
    return writer.data


async def test_server_answers_a_get(bridge: FakeBridge) -> None:
    raw = await exchange(bridge, b"GET /state HTTP/1.1\r\nHost: x\r\n\r\n")
    head, _, body = raw.partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.1 200 OK")
    assert b"Content-Type: application/json" in head
    assert parse_state(body) == bridge.state(T0)


async def test_server_reads_a_post_body(bridge: FakeBridge) -> None:
    payload = cmd(CommandName.START_POMODORO, TASK_ID).to_json().encode()
    raw = await exchange(
        bridge,
        b"POST /command HTTP/1.1\r\nContent-Length: %d\r\n\r\n%s" % (len(payload), payload),
    )
    assert raw.startswith(b"HTTP/1.1 202 Accepted")
    assert bridge.state(T0).mode is Mode.FOCUS


async def test_server_survives_a_garbage_request(bridge: FakeBridge) -> None:
    raw = await exchange(bridge, b"\r\n")
    assert raw.startswith(b"HTTP/1.1 400 Bad Request")


async def test_server_survives_a_bad_content_length(bridge: FakeBridge) -> None:
    raw = await exchange(bridge, b"POST /command HTTP/1.1\r\nContent-Length: x\r\n\r\n")
    assert raw.startswith(b"HTTP/1.1 400 Bad Request")


# --- the command line ---------------------------------------------------------------------


def test_parse_args_defaults() -> None:
    options = sim_bridge.parse_args([])
    assert options.host == sim_bridge.DEFAULT_HOST
    assert options.port == sim_bridge.DEFAULT_PORT
    assert options.mode is Mode.IDLE


def test_parse_args_overrides() -> None:
    options = sim_bridge.parse_args(["--port", "9000", "--mode", "focus"])
    assert options.port == 9000
    assert options.mode is Mode.FOCUS


def test_main_runs_the_server(bridge: FakeBridge) -> None:
    calls: list[sim_bridge.Options] = []

    async def fake_run(options: sim_bridge.Options) -> None:
        calls.append(options)

    assert sim_bridge.main(["--mode", "break"], runner=fake_run) == 0
    assert calls[0].mode is Mode.BREAK


def test_main_reports_a_keyboard_interrupt() -> None:
    async def interrupted(options: sim_bridge.Options) -> None:
        raise KeyboardInterrupt

    assert sim_bridge.main([], runner=interrupted) == sim_bridge.EXIT_INTERRUPTED
