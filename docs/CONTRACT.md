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
the Link from these topics (see [Display rules](#display-rules)); the Link is never sent on the
wire.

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
| `agenda` | list | Today's agenda, in every Mode: `{kind: meeting or timeblock, title, start, end}`, `HH:MM` |
| `tasks` | list of `{id, title}` | Today's startable Tasks, in every Mode |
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
| `stop_pomodoro` | forbidden | End the Pomodoro early, log the time worked on its Task and return to `idle` with no Break; honored only in `focus` (running or paused) |

Pause, Resume, `start_pomodoro` and `stop_pomodoro` are only sent while the Link is `live` (see
[Display rules](#indicator-and-controls)). The Bridge ignores a Command that does not fit the
current Mode and republishes the State.

`skip_break` and `stop_pomodoro` were added after v1 shipped; they are additive, so older Bridges
simply ignore them. The display shows its Skip break button only while the State has
`skip_break_allowed`. On `stop_pomodoro` the Bridge stops the TaskNotes Session (recorded as
interrupted) and appends a `heads-down:` time entry for the time worked, pauses excluded, unless
it is under a minute (see DESIGN.md and ADR 0005).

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
first State of a countdown and keeps it across a pause and resume (see
[When Finished is sent](#when-finished-is-sent)). A display that first sees a countdown after a
pause has no earlier start to remember and derives one from what that State says; the Bridge's
overlap check tolerates that.

## Display rules

What every display does with the topics above. Each display implements these itself (the board in
`display/ui.yaml`, the desktop app in `heads_down_desk.display`); this section is what keeps them in
step. Times are the display's own clock; the rules are re-evaluated at least once a second.

### The Link

Three inputs:

- **broker up**: the display's own broker connection. Down at start.
- **Bridge online**: the retained `focus/desk/bridge`. `offline` makes it false; `online`, or no
  status at all (nothing retained, or an empty payload), makes it true.
- **last heard**: when the Bridge was last heard from. None at start.

```text
link = offline  if not broker up, or not Bridge online, or last heard is None
       stale    if now - last heard > staleness timeout   (strictly greater)
       live     otherwise
```

- A **heartbeat** is heard at its arrival.
- A **State** is heard at its own `sent_at` (or now, if `sent_at` is in the future), never at its
  arrival. The Bridge republishes the State with a fresh `sent_at` every heartbeat, so a live
  Bridge keeps this within the timeout. A State that is older than the timeout when it arrives
  therefore never makes the Link live: this covers the retained State the broker resends on every
  (re)subscribe and the QoS 1 States held for a persistent session, which may come from a Bridge
  that has since died without its will reaching the broker yet (after the display slept, for
  example). Such a State is still taken in, so a countdown it carries can keep running; it just
  is not a sign of life. The display's and the Bridge's clocks must agree within the timeout,
  which the Bridge already assumes for a Command's `sent_at`.
- Last heard only moves forward: an older `sent_at` never replaces a later sign of life.
- When the broker connection comes back, and when the Bridge status goes from `offline` to
  `online`, last heard is reset to None: the Link stays `offline` until a new sign of life.
- The display reconnects to the broker by itself after the connection is lost or refused.

### Fresh State and the disconnected fallback

A State is **fresh** if the Link was `live` when it was taken in and has stayed `live` since. Any
moment the Link is not `live` makes the current State not fresh.

```text
counting = the State's timer is running and ends_at > now
expired  = the State's timer is running and ends_at <= now
shown    = counting or (link is live and (fresh or not expired))
```

When the State is not shown, or there is no State yet, the display shows the `disconnected` Mode: a
clock with the date and a banner. Otherwise it shows the State's Mode. So:

- A running countdown keeps its Page through a Link loss, including `meeting-soon` with a running
  Pomodoro, until it ends; then the display falls back to `disconnected`.
- A paused timer is not counting: a paused Pomodoro gives way to `disconnected` when the Link is
  lost.
- After the Link recovers, a State from before the loss whose countdown has run out is not shown
  until a fresh State arrives, so a finished Pomodoro never sits at 0:00. A countdown that runs
  out while the Link stays `live` shows 0:00 until the Bridge's next State.

### Indicator and controls

- Whenever the Link is not `live`, every Page carries a corner indicator: "Bridge not responding"
  for `stale`, "Bridge offline" for `offline`. The `disconnected` banner says the same.
- `pause`, `resume`, `start_pomodoro` and `stop_pomodoro` are sent only while the Link is `live`;
  their controls (Pause, Resume, "Pause for meeting", "Yes, start", Task rows, holding Pause to
  stop) are disabled or hidden otherwise. A display may send `dismiss`, `skip_break` and `not_now`
  whenever it is connected: they cannot make the display and TaskNotes disagree, and the Bridge
  ignores one that no longer fits. (The board drops all of them while the Link is not `live`; both
  are within this rule.)
- "Pause for meeting" is shown only while the `meeting-soon` timer is running and the Link is
  `live`. Skip break is shown only while `skip_break_allowed`. On `after-meeting`, the offer and
  "Yes, start" are shown only when the State has a `task`.

### Pages

The display changes Page only when the Mode it shows changes, so a Page chosen within `idle` (or
`disconnected`) stays put across State updates. `idle` opens on its agenda Page.

### When Finished is sent

A display sends Finished when, while the Link is not `live`, the State's running timer has
`ends_at <= now`, at most once per countdown (once per `ends_at`). `ended_at` is `ends_at`, not the
moment it was noticed; `task_id` is the State's Task for a Pomodoro and null for a Break.

`started_at` is remembered per countdown. A State with no timer forgets it. A State carries on the
previous State's countdown, and keeps its `started_at`, when its timer has the same `kind`, Task
and `duration_s` and, as of its own `sent_at`, the same time to go (within 2 s, since
`remaining_s` is whole seconds): `remaining_s` for a paused timer, `ends_at - sent_at` for a running
one. That holds across a pause, a resume and a republish, but not for a new countdown of the same
length on the same Task, such as back-to-back Pomodoros with no State in between. Otherwise it is
derived from that State: `ends_at - duration_s` for a running timer,
`now - (duration_s - remaining_s)` for a paused one.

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
- **`agenda` and `tasks` in every Mode.** The Bridge sends today's agenda and Tasks in every
  State, not only in `idle`, so a display looking away from a focus or Break timer can show the
  idle Pages. This is additive, so `v` stays 1. A display should still cope with empty lists
  outside `idle` (an older Bridge sends them only there), for instance by keeping the last ones it
  had. The next Task in a Break is `task`, not the first entry of `tasks`.
- **`after-meeting` has a dismiss Command.** The Bridge stops the paused Session when the Meeting
  ends, so the user may not want to resume that Task. Without `dismiss` the only exit would be to
  start something, which is wrong when the user is done working. Starting a Pomodoro on the offered
  Task (or any other) also leaves `after-meeting`, so `dismiss` is for walking away.
