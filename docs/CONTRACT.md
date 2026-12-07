# Bridge contract v1

The only interface between the display and the Bridge. The schemas are implemented and validated
in `src/heads_down/contract.py`; this document is the reference for the wire format. Terms are in
[GLOSSARY.md](../GLOSSARY.md).

## Topics

| Topic | Direction | QoS | Retained | Payload |
|---|---|---|---|---|
| `focus/desk/state` | Bridge to display | 1 | yes | State |
| `focus/desk/command` | display to Bridge | 1 | no | Command |
| `focus/desk/finished` | display to Bridge | 1 | no | Finished |
| `focus/desk/bridge` | Bridge to display | 1 | yes | `online` or `offline` (plain text) |
| `focus/desk/heartbeat` | Bridge to display | 0 | no | any (the arrival is the signal) |

- **Retained State** means a display that connects or reconnects renders the latest State at once.
- **`focus/desk/bridge`** is published `online` (retained) when the Bridge connects. Its MQTT last
  will is `offline` (retained, QoS 1), so an unclean exit flips the Link to `offline`.
- **The display's session is persistent** (a stable client id, clean session off) and it publishes
  Finished at QoS 1, so a message sent while the Bridge is away is delivered when the Bridge
  returns. The Bridge also keeps a persistent session and subscribes to Command and Finished at
  QoS 1.
- **Commands are not retained**, so a stale tap is never replayed to a restarted Bridge.
- Transport is TLS with a configured CA file.

## Link timing defaults

| Setting | Default | Meaning |
|---|---|---|
| keepalive | 15 s | MQTT keepalive for both clients |
| heartbeat | 10 s | The Bridge publishes to `focus/desk/heartbeat` this often |
| staleness timeout | 30 s | The Link is `stale` when no State or heartbeat arrived in this time |

All three are configurable; the constants in `contract.py` are the defaults. The display derives
the Link from these topics (see Link in the glossary); the Link is never sent on the wire.

## Conventions

- Every payload is a JSON object with `"v": 1`. Anything else is rejected. Unknown fields are
  ignored, so additive changes (new optional fields, new Commands the Bridge understands) need no
  version bump; a breaking change bumps `v` and gets an ADR.
- Timestamps that mean an instant are UTC, `YYYY-MM-DDTHH:MM:SSZ`. A timestamp without an offset
  is rejected. Wall-clock fields (Meeting `start`/`end`, agenda `HH:MM`) are local time with no
  zone, as in the vault.
- Strings are non-empty. Durations are whole seconds.

## State

| Field | Type | Notes |
|---|---|---|
| `v` | 1 | |
| `mode` | string | `focus`, `break`, `idle`, `meeting-soon`, `after-meeting`, `disconnected` |
| `sent_at` | UTC timestamp | When the Bridge built the State |
| `timer` | Timer or null | See below |
| `task` | `{id, title}` or null | `id` is the TaskNotes task path |
| `meeting` | `{title, start, end}` or null | Local `YYYY-MM-DDTHH:MM`; `end` is always present (the Bridge fills in its default) |
| `agenda` | list | `{kind: meeting or timeblock, title, start, end}`, `HH:MM` |
| `tasks` | list of `{id, title}` | Startable Tasks for the idle Page |
| `skip_break_allowed` | boolean, optional | True only in `break`, when the Bridge would honor `skip_break`; absent means false |

**Timer** is `{kind, status, duration_s, ends_at, remaining_s}`:

- `kind` is `pomodoro` or `break`; `status` is `running` or `paused`.
- A **running** timer has `ends_at` and no `remaining_s`. The display counts down locally.
- A **paused** timer has `remaining_s` and no `ends_at`, and `remaining_s` is at most
  `duration_s`. Nothing ticks, so no per-second messages are needed.

Mode rules, enforced when constructing and when parsing:

| Mode | `timer` | `task` | `meeting` |
|---|---|---|---|
| `focus` | required, a Pomodoro, running or paused | required | |
| `break` | required, a Break | the next Task, optional | |
| `idle` | absent | | |
| `meeting-soon` | optional (the Pomodoro still counting down or paused) | | required |
| `after-meeting` | absent | the Task on offer, optional | required |
| `disconnected` | absent | | |

The Bridge does not normally publish `disconnected`; the display enters it itself when the Link is
not `live`. It is in the schema so the display can reuse the same types.

## Command

`{v, command, sent_at, task_id?}`.

| Command | `task_id` | Effect |
|---|---|---|
| `pause` | forbidden | Pause the running Pomodoro |
| `resume` | forbidden | Resume the paused Pomodoro |
| `start_pomodoro` | required | Start a Pomodoro on that Task |
| `dismiss` | forbidden | Leave `after-meeting` and return to `idle` |
| `skip_break` | forbidden | End the Break early and return to `idle`; honored only when the Bridge's `allow_skip_break` option is on |
| `not_now` | forbidden | Dismiss the Break-in: leave `meeting-soon` for that Meeting and leave the Pomodoro as it is |

Pause, Resume and `start_pomodoro` are only sent while the Link is `live`. The Bridge ignores a
Command that does not fit the current Mode and republishes the State.

`skip_break` was added after v1 shipped; it is additive, so older Bridges simply ignore it. The
display shows its Skip break button only while the State has `skip_break_allowed`.

## Finished

`{v, kind, started_at, ended_at, task_id}`, with `task_id` null for a Break. Sent by the display
when a countdown ran out while the Link was not `live`. The Bridge records it itself if TaskNotes
has no Session for that interval, as a marked time entry on the Task note (see DESIGN.md). A Break
is acknowledged and ignored. The message needs no change: the Task and the interval identify it.

One Pomodoro is recorded once, even when two displays both report it. Their `started_at` values can
differ slightly, so the Bridge treats a time entry it wrote on the same Task note that overlaps the
interval as covering it, just as it treats an overlapping TaskNotes Session. Two Pomodoros on one
Task that do not overlap (one may start the moment the other ends) are both recorded.

`started_at` is when the countdown really began, not `ends_at` minus `duration_s`: pausing and
resuming moves `ends_at`. The State carries no start time, so the display remembers it from the
first State of a countdown (the same kind, Task and `duration_s` keeps it across a pause and
resume). A display that first sees a countdown after a pause has no earlier start to remember and
derives one from what that State says; the Bridge's overlap check tolerates that.

## Decisions

- **`meeting-soon` window and `not_now`.** The Mode lasts from the lead time (default 5 minutes,
  `meeting_lead_minutes`) until the Meeting starts; it carries the live Pomodoro timer and Task if
  there is one, and never pauses it by itself. `pause` pauses it and the Mode stays `meeting-soon`
  with a paused timer. `not_now` hides the Break-in for that Meeting only (a later Meeting still
  breaks in). It is additive, so `v` stays 1; a Bridge without it ignores the Command.
- **State while a Pomodoro is paused.** The Mode stays `focus` and the timer is `paused` with
  `remaining_s` and no `ends_at`. A new Mode would duplicate a Page for no gain, and a paused
  Pomodoro is still the user's one thing. A Meeting that begins while a Pomodoro runs shows
  `meeting-soon` with the live timer carried along; a tap sends `pause`, after which the timer is
  `paused` in the same Mode.
- **`after-meeting` has a dismiss Command.** The Bridge stops the paused Session when the Meeting
  ends, so the user may not want to resume that Task. Without `dismiss` the only exit would be to
  start something, which is wrong when the user is done working. Starting a Pomodoro on the offered
  Task (or any other) also leaves `after-meeting`, so `dismiss` is for walking away.
