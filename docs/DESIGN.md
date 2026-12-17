# heads-down design

The design record: the problem, the decisions made and the reasons for them. What is done and
what comes next is tracked in [ROADMAP.md](ROADMAP.md). Terms are defined in
[GLOSSARY.md](../GLOSSARY.md); individual decisions are in [docs/adr](adr/). The full list of user
stories and the testing plan are in [issue #1](https://github.com/dcode/heads-down/issues/1).

## Problem Statement

Deep work gets broken by the tools meant to support it. A phone, a browser tab or a menu-bar timer
shows everything at once: notifications, other tasks, the whole calendar. Meanwhile the one thing
that should interrupt a Pomodoro, a meeting about to start, is easy to miss while focused.

The notes already live in an Obsidian vault with TaskNotes, so the vault should stay the single
source of truth, and a display should be a view onto it rather than a second system to keep in
sync.

## Solution

A small desk touchscreen that shows exactly one thing at a time, driven by a Python **Bridge** that
reads the vault and publishes one **State** over MQTT. During a Pomodoro the display shows only the
timer and the current Task. A Meeting breaks in shortly before it starts (5 minutes by default), and
a tap decides whether to pause. When idle it shows the day's agenda, a task list and a Music
Assistant player. The display counts down locally, sends **Commands** back when tapped, and keeps
working, within limits, when the Bridge is gone.

## User Stories

The full numbered list (focus, meetings, idle and agenda, resilience, operating it, contributors)
is in [issue #1](https://github.com/dcode/heads-down/issues/1).

## Implementation Decisions

### Overall shape

```text
Obsidian vault ──▶ Bridge ──MQTT──▶ display (ESP32-P4, 1024 × 600)
  TaskNotes API       │  state            │
  meeting notes       ◀─────────────────  │ command
  daily notes                             └─▶ Music Assistant (directly)
```

- **The vault is the source of truth.** The Bridge reads it and publishes one State; the display
  renders it ([ADR 0003](adr/0003-vault-is-source-of-truth-bridge-publishes-state.md)). Music is the
  deliberate exception: the display talks to Music Assistant directly, so audio and the clock keep
  working without the Bridge.
- **Modes and Pages.** The Bridge decides the Mode (`focus`, `break`, `idle`, `meeting-soon`,
  `after-meeting`, `disconnected`). A Mode owns one or more Pages; `idle` has three and
  `disconnected` has two.
- **Bridge modules.** Config (TOML, secrets in the keychain), an MQTT client (TLS with a configured
  CA file, retained status and last will), a TaskNotes client (Pomodoro control, task queries,
  signed webhooks), a vault reader (Meetings and Time blocks), a pure Mode engine and a reconciler.
- **The Bridge runs on the vault's host.** The TaskNotes HTTP API exposes neither daily notes nor
  Time blocks, so the Bridge reads those from disk and talks to TaskNotes over localhost.
- **Display firmware.** ESPHome with LVGL on a Waveshare ESP32-P4 7" board, with one shared UI file
  for the board and a desktop simulator
  ([ADR 0002](adr/0002-esphome-lvgl-over-openhasp.md)). Audio goes out through an I2S DAC.

### The contract

The State, Command and finished messages, their topics, QoS and retained rules and the Link timing
defaults are specified in [CONTRACT.md](CONTRACT.md) and implemented in
`src/heads_down/contract.py` with the standard library only (frozen dataclasses and hand-written
validation, so no parsing library is added). A paused Pomodoro stays in the `focus` Mode with a
paused timer, and `after-meeting` has a `dismiss` Command; the reasons are in CONTRACT.md.

### Display transport in the simulator

ESPHome's `host` platform does not support the `mqtt` component (checked against 2026.11.2:
validation fails with "only available on bk72xx, esp32, esp8266, ln882x, rtl87xx"). The board
uses MQTT, so the simulator uses the closest workable alternative: `http_request`, which does
compile and run on `host`. `ui.yaml` is transport-agnostic. It hands every State JSON document to
the script `apply_state` and sends every Command through a script `transmit_command` that the
including config defines. `sim.yaml` polls `GET /state` every 500 ms and posts to `POST /command`
on a fake Bridge (`python -m heads_down.sim_bridge`, `src/heads_down/sim_bridge.py`), carrying the
contract's exact JSON. `device.yaml` will wire the same two hooks to MQTT. A real Bridge can drive
the simulator through the fake broker described at the end of this document.

For displays that speak MQTT, the fake Bridge also runs as an MQTT client (`--mqtt`, connecting to
the fake broker by default). It publishes like the real Bridge (retained `online` with an `offline`
last will, the retained State on change and with every heartbeat) and checks once a second for a
changed State or a console change, so a forced Mode or an expired countdown goes out promptly.
Its `link offline` publishes the retained `offline` status and `link silent` stops the State and
heartbeats, which is what a display sees when the Bridge's status says so or it falls quiet. It
applies Commands without the real Bridge's staleness check, as over HTTP. The simulator keeps
reading the same State through the fake broker's HTTP side.

The simulator maps the poll onto the Link as follows: a 200 answer is a State and a heartbeat
(`live`), 503 stands for the retained status topic saying `offline`, 204 is silence (no State or
heartbeat, so `stale` after the 30 s timeout) and a failed request is the display's own broker
connection being down. `ui.yaml` derives the Link, the corner indicator, the disconnected fallback
and the Finished message from three reports (`link_broker`, `link_bridge_status`, `link_heard`) and
sends Finished through `transmit_finished`, so `device.yaml` only has to wire MQTT to those hooks.

### Behavior

- **Break-in** happens a configurable time before a Meeting and never pauses a Pomodoro by itself.
  Cancelled and declined Meetings do not trigger it. A Meeting with no `end` lasts a configurable
  30 minutes.
- **After a Meeting** the Bridge stops the paused Session, which TaskNotes records as
  `interrupted`, then offers a new Pomodoro on the same Task.
- **Countdowns** use an `ends_at` timestamp, so the display needs no per-second messages.
- **The Link** (`live`, `stale`, `offline`) is derived from a retained status topic with a last
  will, the display's own broker connection and a heartbeat timeout. Recommended defaults: keepalive
  15 s, heartbeat 10 s, staleness timeout 30 s.
- **A Link loss never interrupts a running Pomodoro or Break.** A corner indicator shows the Link.
  Pause, Resume and starting a Pomodoro are disabled until it is `live`, so the display and
  TaskNotes timers cannot diverge. When the countdown ends the display falls back to `disconnected`.
- **Display recovery.** When the Link returns to `live`, a State from before the loss whose
  running countdown has already run out is not shown (the display stays on `disconnected`) until a
  fresh State arrives, so a finished Pomodoro never sits at 0:00. Over MQTT a State is a sign of
  life as of its own `sent_at`, so the retained State resent on reconnect never makes a dead
  Bridge look live (see "Desktop app" and CONTRACT.md). The display also remembers when a
  countdown first started, as the interval start for its Finished message, because `ends_at`
  moves on a pause and resume.
- **Finished while offline.** The display publishes a "finished" message (QoS 1, persistent
  session). TaskNotes has no completion endpoint, so it cannot be given a Session. On a Pomodoro's
  "finished" message the Bridge (`reconcile.py`) lists TaskNotes' Sessions for the interval's
  day(s) (`GET /api/pomodoro/sessions?date=`). A Session on the same Task that overlaps the
  interval means it is covered and the message is ignored. Otherwise the Bridge appends a time
  entry `{startTime, endTime, description}` (UTC, millisecond ISO) to the Task note's
  `timeEntries` frontmatter, the list TaskNotes reads for tracked time. A round-trip YAML edit
  (`ruamel.yaml`) keeps formatting, comments and the body, and the file is replaced atomically.
  The entry's description starts with `heads-down:`, and any such entry on the note that overlaps
  the interval counts as covering it, so nothing is written twice: not on redelivery, not across
  Bridge restarts, and not when two displays report one Pomodoro with start times a little apart
  (each display remembers the start from the first State it saw). Matching the exact start alone
  would record that Pomodoro twice. Entries written by hand or by TaskNotes do not count: only the
  Session check speaks for TaskNotes, and a hand-written entry may track other work.
  If TaskNotes cannot be asked, the interval is kept and retried on each poll (kept in memory
  only; a crash before it settles loses it). Breaks, and notes that are missing, outside the
  vault or without a frontmatter mapping, are logged and dropped.
- **Break** starts when a signed `pomodoro.completed` webhook arrives. The Bridge counts the Break
  down itself (`break_minutes`, default 5) unless TaskNotes reports a break session, whose time left
  it adopts. The Break ends when it runs out or a Pomodoro starts, and the next Task shown is the
  first of today's Tasks other than the one just worked on. `skip_break` is honored only when
  `allow_skip_break` is on (default off), and the State's `skip_break_allowed` tells the display
  whether to show the button.
- **Stopping a Pomodoro early** (`stop_pomodoro`, honored only in `focus`, running or paused):
  the Bridge reads `/api/pomodoro/status`, calls `POST /api/pomodoro/stop` (TaskNotes records the
  Session as `interrupted`) and appends a `heads-down: Pomodoro stopped early` entry to the Task
  note's `timeEntries` through `reconcile.py`, then publishes `idle`. The time worked is the
  planned length minus the time left in that status, so pauses are left out; the entry ends at
  the stop and is that long, and under a minute is not logged. No Break follows: only a
  `pomodoro.completed` webhook starts one. If TaskNotes cannot be read or will not stop, nothing is
  logged and the State is republished; if the status already shows no Pomodoro (stopped in
  Obsidian), nothing is stopped or logged. Stopping logs the time rather than discarding it
  because the work happened ([ADR 0005](adr/0005-stop-pomodoro-logs-the-time-worked.md)).
- **Pause and resume** are not webhook events in TaskNotes, so the Bridge sends them itself and
  polls Pomodoro status every few seconds.

### Tooling and code style

- Python 3.14+, uv for environments, hatchling build with the version read from `__version__`.
- Async for all I/O, Google-style docstrings, strict annotations throughout (`X | None`, never
  `Optional`; built-in generics such as `list[]`).
- ruff (lint and format, line length 100, including the `S` security and `PT` pytest rules), ty
  (type check, warnings are errors), rumdl (Markdown), taplo (TOML), all through pre-commit.
  Settings live in `pyproject.toml`, except taplo's, which live in `.taplo.toml`.
- pytest with branch coverage held at 100%. hatch scripts: `hatch test`, `hatch fmt`, `hatch run
  types`, `hatch run hooks`, `hatch run check`, `hatch build`.
- American English everywhere. Conventional-commit messages.
- GitHub Actions: pre-commit job, test job on Linux and macOS, build job that installs the wheel
  into a clean environment. A `v*` tag publishes a GitHub release (not to PyPI) after checking that
  the tag matches `__version__`. Dependabot runs weekly for Actions and Python.

### Dependencies

Bridge runtime dependencies stay minimal and pure Python, with `ruamel.yaml` as the one accepted
exception ([ADR 0001](adr/0001-keep-bridge-dependencies-lean.md)). The desktop app's
dependencies (`nicegui[native]`) belong to its own package and never reach the Bridge
([ADR 0004](adr/0004-nicegui-desktop-app-as-a-separate-package.md)). Added to the Bridge so far:

- **`aiomqtt`** (with `paho-mqtt` under it) is the MQTT client. Both are pure Python, and aiomqtt
  gives an async API that fits the Bridge's event loop. TLS uses an explicit CA file through
  `ssl.create_default_context(cafile=...)`, so the broker's certificate and host name are verified
  against that CA only. The session is persistent (`clean_session=False`, stable client id) and
  the `offline` last will is set at construction. Only `bridge.py`'s small `MqttClient` protocol
  touches it, through `mqtt.py`, so tests use the harness broker instead.
- **`keyring`** reads the MQTT password and the TaskNotes token from the OS keychain (service
  `heads-down`, entries `mqtt-password` and `tasknotes-token`). Its dependencies are pure Python
  (`jaraco.*`, `more-itertools`) and it uses the macOS Keychain through its own bindings, not a
  compiled extension in this project. Config code only sees a `SecretsProvider` protocol.
- **`httpx`** is the async HTTP client for the TaskNotes API (`src/heads_down/tasknotes.py`). It is
  pure Python (with `httpcore`, `h11`, `anyio`), async like the rest of the Bridge, and its mock
  transport lets tests exercise the adapter with no network. Everything else goes through the small
  `TaskNotesApi` protocol, so Bridge tests use the harness fake instead.

### Configuration

The Bridge reads a TOML file (stdlib `tomllib`) from `--config`, defaulting to
`$XDG_CONFIG_HOME/heads-down/config.toml` or `~/.config/heads-down/config.toml`. It lives outside
the repository; `config.toml` is git-ignored and `config.example.toml` holds placeholders. Secrets
are never in the file. A missing setting or keychain entry stops the Bridge with a message that
names it (never its value) and exit code 2. Sections: `[mqtt]` (host, username, `ca_file`,
optional port, client id and keepalive), `[tasknotes]` (url), `[vault]` (path), optional `[bridge]`
(`heartbeat_s`, `poll_s`, `webhook_port`, `meeting_lead_minutes`).

### Bridge skeleton

`Bridge` takes a config, a client factory and a clock. It connects, publishes `online` (retained)
on `focus/desk/bridge` with the `offline` will registered, subscribes to Command and Finished at
QoS 1, publishes an `idle` State, then every `heartbeat_s` publishes a heartbeat and a fresh `idle`
State so `sent_at` shows the Bridge is alive. Each State build asks TaskNotes for open, unarchived
Tasks whose due or scheduled date is today (local date), using the task query endpoint, and lists
them in `tasks`; if TaskNotes fails, the previous list stays and a warning is logged. A clean stop
publishes `offline` itself, because a
clean disconnect discards the will. Later tickets replace the fixed `idle` State with the Mode
engine's output. ESPHome runs through `uvx` for
the simulator and is never a project dependency.

### Focus

`modes.py` holds a pure `ModeEngine` that turns TaskNotes' Pomodoro status into `idle` or `focus`
State. `pomodoro.py` wraps the TaskNotes calls (start, pause, resume, status, webhook
registration). A Command that fits the Mode is sent to TaskNotes and the status is read back, so
TaskNotes stays the one source of truth. Commands older than the staleness timeout (queued while the
display's Link was not live) and Commands that do not fit the Mode are ignored and the State is
republished. Every `poll_s` the Bridge reads the status, which catches pauses made in Obsidian.
`webhook.py` is a stdlib loopback HTTP listener; `Bridge.handle_webhook` verifies the HMAC-SHA256 of
the raw body against a per-run random secret that the Bridge registers with TaskNotes (replacing an
earlier registration of the same URL, retried each poll until TaskNotes answers) and answers 401
for a missing or wrong signature.

### The board (#15)

- **`device.yaml` is thin.** It supplies the hardware (MIPI DSI panel, GT911 touch, the C6 for
  Wi-Fi, SNTP for the clock) and maps MQTT onto the hooks `ui.yaml` already defines for the
  simulator: `apply_state`, `link_broker`, `link_bridge_status`, `link_heard`,
  `transmit_command` and `transmit_finished`. All UI logic stays in `ui.yaml`.
- **A State is heard at its own `sent_at`.** `device.yaml` calls `link_heard` for a State only
  when its `sent_at` is within the staleness timeout, so the retained State the broker resends on
  reconnect can't make the Link live (CONTRACT.md, "The Link"). Heartbeats are heard on arrival.
- **Not a Home Assistant device.** MQTT discovery, the status topic, birth and will messages and
  the log topic are all off, so the board publishes only the contract's topics. Its client id is
  `heads-down-board`, with a persistent session.
- **The Page is chosen again a second after boot.** On the board, `lvgl.page.show` called while
  setup is still running is lost, so `ui.yaml`'s `on_boot` resets the shown Page and picks it
  again once setup has settled. The simulator's slower start had hidden this.
- **No global named `link`.** It clashes with POSIX `link()` in the ESP-IDF build; the Link's
  global is `link_status`.
- **Timer cues.** `ui.yaml` decides when (a Pomodoro starting, any countdown reaching zero) and
  calls the including config's `play_cue`; the board plays an RTTTL tune through the ES8311 and
  its amplifier, and the simulator only logs it. A countdown that began or ended more than a few
  seconds ago (after a reboot or reconnect) plays nothing, and one stopped early plays nothing
  because its timer just disappears. The desktop app has no sounds yet.
- **The amplifier is on only during a cue.** Starting I2S for each tune made the speaker pop
  once per sound, and keeping I2S running did not help (`rtttl` stops the speaker at the end of
  every tune). Each tune opens on a short rest and `play_cue` switches the amplifier on partway
  through it, so the start happens while the amplifier is off.
- **Looking away (#31).** A swipe up that starts on a 40 px strip along the bottom edge of the
  focus or Break Page (a handle marks it) shows the idle agenda Page; the countdown keeps running
  and nothing is sent. LVGL's own gestures have no start zone, so the strip records where the
  press began and judges the release itself (at least 60 px up, more up than sideways), which
  also works for a slow drag; starting on the strip keeps it apart from the idle Pages' sideways
  swipes. A chip on the top layer shows the countdown, updated every second, and returns to the
  timer when tapped. Any Mode change returns to its Page by itself, since the Page is chosen only
  on a Mode change. Task rows are made unclickable while looking away.
- **Today's agenda and Tasks in every State.** The Bridge and the fake Bridge put `agenda` and
  `tasks` in every State they publish, not only in `idle`, so looking away from a timer shows the
  real day on the board and in the desktop app alike. Fixing it at the source beats each display
  remembering the last idle lists: a display that starts mid-Pomodoro has never seen an idle
  State, and the lists stay current (a Task added during a Pomodoro shows up). The Bridge
  therefore reads the vault agenda and queries TaskNotes for every State, as it already did when
  idle. It is additive to contract v1. Both displays
  still keep the last lists when a focus or Break State comes with empty ones, as the contract
  asks of displays, which only matters with an older Bridge. The cost, accepted: with a current
  Bridge, a list that really empties during a focus or Break (the last Task done, the agenda
  emptied) keeps its old entries until the next idle State; the contract cannot tell an empty
  list from a missing one. A side effect: the board's Break Page "Up next" card, which reads the
  agenda, now shows the next agenda entry with the real Bridge (it was always hidden before); it
  is worked out from the agenda in use, kept or new, on every State. The desktop app's Break card
  and the Bridge's next Task still come from `task`.
- **Holding Pause to stop (#31).** A long press on Pause or Resume opens a pop-up on the top
  layer ("Keep going", "Stop and log"); Stop and log sends `stop_pomodoro`. Pause and Resume act
  on a short click, so letting go after the long press does not also pause. LVGL's long-press time
  defaults to 400 ms; `ui.yaml` sets it to 1 s on every input device at boot, so the board and the
  simulator agree without each naming its touchscreen. The long press is ignored, and Stop and
  log dimmed, unless the Link is live, and a Mode change closes the pop-up. A stopped Pomodoro
  plays no cue: its timer disappears instead of reaching zero.
- **Countdown labels span the ring.** `align_to` places a label once, so the focus and Break
  countdowns are as wide as their ring with centered text, which keeps them centered whatever
  their width.

### Desktop app

A second display in a native window (spec #17), in `desk/` as the workspace package
`heads-down-desk`, built with NiceGUI in native mode
([ADR 0004](adr/0004-nicegui-desktop-app-as-a-separate-package.md)). It uses the Bridge contract
unchanged and depends on the Bridge package, never the other way round.

- **Settings.** `desk.toml` beside the Bridge's config holds an `[mqtt]` table of the Bridge's
  shape, read by the Bridge's own `load_mqtt`, so errors name the setting the same way. The app
  has its own client id (`heads-down-desk`, a persistent session distinct from the Bridge's and
  the board's) and its own keychain entry, `desk-mqtt-password`, because a broker may give each
  client its own user. The MQTT client is the Bridge's `build_client` with no last will, since the
  contract gives displays none.
- **Shape.** `DeskApp` (`app.py`) owns the MQTT client and the clock, both injected. It feeds each
  State to `Display` (`display.py`), the display rules in plain Python, which turns the last State
  and the time into a `Screen` value: which `Page` is up and what it shows. `DeskApp` re-derives
  the Screen every second on the injected clock, so countdowns run locally from `ends_at`, and
  tells its watchers. `ui.py` binds NiceGUI elements to the Screen and holds no rules; each Page
  has a builder that draws it on the 1024 × 600 canvas in the board's coordinates and colors.
  Every Mode has a Page. The placeholder Page that showed a Mode's name before its ticket landed
  is gone: `Display` matches the Modes whose Pages need fields (focus, Break, meeting-soon,
  after-meeting) and shows idle's Pages for anything else, so the match needs no unreachable arm.
- **Buttons take the board's colors.** NiceGUI gives every button Quasar's `primary` color, and
  Quasar's color classes set the text color with `!important`, overriding each button's own
  style: the screenshots (#27) showed blue labels where the board has white or dark ones. Every
  button is built with `color=None`, and a test checks that none carries a Quasar color.
- **Idle Pages.** Idle has three Pages (agenda, Tasks, now playing). Which one is up is the user's
  choice and lives in `Display` with the other display rules: idle begins on the agenda each time
  it is entered, and the chosen Page stays while States arrive, as on the board. The board's
  swipes become the footer links and the Left and Right arrow keys; the Pages do not wrap. The
  agenda follows the board's timeline exactly (at most five entries, entries ending before they
  start skipped, a five-hour window from the earliest entry's hour, or the current hour when
  empty, 104 px per hour) in the machine's local time zone. Now playing is static sample data,
  its play button toggling locally, until the board's Music Assistant work settles playback.
- **Break, meeting-soon and after-meeting** (#22) follow the board's layout with one deliberate
  difference: the Break Page's "UP NEXT" card shows the State's next Task (`task`), as the spec
  asks, where the board shows the next agenda item. The card is hidden when the State has no next
  Task, and Skip break shows only while `skip_break_allowed`. Meeting-soon counts down to the
  Meeting's local start, clamped at `0:00`, and shows a carried Pomodoro as "Pomodoro running:" or
  "Pomodoro paused:" with its time left; "Pause for meeting" (a `pause` Command) appears only for
  a running one, and "Not now" sends `not_now`. After-meeting offers "Yes, start"
  (`start_pomodoro` on the offered Task) only when the State has one, else shows "Nothing
  queued"; "No, show agenda" sends `dismiss`. Its "25 min focus" line is fixed text mirroring the
  board: an after-meeting State has no timer and the contract carries no Pomodoro length, so the
  app cannot know a length set differently in TaskNotes.
- **Looking away and stopping (#32, spec #29).** Both are rules in `Display`, so the UI only
  binds to `Screen` fields. From the focus or Break Page, the handle at the bottom ("Agenda") or
  the Down arrow shows the idle Pages over the running countdown (the board's swipe up). It
  starts on the agenda, the footer and Left/Right move among the three as usual, and
  `Screen.chip` names the timer Page a countdown chip at the top returns to; clicking it, Up or
  Escape returns. The chip adds " paused" for a paused Pomodoro, as on the board. Nothing is
  sent. What covers the Mode's own Page is one `Overlay` value (none, looking away, confirming
  stop), since the two cannot be up together; Escape closes either (`close_overlay`). The keys
  are one table in `ui.py`, `KEYS`. Task rows are disabled while looking away
  (`Screen.start_allowed` is false, and the click handler checks it too, for a click already on
  its way). A Mode change on screen returns to the new Mode's own Page; a State in the same Mode
  keeps the user where they are. On the focus Page, "Hold to stop" sits under Pause/Resume. A
  1 s press on the button opens a confirmation over the whole canvas ("Keep going", the filled
  default, or "Stop and log", which sends `stop_pomodoro`). The hold is timed in the browser:
  pointer down starts a 1 s timer on a wrapper `div`, and pointer up, leave or cancel clears it.
  When it runs out the browser fires a custom `hold` DOM event, which NiceGUI passes to the
  server, so tests fire `hold` through the simulated user. A finished hold swallows the click
  its release would make, for 300 ms, so holding Pause does not also pause. The keyboard
  equivalent is **Shift+S**. It is a deliberate key with a modifier rather than holding a key,
  because macOS's press-and-hold accent menu turns off key repeat for letters, and Escape
  closes the confirmation. It opens only on the focus Page (running or paused, not while
  looking away) while the Link is live. "Stop and log" is disabled once the Link is not live, and
  the confirmation closes by itself when the Mode on screen changes. The confirmation is a
  canvas overlay rather than `ui.dialog`, so it scales with the canvas and the simulated user
  sees whether it is up.
- **Commands** are built with the injected clock's `sent_at` and published with the contract's
  QoS and retain rules. Pause, Resume, `start_pomodoro` and `stop_pomodoro` are disabled on
  screen and dropped by `DeskApp.send` unless the Link is `live`; `dismiss`, `skip_break` and
  `not_now` go out whenever the broker connection is up. The board drops all of them while the
  Link is not `live`. The app follows the spec (story 17), which names only the ones that start
  or stop a timer (`stop_pomodoro` joined them with spec #29): the other
  three cannot make the app and TaskNotes disagree, and the Bridge ignores one that no longer
  fits. Any Command is dropped with a warning while the broker connection is down, since it
  would be stale (older than the staleness timeout) by the time it arrived.
- **The Link** is judged by `Display` from the app's broker connection, the retained Bridge status
  and the last sign of life, by the rules in [CONTRACT.md](CONTRACT.md#display-rules), which
  this ticket (#23) wrote down from the board's UI. With nothing counting down and the Link not
  `live`, the disconnected Page shows a clock, the date and a banner; a corner indicator shows on
  every Page. `DeskApp` reconnects every 5 s after the broker connection is lost or refused, so
  sleep and network changes need no action. The real client (`aiomqtt`) raises `MqttError` when
  the connection drops and can be entered again; the tests use a client that can lose its
  connection and refuse to reconnect (`desk/tests/desk_harness.py`).
- **A State counts as a sign of life at its `sent_at`, not at its arrival.** Over MQTT the broker
  resends the retained State on every reconnect, and a persistent session delivers the States
  held while the app was away. The board's rule (any State arriving marks the Bridge heard and the
  State fresh) would then show a silently dead Bridge's old State as live, with an expired
  countdown at 0:00, for up to the keepalive before its will arrives. Judging by `sent_at` works
  because the Bridge republishes the State every heartbeat with a fresh `sent_at`, needs nothing
  new on the wire, and covers both the retained and the queued States. It was chosen over
  ignoring messages with the MQTT retain flag, which the contract's client protocol does not
  carry, which the board may not see, and which would not cover queued States. It assumes the
  display's and the Bridge's clocks agree within the staleness timeout, as Command `sent_at`
  already does. An old State is still taken in, so its countdown keeps running if it has not
  ended; it just does not make the Link live. After such a reconnect the Link reads `stale`
  ("Bridge not responding"), not `offline`, which is accurate: the broker is reachable and no
  `offline` status has arrived.
- **Finished messages (#24).** `Display` remembers each countdown's real start and says when a
  Finished message is due, by the rules in CONTRACT.md ("When Finished is sent"). A State carries
  on the last countdown only if its time to go, as of its `sent_at`, matches what the last one had
  left (within 2 s): matching kind, Task and length alone kept the first start for back-to-back
  Pomodoros on one Task, so the second reported too long an interval (code review of #17). Both
  times come from the Bridge's clock, so clock skew does not matter. `DeskApp` keeps
  due messages in an outbox and publishes them, oldest first, at QoS 1 as soon as its broker
  connection is up (at once if it is, so the broker holds them for an absent Bridge), dropping
  each only once the publish succeeds. The countdown in progress (the last State with a timer, its
  real start and the `ends_at` already reported) and the outbox are saved in
  `desk-countdown.json` beside `desk.toml` (`SavedCountdown`, `saved.py`), replaced atomically
  whenever they change; a State republished with only a new `sent_at` is not a change, so a
  running Pomodoro is not rewritten every heartbeat. At the next start the countdown is restored
  as a State that is not fresh, with the Link offline: a countdown still running carries on, one
  that ran out while the app was closed is not shown and its Finished message is due at once,
  and one already reported is not reported again. If the app was closed while the Link was live
  and the countdown ended then, the Bridge saw the end itself and the restored countdown still
  reports it; the Bridge's overlap check (a Session or `heads-down:` entry on the Task) absorbs
  it, as it does the board's report when the Link drops right after a countdown ends. A damaged
  or unknown-version file is ignored with a warning.
- **No State yet** shows the disconnected Page, as on the board, with the banner reading "Waiting
  for the Bridge" once the Link is live; the skeleton's separate waiting Page is gone.
- **Page choice follows the Mode on screen**, not the State's Mode: idle and disconnected each
  start on their first Page (agenda, clock) whenever they come on screen, so the idle agenda
  returns after a Link loss. Disconnected has a second Page, now playing, as on the board ("Now
  playing ›" or the arrow keys). A back link is named for the Page it returns to, which `Display`
  gives as `Screen.back_to`: now playing reads "‹ Clock" when reached from the clock and "‹ Tasks"
  from idle. The board labels both "‹ Tasks". Task rows, "Yes, start" and Pause/Resume are
  disabled unless the Link is live, and "Pause for meeting" is hidden; in practice idle and
  after-meeting give way to the disconnected clock as soon as the Link is not live, since nothing
  counts down there.
- **The window.** `heads-down-desk` loads the settings, then runs NiceGUI with its web server on
  `127.0.0.1` and a free port. The window itself runs in a separate process (pywebview) and is
  checked by hand. The port is found by binding port 0 and closing the probe, so another process
  could take it before NiceGUI binds it; that race is accepted. NiceGUI's native mode must know
  the port before it starts (the window process opens that URL), and uvicorn exits the process on
  a failed bind rather than raising, so a retry would mean wrapping `ui.run`; on a single-user
  desktop the window is simply started again.
- **The MQTT client is built on first use.** `aiomqtt.Client` binds itself to the running event
  loop when it is created and fails without one, and there is no loop until NiceGUI starts. So
  `cli.main` hands `DeskApp` a `LazyClient` that builds the real client on its first call, which
  is always in the app's own tasks. Found while taking the screenshots (#27): the command as
  shipped stopped at start.
- **Scaling (#25).** pywebview cannot lock a window's aspect ratio, and snapping the size back on
  every resize event fights the user's drag. So the window takes any size, and the page scales the
  1024 × 600 canvas with a CSS transform to the largest size that fits, centered, with the
  background around it. A transform scales without reflow and keeps clicks on target; `zoom`
  would change layout metrics. A small script sets the scale on load and whenever the viewport
  changes (a `ResizeObserver` as well as `resize`, since WebKit missed one `resize` event in a
  hand check). pywebview sizes the window's frame, title bar included, so a first start asks for
  1024 × 628 to leave a 1024 × 600 page on macOS; the minimum is half the canvas plus the title
  bar.
- **Remembered window (#25).** `DeskWindow` keeps the size and position the window reports and the
  always-on-top choice in `desk-window.json` beside the settings file, written whenever one
  changes, and passes them back as pywebview options at the next start. A damaged file is ignored
  with a warning. Always-on-top is toggled by a pin in the canvas's bottom-left corner, clear of
  the board's layout and of the Link badge (top right); it is only shown in the window, so the
  board's Pages stay the same.

## Testing Decisions

- Automated tests run against in-process fakes. Nothing in the suite contacts a real service.
- The harness in `tests/harness` provides an in-memory MQTT broker (retained messages, last wills,
  persistent sessions), a fake clock, a fake TaskNotes API with stubbed responses, a signed webhook
  sender and a temporary vault. Bridge tests publish and receive messages through it and assert on
  what comes out, never on internals.
- The desktop app's seam is "MQTT in, screen out": State goes in through the same in-memory
  broker, time moves on the fake clock, and NiceGUI's simulated user (no browser or window)
  asserts on what is visible and clickable, while Commands are read back from the broker.
- Branch coverage is held at 100%; a line that cannot be tested is excluded with `# pragma: no
  cover` and a reason.
- What can only be verified by hand is listed in ROADMAP.md under "Confirm against the real thing",
  with the command to run.

## Out of Scope

What this project deliberately does not do, each with the reason.

- **Publishing to PyPI.** Releases are GitHub releases only. If the package is ever published, add a
  trusted-publishing job to the release workflow.

## Further Notes

Findings, probe results and context that explain the decisions above.

- TaskNotes' HTTP API is desktop-only, disabled by default and needs a bearer token. Its docs
  disagree about binding to loopback only, so the design assumes the Bridge and TaskNotes share a
  host.
- Time blocks live under `timeblocks` in the daily note's frontmatter, with `HH:MM` times. Meeting
  notes carry `title`, `date` and local `start`/`end` (`YYYY-MM-DDTHH:MM`).
- The earlier openHASP plan and its page definitions are obsolete.

### Real Bridge with the simulator

`sim_broker` is a minimal MQTT 3.1.1 broker, bridged to the simulator's HTTP. It exists because
ESPHome's `host` platform has no `mqtt` component. It speaks TLS with a generated CA so the Bridge
needs no test-only setting, and it avoids a broker install or a new dependency.

It serves several MQTT clients at once, so a Bridge and a second display (the desktop app, #17)
can share it: routing by topic with `+` and `#`, retained messages on subscribe, last wills, and
per-client-id sessions that keep subscriptions and QoS 1 messages while a clean-session-off client
is away. A new connection with the same client id takes the session over. It serves QoS 2 as
QoS 1 and does not retransmit, which is enough on loopback. Commands and Finished messages posted
by the simulator over HTTP are still held until something subscribes to them, as when the
simulator was its only display. Its view of the Link for the simulator counts only State and
heartbeat messages as hearing from the Bridge.
The simulator's HTTP port is 8766 so it doesn't collide with the Bridge's webhook port.

`--lan` lets the real board on Wi-Fi use the same broker before a real one is set up. MQTT then
listens on every interface (or the `--host` address) while the simulator's HTTP stays on
loopback. The board connects by IP, so the server certificate names this machine's LAN address,
found without any network traffic by "connecting" a UDP socket towards a private address and
reading the source address the route picks (`--lan-ip` overrides it). The certificate also names
the machine's `.local` name and the IP as a DNS name, since some embedded TLS stacks compare an
IP host only against DNS names. When the existing server certificate lacks a needed name it is
issued again from the same CA, so anything that already trusts the CA keeps working, and a LAN
certificate still covers loopback. The broker accepts any password, so LAN mode is opt-in,
loopback stays the default, and the broker prints a warning whenever it listens beyond loopback.

### Documentation site

Zensical builds `docs/site` and a GitHub Actions workflow publishes it to GitHub Pages. User pages
are kept apart from the contributor and agent records in `docs/`. Screenshots come from
`scripts/screenshots.py`, which captures the simulator's own window, so they can be regenerated
after any UI change. CI cannot take them (it needs a macOS window server), so they are committed.

The desktop app's screenshots (`desk-*.png`, #27) are taken differently: the page, not the
window. The script runs the fake broker, the fake Bridge over MQTT and the real app, with
`scripts/desk_page.py` serving the app's page on loopback instead of opening pywebview, and a
headless Chromium (Playwright) at 1024 × 600 captures it. This needs no Screen Recording
permission and draws nothing on screen, and the canvas is the window's whole content at the
default size, so nothing is lost. The fake Bridge is driven through its console (`mode`,
`link`), so every shot comes over MQTT as in real use. Both run in a time zone chosen so local
time reads 11:40, inside the fake Bridge's sample agenda, so the agenda's now line and the clock
look the same whenever the shots are taken. The window frame itself (title bar, pin behavior,
scaling) is still checked by hand. Both scripts are development tools outside the package, the
type check and coverage, as `scripts/screenshots.py` always was.
