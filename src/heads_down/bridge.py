"""The Bridge: owns the broker session and publishes the State the display renders.

This skeleton connects, announces itself (`online`, with an `offline` last will), subscribes to
the display's messages and publishes an `idle` State plus a heartbeat on a fixed interval. The
MQTT client and the clock are injected so tests drive it through the harness.
"""

import asyncio
import hashlib
import hmac
import json
import logging
import secrets
import time
from contextlib import nullcontext, suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Protocol

from heads_down.contract import (
    BRIDGE_OFFLINE,
    BRIDGE_ONLINE,
    BRIDGE_TOPIC,
    COMMAND_TOPIC,
    FINISHED_TOPIC,
    HEARTBEAT_TOPIC,
    STALENESS_TIMEOUT_S,
    STATE_TOPIC,
    Command,
    CommandName,
    ContractError,
    Finished,
    MeetingRef,
    TaskRef,
    parse_command,
    parse_finished,
)
from heads_down.modes import ModeEngine
from heads_down.pomodoro import COMPLETED_EVENT, WEBHOOK_EVENTS, PomodoroApi
from heads_down.reconcile import Reconciler
from heads_down.tasknotes import TaskNotesClient, TaskNotesError
from heads_down.vault import LOCAL_DATETIME, Meeting, VaultReader

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Mapping
    from contextlib import AbstractAsyncContextManager

    from heads_down.config import Config
    from heads_down.tasknotes import TaskNotesApi
    from heads_down.webhook import WebhookHandler

    type Listen = Callable[[WebhookHandler], AbstractAsyncContextManager[None]]

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Will:
    """The message the broker publishes if the Bridge vanishes without disconnecting.

    Attributes:
        topic: Topic to publish on.
        payload: Text payload.
        qos: Delivery level.
        retain: Whether the broker retains it.
    """

    topic: str
    payload: str
    qos: int
    retain: bool


class Incoming(Protocol):
    """A message received from the broker."""

    @property
    def topic(self) -> str:
        """The topic it arrived on."""
        ...

    @property
    def payload(self) -> bytes:
        """The raw payload."""
        ...


class MqttClient(Protocol):
    """The slice of an MQTT client the Bridge uses."""

    async def connect(self) -> None:
        """Connect to the broker (registering the last will given at construction)."""
        ...

    async def disconnect(self) -> None:
        """Disconnect cleanly, which discards the last will."""
        ...

    async def subscribe(self, topic_filter: str, qos: int = 0) -> None:
        """Subscribe to a topic filter."""
        ...

    async def publish(
        self, topic: str, payload: str, qos: int = 0, *, retain: bool = False
    ) -> None:
        """Publish a message."""
        ...

    def messages(self) -> AsyncIterator[Incoming]:
        """Yield each message received on the subscriptions, until the client disconnects."""
        ...


class Clock(Protocol):
    """Time, injectable so tests control it."""

    def now(self) -> datetime:
        """Return the current time (timezone-aware)."""
        ...

    async def sleep(self, seconds: float) -> None:
        """Suspend for `seconds`."""
        ...


class SystemClock:
    """The real clock."""

    def now(self) -> datetime:
        """Return the current UTC time."""
        return datetime.fromtimestamp(time.time(), UTC)

    async def sleep(self, seconds: float) -> None:
        """Suspend for `seconds`."""
        await asyncio.sleep(seconds)


SIGNATURE_HEADER = "x-tasknotes-signature"
OFFLINE_WILL = Will(BRIDGE_TOPIC.name, BRIDGE_OFFLINE, BRIDGE_TOPIC.qos, retain=BRIDGE_TOPIC.retain)


class Bridge[C: MqttClient]:
    """Connects to the broker and keeps the display's State and Link signals fresh.

    Attributes:
        client: The MQTT client, built by the factory with the `offline` last will.
    """

    def __init__(
        self,
        config: Config,
        client_factory: Callable[[Will], C],
        clock: Clock,
        *,
        tasknotes: TaskNotesApi | None = None,
        listen: Listen | None = None,
    ) -> None:
        """Create a Bridge.

        Args:
            config: The loaded configuration.
            client_factory: Builds a client (persistent session, TLS, credentials) that registers
                the given last will when it connects.
            clock: The time source.
            tasknotes: The TaskNotes API; without it the idle Task list stays empty and Pomodoro
                Commands do nothing.
            listen: Serves webhook deliveries to the handler it is given while its context is open;
                None means no listener.
        """
        self._config = config
        self._clock = clock
        self._vault = VaultReader(config.vault)
        self._tasknotes = None if tasknotes is None else TaskNotesClient(tasknotes)
        self._tasks: tuple[TaskRef, ...] = ()
        self._pomodoro = PomodoroApi(tasknotes)
        self._engine = ModeEngine(allow_skip_break=config.allow_skip_break)
        self._meetings: tuple[datetime, date, list[Meeting]] | None = None
        self._breakin: Meeting | None = None
        self._underway: Meeting | None = None
        self._paused_task: str | None = None
        self._stale_pause: str | None = None
        self._after: tuple[Meeting, TaskRef | None] | None = None
        self._dismissed: set[tuple[str, datetime]] = set()
        self._reconciler = Reconciler(config.vault.path, self._pomodoro)
        self._unsettled: list[Finished] = []
        self._listen = listen
        self._poll_interval = timedelta(seconds=config.poll_s)
        self._webhook_secret = secrets.token_hex(32)
        self._registered = False
        self.webhook_url = f"http://127.0.0.1:{config.webhook_port}/webhook"
        self.client: C = client_factory(OFFLINE_WILL)

    async def run(self) -> None:
        """Connect, announce `online` and publish State and heartbeats until cancelled.

        A clean stop publishes `offline` itself before disconnecting, because a clean disconnect
        discards the last will.
        """
        await self.client.connect()
        try:
            await self.client.publish(
                BRIDGE_TOPIC.name, BRIDGE_ONLINE, BRIDGE_TOPIC.qos, retain=BRIDGE_TOPIC.retain
            )
            await self.client.subscribe(COMMAND_TOPIC.name, COMMAND_TOPIC.qos)
            await self.client.subscribe(FINISHED_TOPIC.name, FINISHED_TOPIC.qos)
            await self._refresh()
            await self._publish_state()
            async with self._listening(), asyncio.TaskGroup() as group:
                group.create_task(self._heartbeats())
                group.create_task(self._receive())
                group.create_task(self._poll())
        finally:
            await self.client.publish(
                BRIDGE_TOPIC.name, BRIDGE_OFFLINE, BRIDGE_TOPIC.qos, retain=BRIDGE_TOPIC.retain
            )
            await self.client.disconnect()

    def _listening(self) -> AbstractAsyncContextManager[None]:
        if self._listen is None:
            return nullcontext()
        return self._listen(self.handle_webhook)

    async def _heartbeats(self) -> None:
        while True:
            await self._clock.sleep(self._config.heartbeat_s)
            await self.client.publish(
                HEARTBEAT_TOPIC.name,
                self._clock.now().isoformat(),
                HEARTBEAT_TOPIC.qos,
                retain=HEARTBEAT_TOPIC.retain,
            )
            await self._publish_state()

    async def _poll(self) -> None:
        """Pick up changes made in Obsidian, which TaskNotes does not announce (pause, resume)."""
        while True:
            await self._ensure_webhook()
            await self._clock.sleep(self._config.poll_s)
            await self._settle_finished()
            changed = await self._refresh()
            changed = await self._advance_meetings() or changed
            if changed or self._upcoming(self._clock.now()) != self._breakin:
                await self._publish_state()

    async def _ensure_webhook(self) -> None:
        if self._registered:
            return
        try:
            await self._pomodoro.register_webhook(self.webhook_url, self._webhook_secret)
        except TaskNotesError:
            return
        self._registered = True

    async def handle_webhook(self, body: bytes, headers: Mapping[str, str]) -> int:
        """Handle one TaskNotes webhook delivery.

        Args:
            body: The raw request body.
            headers: The request headers.

        Returns:
            The HTTP status to answer with: 401 if the signature is missing or wrong, 400 if the
            body is not a JSON object, otherwise 200.
        """
        signature = {k.lower(): v for k, v in headers.items()}.get(SIGNATURE_HEADER, "")
        expected = hmac.new(self._webhook_secret.encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return 401
        try:
            event = json.loads(body).get("event")
        except ValueError, AttributeError:
            return 400
        if event in WEBHOOK_EVENTS:
            changed = await self._refresh()
            if event == COMPLETED_EVENT and not (self._engine.focusing or self._engine.resting):
                self._engine.begin_break(self._clock.now(), self._config.break_minutes * 60)
                changed = True
            if changed:
                await self._publish_state()
        return 200

    async def _receive(self) -> None:
        async for message in self.client.messages():
            if message.topic == COMMAND_TOPIC.name:
                await self._on_command(message.payload)
            else:  # the only other subscription is FINISHED_TOPIC
                await self._on_finished(message.payload)

    async def _on_finished(self, payload: bytes) -> None:
        """Queue a finished interval and try to settle it (see `Reconciler`)."""
        try:
            finished = parse_finished(payload)
        except ContractError:
            return
        if finished not in self._unsettled:
            self._unsettled.append(finished)
        await self._settle_finished()

    async def _settle_finished(self) -> None:
        """Settle queued intervals; any TaskNotes could not be asked about wait for the next try."""
        outcomes = [(item, await self._reconciler.settle(item)) for item in self._unsettled]
        self._unsettled = [item for item, settled in outcomes if not settled]

    async def _on_command(self, payload: bytes) -> None:
        try:
            command = parse_command(payload)
        except ContractError:
            return
        age_s = (self._clock.now() - command.sent_at).total_seconds()
        if age_s <= STALENESS_TIMEOUT_S:
            await self._run(command)
        await self._publish_state()

    async def _run(self, command: Command) -> None:
        """Send a Command that fits the current Mode to TaskNotes, then adopt the result."""
        engine = self._engine
        if command.command is CommandName.NOT_NOW:
            if (meeting := self._upcoming(self._clock.now())) is not None:
                self._dismissed.add((meeting.title, meeting.start))
            return
        if command.command is CommandName.DISMISS:
            self._after = None
            return
        try:
            if command.command is CommandName.START_POMODORO and not engine.focusing:
                await self._pomodoro.start(command.task_id or "")
                self._after = None
            elif command.command is CommandName.PAUSE and engine.focusing and not engine.paused:
                await self._pomodoro.pause()
            elif command.command is CommandName.RESUME and engine.paused:
                await self._pomodoro.resume()
            elif command.command is CommandName.STOP_POMODORO and self._in_focus():
                await self._stop_pomodoro()
            elif command.command is CommandName.SKIP_BREAK and engine.can_skip_break:
                with suppress(TaskNotesError):
                    await self._pomodoro.stop()
                engine.skip_break()
            else:
                return
        except TaskNotesError:
            return
        await self._refresh()

    def _in_focus(self) -> bool:
        """Whether the published Mode is `focus`: a Pomodoro and no Meeting breaking in."""
        return self._engine.focusing and self._upcoming(self._clock.now()) is None

    async def _stop_pomodoro(self) -> None:
        """Stop the Pomodoro in TaskNotes and log the time worked on its Task.

        The time worked is what TaskNotes' countdown has used (planned length minus time left),
        read just before stopping, so it leaves out time spent paused. No Break follows.

        Raises:
            TaskNotesError: If TaskNotes cannot be read or will not stop the Pomodoro.
        """
        status, _ = await self._pomodoro.read()
        if status is None:  # already ended elsewhere (in Obsidian); the refresh shows it
            return
        await self._pomodoro.stop()
        worked_s = status.duration_s - status.remaining_s
        self._reconciler.record_stopped(status.task_id, self._clock.now(), worked_s)

    async def _refresh(self) -> bool:
        """Read TaskNotes' Pomodoro status; return whether the State changed."""
        try:
            status, rest = await self._pomodoro.read()
        except TaskNotesError:
            return False
        return self._engine.apply(status, self._clock.now(), rest)

    async def _publish_state(self) -> None:
        now = self._clock.now()
        await self._advance_meetings()
        self._breakin = meeting = self._upcoming(now)
        await self._refresh_tasks()
        agenda, tasks = self._vault.agenda(now.astimezone().date()), self._tasks
        if meeting is not None:
            ref = MeetingRef(
                meeting.title,
                meeting.start.strftime(LOCAL_DATETIME),
                meeting.end.strftime(LOCAL_DATETIME),
            )
            state = self._engine.state(now, meeting=ref, agenda=agenda, tasks=tasks)
        elif self._engine.focusing:
            state = self._engine.state(now, agenda=agenda, tasks=tasks)
        elif self._after is not None and not self._engine.resting:
            meeting, offer = self._after
            ref = MeetingRef(
                meeting.title,
                meeting.start.strftime(LOCAL_DATETIME),
                meeting.end.strftime(LOCAL_DATETIME),
            )
            state = self._engine.state(
                now, after_meeting=ref, offer=offer, agenda=agenda, tasks=tasks
            )
        else:
            state = self._engine.state(now, agenda=agenda, tasks=tasks)
        await self.client.publish(
            STATE_TOPIC.name, state.to_json(), STATE_TOPIC.qos, retain=STATE_TOPIC.retain
        )

    async def _advance_meetings(self) -> bool:
        """Track the Meeting in progress and, when it ends, close out the Session paused for it.

        A Pomodoro counts as paused for the Meeting when it is paused during the Meeting's window
        (from the Break-in on) and was not already paused when the window opened. At the end only
        that Pomodoro is stopped (TaskNotes records it as interrupted); a Pomodoro running
        normally is left alone, as is everything for a Meeting that was cancelled or declined.

        Returns:
            Whether the State changed.
        """
        now = self._clock.now()
        if (current := self._window(now)) is not None:
            self._track_pause(current)
            return False
        meeting, self._underway = self._underway, None
        if meeting is None:
            return False
        meeting = self._current(meeting)
        task, self._paused_task, self._stale_pause = self._paused_task, None, None
        if meeting is None or now < meeting.end.astimezone():
            return False
        engine = self._engine
        if task is not None and engine.paused and engine.task_id == task:
            try:
                await self._pomodoro.stop()
            except TaskNotesError as error:
                log.warning("could not stop the Pomodoro paused for a Meeting: %s", error)
                self._underway, self._paused_task = meeting, task
                return False
            await self._refresh()
        if engine.focusing:
            return True
        offer = None if task is None else TaskRef(task, PurePosixPath(task).stem)
        self._after = (meeting, offer)
        return True

    def _track_pause(self, meeting: Meeting) -> None:
        if self._underway is None:
            self._stale_pause = self._engine.task_id if self._engine.paused else None
        self._underway = meeting
        if not self._engine.paused:
            self._stale_pause = None
        elif self._engine.task_id != self._stale_pause:
            self._paused_task = self._engine.task_id

    def _window(self, now: datetime) -> Meeting | None:
        """Return the Meeting between the start of its Break-in window and its end, if any."""
        lead = timedelta(minutes=self._config.meeting_lead_minutes)
        for meeting in self._todays_meetings(now):
            if (
                not meeting.skipped
                and meeting.start.astimezone() - lead <= now < meeting.end.astimezone()
            ):
                return meeting
        return None

    def _current(self, meeting: Meeting) -> Meeting | None:
        """Return the freshly read copy of a Meeting, or None if it is gone or skipped."""
        key = (meeting.title, meeting.start)
        meetings = self._todays_meetings(self._clock.now())
        return next((m for m in meetings if (m.title, m.start) == key and not m.skipped), None)

    def _upcoming(self, now: datetime) -> Meeting | None:
        """Return the Meeting in its Break-in window: within the lead time before it starts.

        Cancelled, declined and dismissed ("Not now") Meetings never qualify.
        """
        lead = timedelta(minutes=self._config.meeting_lead_minutes)
        for meeting in self._todays_meetings(now):
            start = meeting.start.astimezone()
            if (
                not meeting.skipped
                and start - lead <= now < start
                and (meeting.title, meeting.start) not in self._dismissed
            ):
                return meeting
        return None

    def _todays_meetings(self, now: datetime) -> list[Meeting]:
        """Today's Meetings, re-read from the vault at most once per poll interval."""
        today = now.astimezone().date()
        cached = self._meetings
        if cached is None or cached[1] != today or now - cached[0] >= self._poll_interval:
            cached = (now, today, self._vault.meetings(today))
            self._meetings = cached
        return cached[2]

    async def _refresh_tasks(self) -> None:
        """Re-query today's Tasks; on failure keep the previous list and log the reason."""
        if self._tasknotes is None:
            return
        try:
            self._tasks = await self._tasknotes.today_tasks(self._clock.now().astimezone().date())
        except TaskNotesError as error:
            log.warning("keeping the previous Task list: %s", error)
