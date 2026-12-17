# heads-down

A desk touchscreen that shows one thing at a time, and the Python bridge that decides what that is.
The bridge reads an Obsidian vault and drives the display over MQTT.

## Language

### Desk behavior

**Mode**:
What the desk is doing right now, decided by the bridge: `focus`, `break`, `idle`, `meeting-soon`,
`after-meeting` or `disconnected`. Exactly one Mode is active at a time.
_Avoid_: State (that means the snapshot, see below), screen, view

**Page**:
One LVGL screen on the display. A Mode owns one or more Pages. `idle` has three swipeable Pages
(agenda, tasks, now-playing) and `disconnected` has two (clock, now-playing); every other Mode has
one of its own. While the user looks away, the `focus` and `break` Modes show the idle Pages over
their own.
_Avoid_: Screen, view

**Look away**:
Showing the idle Pages over a running `focus` or `break` countdown, without changing the Mode: a
swipe up from the bottom edge on the board, the handle or the Down arrow in the desktop app. The
countdown keeps running, nothing is sent to the Bridge and Task rows start nothing. The countdown
chip, or any Mode change, returns to the Mode's own Page.
_Avoid_: Minimize, background, peek

**Countdown chip**:
The small button over the idle Pages while the user looks away. It shows the countdown's time
left, followed by "paused" for a paused Pomodoro, with a dot or icon in the Mode's color, and
returns to the countdown's Page when tapped.
_Avoid_: Badge, pill

**Link**:
The display's view of the Bridge: `live`, `stale` or `offline`. It is `offline` when the retained
`focus/desk/bridge` topic says so (the Bridge's last will) or when the display's own broker
connection is down, and `stale` when no State or heartbeat has arrived within the staleness timeout.
A corner indicator shows it whenever it isn't `live`.
_Avoid_: Connection, health

**Disconnected**:
The Mode shown when the Link isn't `live` and no Pomodoro or Break is counting down locally. A
running countdown is never interrupted by a Link loss; it keeps its Page and shows the Link
indicator until it ends, then the display falls back to `disconnected`. Pause, Resume and starting a
Pomodoro are unavailable until the Link is `live`. Its clock Page carries a "bridge offline" banner.
Now-playing keeps working because the display talks to Music Assistant directly, not through the
Bridge.
_Avoid_: Offline, error

**Break-in**:
The takeover of the display by the `meeting-soon` Mode a configurable lead time before a Meeting
(default 5 minutes). Break-in never pauses a Pomodoro by itself; a tap decides. It needs a `live`
Link, so the indicator also tells the user they will not be warned of a Meeting.
_Avoid_: Interrupt, alert, popup

### Work

**Pomodoro**:
A timed work interval on one Task, as the user sees it. It runs, pauses and ends. A Pomodoro is
paused, not stopped, when a Meeting begins.
_Avoid_: Focus session (for the countdown itself, see Timer)

**Session**:
The TaskNotes record of one Pomodoro (`pomodoro.started`, `pomodoro.completed`,
`pomodoro.interrupted`). One Pomodoro maps to exactly one Session.
_Avoid_: Pomodoro (when you mean the record)

**Break**:
The timed rest between Pomodoros. Shown in the `break` Mode.
_Avoid_: Rest, pause (a Pomodoro pauses; a Break does not)

**Timer**:
The countdown of a Pomodoro or a Break, as carried in State (`kind`, `status`, `duration_s`, and
`ends_at` or `remaining_s`). A Pomodoro and a Break each have one; a Mode with no countdown has
none.
_Avoid_: Clock (the `disconnected` Page shows the time of day, not a Timer), stopwatch

**Task**:
A TaskNotes note that can be started as a Pomodoro and appears on the tasks Page.
_Avoid_: Todo, item, ticket

### Agenda

**Meeting**:
A vault note tagged as a meeting, with `title`, `date`, and local `start` and `end`
(`YYYY-MM-DDTHH:MM`) in its frontmatter. It triggers Break-in and the `after-meeting` Mode unless it
is cancelled or declined. A Meeting with no `end` (such as an ad-hoc note) is treated as lasting a
configurable default, 30 minutes.
_Avoid_: Event, appointment, call

**Time block**:
A non-meeting entry on the agenda, stored under `timeblocks` in the day's daily-note frontmatter
with `HH:MM` start and end times. It is shown but never triggers Break-in. Distinct from a Meeting.
_Avoid_: Slot, focus block

### Bridge contract

**State**:
The single JSON snapshot the bridge publishes on `focus/desk/state`. The display renders it and
holds no other authority over what Mode is active.
_Avoid_: Status, payload

**Command**:
A user intent sent from the display to the bridge on `focus/desk/command`, such as pause, resume or
start a Pomodoro on a Task, or dismiss the after-meeting offer.
_Avoid_: Event, action

**Bridge contract**:
The State and Command schemas together; the only interface between the display and the bridge.
_Avoid_: API, protocol

**Bridge**:
The Python service that reads the vault and TaskNotes, decides the Mode, and publishes State.
_Avoid_: Server, backend, daemon
