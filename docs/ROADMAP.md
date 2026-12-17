# Roadmap

Read this first when coming back to the project. The design and the reasons behind it are in
[DESIGN.md](DESIGN.md). Update this file in the same commit as the work it describes.

Last updated: 2026-12-17

## Where things stand

- **Version:** 0.6.0 (timed scheduled Tasks on the agenda; also the first fixes from running
  against a real TaskNotes and vault: the Task query, Task paths, the daily note's location and
  the meeting-soon row). Tag `v0.6.0` on the merged commit on `main`.
  The minor version is bumped when an independent, working feature is completed.
- **State:** the Bridge and the contract are implemented and tested against fakes. The display
  runs in the desktop simulator against a fake Bridge. The desktop app (#17) is feature-complete
  and documented: it shows the focus, Break, meeting-soon, after-meeting and idle Pages, judges
  the Link and reports offline Pomodoros across a restart, in a window that scales and can stay
  on top. First real run (2026-12-17): the Bridge against a real vault and TaskNotes drives the
  desktop app's native window: today's Tasks, start, pause and resume from either side, a
  shortened Pomodoro and the Break all work. Time blocks do not appear yet (see "Confirm against
  the real thing"); nothing has run on the board. The design is in
  [issue #1](https://github.com/dcode/heads-down/issues/1), [DESIGN.md](DESIGN.md), the glossary
  and the ADRs.
- **Tests:** passing, 100% branch coverage. All hooks clean.
- **Next action:** confirm Time blocks and timed scheduled Tasks on the real vault, then #15
  (board config).

## Done

- [x] Project: uv, hatch, ruff, ty, rumdl, taplo, pre-commit, pytest with branch coverage,
      CI on Linux and macOS, tag releases, Dependabot
- [x] Display UI: all eight LVGL pages at 1024 × 600 with sample data
- [x] Desktop simulator and the `python -m heads_down.sim` launcher
- [x] Fake broker (`hatch run sim-broker`) so the real Bridge can drive the simulator
- [x] Fake broker serves several MQTT clients: topic routing, retained messages on subscribe,
      last wills and persistent sessions, so a second display can share it (#18, part of #17)
- [x] Documentation site (Zensical, `docs/site`) with screenshots captured from the simulator
- [x] Glossary, ADRs 0001–0004 and the design spec
- [x] MQTT contract v1 ([CONTRACT.md](CONTRACT.md)) and the Bridge test harness (#3)
- [x] Bridge skeleton: TOML config, keychain secrets, TLS MQTT, online/will, heartbeat (#4)
- [x] Focus: start, pause and resume a Pomodoro, signed webhooks and status polling (#7)
- [x] Idle State lists today's Tasks from TaskNotes (#5)
- [x] Run the Bridge at login: `install-agent`, `uninstall-agent` and `agent-status` for launchd (#12)
- [x] Idle agenda: Meetings and Time blocks read from the vault into State (#6)
- [x] Meeting break-in: `meeting-soon` at the lead time, "Pause for meeting" and `not_now` (#9)
- [x] Reconcile Pomodoros finished while the Bridge was away, as marked time entries (#11)
- [x] Display renders State and sends Commands in the simulator, with a fake Bridge (#13)
- [x] Link indicator, disconnected fallback and the Finished message (#14); the fake Bridge can
      simulate outages
- [x] Break after a completed Pomodoro, with `skip_break` and the `allow_skip_break` option (#8);
      the display's Skip break button is wired, so #13's follow-up on it is done
- [x] An offline Pomodoro reported by two displays is recorded once: an overlapping `heads-down:`
      entry on the Task note covers the interval (#19)
- [x] Fake Bridge over MQTT (`hatch run sim-bridge --mqtt`): drives an MQTT display through the
      fake broker with no vault, with `mode` and `link offline|silent|live` (#26, part of #17)
- [x] Desktop app skeleton (#20, part of #17): the `heads-down-desk` workspace package in `desk/`
      (NiceGUI, ADR 0004) reads `desk.toml` and `desk-mqtt-password`, connects under its own client
      id and shows the focus Page with a local countdown, Pause and Resume. Tests drive it through
      NiceGUI's simulated user with the harness broker and fake clock
- [x] Desktop app idle Pages (#21, part of #17): the agenda with a now line, today's Tasks (click
      one to send `start_pomodoro`) and a sample now-playing Page, switched by footer links or the
      Left and Right arrow keys
- [x] Desktop app window (#25, part of #17): opens with a full 1024 × 600 canvas below the title
      bar, scales the whole canvas to any window size (letterboxed, down to half size), and a pin
      toggles always-on-top. Size, position and always-on-top are kept in `desk-window.json`
      beside `desk.toml`. Driven in a real pywebview window on an Intel Mac (macOS 15): page
      1024 × 600 at the default size; at 512 × 300 the scale is 0.5, nothing scrolls and the
      Pause button's center still hits it; a tall window letterboxes; always-on-top is applied;
      size, position and always-on-top come back at the next start
- [x] Desktop app Break, meeting-soon and after-meeting Pages (#22, part of #17): Break countdown
      with the next Task and Skip break when allowed; meeting-soon countdown, carried Pomodoro,
      "Pause for meeting" and "Not now"; after-meeting "Yes, start" and "No, show agenda"
- [x] Desktop app Link (#23, part of #17): live, stale and offline judged in the app, the corner
      indicator, Pause, Resume and start disabled unless live, the disconnected clock with a
      banner, and reconnecting after a lost broker or sleep. A State is a sign of life as of its
      `sent_at`, so the retained State resent on reconnect never shows a dead Bridge as live. The
      display rules only the board's UI stated are now in CONTRACT.md ("Display rules")
- [x] Desktop app offline Finished messages (#24, part of #17): a countdown that runs out while
      the Link is not live is reported once, with its real start kept across a pause and resume,
      as soon as the broker is reachable. The countdown in progress and unsent messages are kept
      in `desk-countdown.json` beside `desk.toml`, so a restart loses neither and an expired
      countdown is not shown at 0:00 after it
- [x] Desktop app fixes found while taking screenshots (part of #27): `heads-down-desk` stopped
      at start because the aiomqtt client was built before any event loop (now built on first
      use, in NiceGUI's loop), and every button had the theme's blue text instead of the board's
      colors
- [x] Desktop app docs and screenshots (#27, part of #17): a "Desktop app" page on the site
      (install, `desk.toml`, keychain entry, CA file, running against the fake broker or a real
      one, the window), the app in the architecture diagrams, and `hatch run screenshots desk`,
      which captures every Page and two Link-not-live screens from the real app over MQTT in a
      headless browser
- [x] Desktop app code-review fixes (#17): a window file without a position no longer stops the
      app; a Task that left the list before the click landed starts nothing; back-to-back
      Pomodoros on one Task each get their own `started_at` (contract rule tightened); the fake
      broker clears a retained message on an empty retained one; now playing's back link reads
      "‹ Clock" from the clock; tests assert over MQTT instead of internals; duplicated code,
      the unreachable placeholder Page and unclear names cleaned up
- [x] `hatch run` scripts work again: since #20 the default hatch environment failed to build,
      because the `dev` group names `heads-down-desk` and hatch looked for it on PyPI. The
      environment now lists `desk` as a hatch workspace member (needs a hatch with workspace
      support; checked with 1.18.2). CI uses only `uv`, so it never noticed
- [x] Timed scheduled Tasks on the agenda: a Task TaskNotes scheduled at a time today is a Time
      block with the contract's new optional `task_id`, lasting its time estimate or one Pomodoro
      (TaskNotes' work length from its settings in the vault); violet with "· task" in the
      desktop app

## Confirm against the real thing

Behavior that has automated tests but has never run against the real service, data or
environment. Give the exact command to run, and tick each one when it is checked.

- [ ] The display builds and runs on the real Waveshare board (`device.yaml` is not written yet).
- [ ] The Link on the real board: the simulator derives it from an HTTP poll, so the broker loss,
      retained status and heartbeat paths run only once `device.yaml` wires MQTT (#15). Also confirm
      that a Finished message queued at QoS 1 reaches the Bridge after it returns.
- [ ] The simulator against a real Bridge: `host` has no `mqtt` component (see DESIGN.md), so it
      needs an MQTT-to-HTTP relay; the display's own MQTT wiring is untested until `device.yaml`.
- [x] The desktop app's native window opens and shows the focus Page (2026-12-17, with the real
      Bridge and TaskNotes; Pause and Resume from the window and from Obsidian both show on the
      other side): with the fake broker and the
      real Bridge running (see `desk/README.md`), `uv run heads-down-desk --config
      ~/.config/heads-down/desk-sim.toml`, start a Pomodoro in Obsidian, then Pause and Resume
      from the window. Checked so far only headless: the real app (settings, lazily built MQTT
      client, page) against the fake broker and fake Bridge over TLS, rendered in headless
      Chromium by `hatch run screenshots desk`. Until #27 the command failed at start (no event
      loop for aiomqtt), so the native window has not yet opened through `heads-down-desk`.
- [ ] The desktop app's idle Pages look like the board's (compare with
      `docs/site/assets/screenshots/idle-*.png`): with the fake Bridge over MQTT, `mode idle`, then
      check the agenda's slot positions and now line, click a Task, and move between the Pages
      with the footer links and the arrow keys. The tests check content, not pixels. The page
      rendered headless (`desk-idle-*.png`, #27) matches the board's layout; the window is unchecked.
- [ ] The desktop app's window on an Apple Silicon Mac, by hand (so far driven only by script on an
      Intel Mac, with no screenshot): run `uv run heads-down-desk` as above, then check (1) the
      default window shows the whole 1024 × 600 screen with nothing cut off under the title bar;
      (2) dragging a window edge scales the whole screen, keeping its shape, with no scrollbars;
      (3) at the smallest size the countdown is readable and Pause works; (4) the pin in the
      bottom-left corner keeps the window above others and is still on after quitting and
      starting again; (5) the window reopens where it was left and at the same size. The default
      size assumes a 28 px title bar; a different one shows as a sliver of background.
- [ ] The desktop app's Break, meeting-soon and after-meeting Pages look like the board's: with the
      fake broker and `hatch run sim-bridge --mqtt`, run the app and type `mode break`, `mode
      meeting-soon` and `mode after-meeting`, compared with `docs/site/assets/screenshots/`. The
      page rendered headless (`desk-*.png`, #27) matches; the window is unchecked.
- [ ] The desktop app reconnects after the Mac sleeps: with the app connected to the fake broker
      and the Bridge running, sleep the Mac for a minute, wake it, and check that the indicator
      clears within about 20 s (keepalive, then the 5 s retry) without touching the app. Also stop
      the Bridge with `kill -9` and check that "Bridge not responding" then "Bridge offline" show
      while a running Pomodoro keeps counting.
- [ ] The desktop app reports a Pomodoro that ends while the Bridge is down: with the fake broker,
      start a short Pomodoro from the real Bridge, stop the Bridge, quit the app, wait for the
      Pomodoro to end, start the app again (a clock, not 0:00), then start the Bridge and check
      that the Task note gets one `heads-down:` time entry.
- [x] TaskNotes accepts the Task query the Bridge sends (`POST /api/tasks/query` with `YYYY-MM-DD`
      due/scheduled values): start the Bridge against a vault and check the idle `tasks` list.
      The first real run was refused (`Operator 'is' is not valid for property
      'status.isCompleted'`); booleans now use `is-not-checked`, and the fake TaskNotes refuses
      operators the real one does. Tasks are now named by TaskNotes' `path`, not its optional
      frontmatter `id`, which older Tasks lack and `/api/pomodoro/start` does not look up.
      Checked 2026-12-17: the warning is gone and today's Tasks appear on the idle Page.
- [x] TaskNotes' real `/api/pomodoro/status` shape (`isRunning`, `timeRemaining`, `currentSession`
      with `taskPath`, `plannedDuration` in minutes, `type`): checked 2026-12-17. Starting from the
      display updates Obsidian, and a Pomodoro shortened in Obsidian shortens the display's
      countdown.
- [ ] `/api/webhooks` registration and the signature over the raw body: with the Bridge running,
      check that its log shows no webhook registration failure and that TaskNotes' webhook
      settings list `http://127.0.0.1:8765/webhook` with successful deliveries. A Break that
      starts may come from the status poll alone, so it does not prove the webhook works.
- [ ] Break: a Pomodoro that runs out starts the Break on the display (checked 2026-12-17). Still
      to check: `POST /api/pomodoro/stop` ends a Break (`skip_break`, with
      `allow_skip_break = true`), and the display returns to idle when the Break ends.
- [ ] Time blocks from the real vault appear on the agenda. On 2026-12-17 none did: the vault uses
      Periodic Notes with `Journal` and `YYYY/MMM/YYYY-MM-DD`, while the Bridge read only the core
      Daily notes setting and replaced only `YYYY`, `MM` and `DD`. It now follows Periodic Notes
      and full Moment.js formats, and logs a missing daily note. Restart the Bridge and check that
      today's Time blocks appear and no "no daily note" warning is logged.
- [ ] Reconciliation: `GET /api/pomodoro/sessions?date=YYYY-MM-DD` answers `{sessions: [...]}` (or a
      list) with `taskPath`, `startTime`, `endTime`; TaskNotes shows a `timeEntries` item written
      by the Bridge (ISO `Z` times, `heads-down:` description) in the Task's time totals.
- [ ] `POST /api/pomodoro/stop` on a paused Pomodoro: TaskNotes records the Session as
      `interrupted` and `/api/pomodoro/status` then reports no Pomodoro (the after-meeting offer).
- [ ] Timed scheduled Tasks on the real agenda: schedule a Task at a time today in TaskNotes, with
      and without a time estimate, and check that within about 10 s it shows on the agenda in
      violet, from that time, lasting the estimate or one Pomodoro.
- [ ] The meeting-soon row with a long Task title: the title shortens with "…" on one line inside
      the box and "· m:ss left" stays whole (checked headless in Chromium, 2026-12-17; the first
      real run wrapped it onto a second line outside the box). Check it in the native window.

Checked against TaskNotes' source (2026-12-17, not yet a real run): the status, sessions and
webhook shapes the Bridge reads, the event names it registers, and the signature over the raw body
all match. Each item above still needs the real run.

## Next up

Tracked as sub-issues of #1 and of #17 (the desktop app).

1. Desktop app (#17): merge `spec/17-desktop-app`, then check the native window by hand.
2. Work through "Confirm against the real thing" with the real TaskNotes, broker and vault.
3. #15 device config for the Waveshare ESP32-P4 board (wire MQTT to the display's `apply_state`,
   Link and Command hooks), then #16 I2S DAC and Music Assistant player.
4. Board: on meeting-soon, `lbl_meeting_running` shortens the whole line with `long_mode: DOT`,
   so a long Task title hides the time left. Split it as the desktop app now does (the title
   shortens, `· m:ss left` is its own label).
5. Board: draw agenda entries with a `task_id` (timed scheduled Tasks) in their own color, as the
   desktop app does; today they show as plain Time blocks.
6. Board: bring `display/ui.yaml` in line with the contract's countdown rule ("When Finished is
   sent"): it still keeps `started_at` whenever kind, Task and length match, so back-to-back
   Pomodoros on one Task report the first one's start. The desktop app follows the new rule.

## Later

Ideas with enough shape to keep, not yet scheduled. Move an item to "Next up" when it is
ready to start, and record any design decision in DESIGN.md.

- Home Assistant page, audio cues and voice control.
- Tap a scheduled Task on the agenda to start a Pomodoro on it (its slot carries `task_id`).
- Lay out overlapping agenda entries side by side instead of drawing one over another.
- Agenda capacity on a full day: the desktop app and the board draw at most five entries (the
  board's fixed slot count), the first five by start time, on a five-hour timeline that starts at
  the earliest entry's hour. Timed scheduled Tasks make a sixth entry more likely; consider a
  window that follows the current time and drops entries that have ended.
- Split `bridge.py` into smaller modules.
- Fold the fake Bridge's parallel fields (`_mode`, `_timer`, `_task`, `_meeting`) into one value.
- Keep `_unsettled` and `_paused_task` across a Bridge restart; today they live in memory only.
- Stop a Pomodoro that was paused before the Break-in window began, when its Meeting ends.

## Open questions

Decisions waiting on information or on the owner. Remove an entry once it is answered, and
record the answer where it belongs (DESIGN.md or the code).

- Do ad-hoc meetings created in a chat app appear on the synced calendar, and so as Meeting notes
  with an end time?
- What are the exact `response` values in Meeting notes? Only `declined` is confirmed.
