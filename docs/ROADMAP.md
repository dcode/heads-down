# Roadmap

Read this first when coming back to the project. The design and the reasons behind it are in
[DESIGN.md](DESIGN.md). Update this file in the same commit as the work it describes.

Last updated: 2026-12-16

## Where things stand

- **Version:** 0.5.0, tagged `v0.5.0` (the desktop display app, a multi-client fake broker, the
  fake Bridge over MQTT, and recording an offline Pomodoro once across displays).
  The minor version is bumped when an independent, working feature is completed.
- **State:** the Bridge and the contract are implemented and tested against fakes. The display
  runs in the desktop simulator against a fake Bridge. The desktop app (#17) is feature-complete
  and documented: it shows the focus, Break, meeting-soon, after-meeting and idle Pages, judges
  the Link and reports offline Pomodoros across a restart, in a window that scales and can stay
  on top. Nothing has run
  against a real TaskNotes, broker or board yet: see "Confirm against the real thing". The
  design is in
  [issue #1](https://github.com/dcode/heads-down/issues/1), [DESIGN.md](DESIGN.md), the glossary
  and the ADRs.
- **Tests:** passing, 100% branch coverage. All hooks clean.
- **Next action:** open the desktop app's native window by hand (see "Confirm against the real
  thing"), run the Bridge against a real TaskNotes and broker, then #15 (board config).

## Done

- [x] Project: uv, hatch, ruff, ty, rumdl, taplo, pre-commit, pytest with branch coverage,
      CI on Linux and macOS, tag releases, Dependabot
- [x] Display UI: all eight LVGL pages at 1024 × 600 with sample data
- [x] Desktop simulator and the `python -m heads_down.sim` launcher
- [x] Fake broker (`hatch run sim-broker`) so the real Bridge can drive the simulator
- [x] Fake broker serves several MQTT clients: topic routing, retained messages on subscribe,
      last wills and persistent sessions, so a second display can share it (#18, part of #17)
- [x] Documentation site (Zensical, `docs/site`) with screenshots captured from the simulator
- [x] Glossary, ADRs 0001–0005 and the design spec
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
- [x] `stop_pomodoro` Command (#30, part of #29): in `focus` (running or paused) the Bridge stops
      the TaskNotes Pomodoro, logs the time worked (planned length minus time left, so pauses are
      left out; nothing under a minute) as a `heads-down:` time entry on the Task, and returns to
      `idle` with no Break; ignored in other Modes. The fake Bridge honors it over HTTP and MQTT,
      and the desktop app sends it only while the Link is live (its controls are #32). ADR 0005
- [x] Desktop app: look away and stop early (#32, part of #29): from focus or a Break, the
      "Agenda" handle or Down shows the idle Pages under a running countdown chip (click it, Up
      or Escape to return; Task rows inert; a Mode change returns by itself). Holding Pause for
      about 1 s, or Shift+S, opens a "Keep going" / "Stop and log" confirmation that sends
      `stop_pomodoro`, only while the Link is live, and closes on a Mode change. Hold, release
      and keys were driven in headless Chromium against the fake broker and fake Bridge
- [x] Board look-away and hold to stop (#31, part of #29): on the focus or Break Page a swipe up
      from the bottom edge shows the idle Pages with a countdown chip (tap it to go back; a Mode
      change returns by itself; Task rows can't start a Pomodoro meanwhile). Holding Pause for
      about a second ("Hold to stop" under it) opens Keep going / Stop and log, which sends
      `stop_pomodoro`, only while the Link is live. A focus or Break State with empty lists (an
      older Bridge) keeps the last idle agenda and Tasks. Driven in the simulator
      against the fake Bridge; the board is still to check by hand
- [x] Today's agenda and Tasks in every State (follow-up to #29): the Bridge and the fake Bridge
      send `agenda` and `tasks` in every Mode, not only `idle`, so looking away from a timer
      shows them in the desktop app too (additive to contract v1). The board's Break "Up next"
      card now shows the next agenda entry with the real Bridge
- [x] Review fixes for #29: the desktop app also keeps the last agenda and Tasks when a focus or
      Break State has none (an older Bridge), and its countdown chip says "paused" as the board's
      does; the board's Break "Up next" comes from the kept agenda too. Glossary entries for Look
      away and the countdown chip. `Display` holds one `Overlay` instead of two flags, the keys are
      one `KEYS` table, and the Mode engine takes today's lists as one `Today` value
- [x] Fake broker LAN mode (`hatch run sim-broker --lan`): MQTT on every interface (or `--host`)
      for the real board on Wi-Fi, the LAN address detected (or `--lan-ip`) and named, with the
      `.local` name, in a server certificate reissued from the same CA; prints the board's
      `mqtt_host` and `mqtt_ca` and warns that the broker is open to the local network

## Confirm against the real thing

Behavior that has automated tests but has never run against the real service, data or
environment. Give the exact command to run, and tick each one when it is checked.

- [x] The display builds and runs on the real Waveshare board (`display/device.yaml`, ESPHome
      2026.11.2, chip rev v3.2): display right way up at rotation 180, GT911 touch (reset GPIO23,
      mirrored x and y) for swipes, Task taps, Pause and Resume, and Wi-Fi through the C6 on its
      factory hosted firmware. Checked 2026-12-16.
- [x] The board connects to the fake broker in LAN mode: `hatch run sim-broker --lan`, put the
      printed `mqtt_host` and `mqtt_ca` in `display/secrets.yaml`, flash, and check that the
      board's TLS accepts the certificate for an IP host (the certificate names the IP both as an
      IP and as a DNS name, for TLS stacks that match only DNS names; the `.local` name is the
      fallback), and that macOS lets the connection through its firewall. Checked 2026-12-16: the
      board's TLS accepted the IP host and the firewall let it through.
- [ ] The Link on the real board: connecting, going live on the retained State and heartbeat, and
      Commands to the fake Bridge work over MQTT (2026-12-16). Still to check: the broker going away
      (stop `sim-broker`), `link offline` and `link silent` from the fake Bridge, and that a
      Finished message queued at QoS 1 reaches the Bridge after it returns.
- [ ] The simulator against a real Bridge: `host` has no `mqtt` component (see DESIGN.md), so it
      needs an MQTT-to-HTTP relay; the display's own MQTT wiring is untested until `device.yaml`.
- [ ] The desktop app's native window opens and shows the focus Page: with the fake broker and the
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
- [ ] TaskNotes accepts the Task query the Bridge sends (`POST /api/tasks/query` with `YYYY-MM-DD`
      due/scheduled values): start the Bridge against a vault and check the idle `tasks` list.
- [ ] TaskNotes' real `/api/pomodoro/status` shape (`isRunning`, `timeRemaining`, `currentSession`
      with `taskPath`, `plannedDuration` in minutes, `type`), `/api/webhooks` registration and the
      signature over the raw body: start a Pomodoro from the display with the Bridge running.
- [ ] Break: TaskNotes' `short-break`/`long-break` session type and that `POST /api/pomodoro/stop`
      ends a Break (used by `skip_break`): let a Pomodoro run out with the Bridge running.
- [ ] Reconciliation: `GET /api/pomodoro/sessions?date=YYYY-MM-DD` answers `{sessions: [...]}` (or a
      list) with `taskPath`, `startTime`, `endTime`; TaskNotes shows a `timeEntries` item written
      by the Bridge (ISO `Z` times, `heads-down:` description) in the Task's time totals.
- [ ] `POST /api/pomodoro/stop` on a paused Pomodoro: TaskNotes records the Session as
      `interrupted` and `/api/pomodoro/status` then reports no Pomodoro (the after-meeting offer,
      and `stop_pomodoro` on a paused Pomodoro).
- [ ] `stop_pomodoro` against the real TaskNotes: with the Bridge running, start a Pomodoro, let
      it run a few minutes, pause it for a minute or two, then send `stop_pomodoro` (from the fake
      broker or, once #31/#32 land, the display). Check that (1) the Task note gets one
      `heads-down: Pomodoro stopped early` entry as long as the time worked, pauses excluded;
      (2) TaskNotes' own time tracking did not also log the Pomodoro (it would then count twice);
      (3) TaskNotes does not start a Break after the stop (with "auto-start breaks" on, a Break it
      reports would be shown); (4) `timeRemaining` is still the time left while paused.
- [ ] The desktop app's look-away and hold-to-stop in the native window (pywebview/WebKit, so far
      only in headless Chromium): with the fake broker and `hatch run sim-bridge --mqtt`, run the
      app, `mode focus`, then check that (1) a short click on Pause still pauses; (2) holding it
      about 1 s opens the confirmation and releasing does not also pause or resume; (3) a hold
      dragged off the button does nothing; (4) after "Keep going" the next click on Pause works;
      (5) Shift+S, Down, Up and Escape work with the window focused; (6) the "Agenda" handle and
      the chip look right beside the board's Pages.
- [ ] Look-away and hold to stop on the real board (#31): flash `display/device.yaml`, run
      `hatch run sim-broker --lan` and `hatch run sim-bridge --mqtt`, type `mode idle` then
      `mode focus`. Check that (1) a swipe up starting on the handle at the bottom edge shows the
      agenda with the countdown chip, which ticks every second, and that sideways swipes along the
      edge or upward drags starting higher up do nothing; a swipe that starts within a few pixels
      of the edge may need the strip made taller if the GT911 misses it; (2) swiping between the
      idle Pages still works, a Task tap starts nothing, and tapping the chip returns to the timer;
      (3) `mode break` while looking away returns to the Break Page by itself; (4) a quick tap on
      Pause still pauses, a one-second hold opens the pop-up without pausing, Keep going closes it,
      and Stop and log sends `stop_pomodoro` (printed by the fake Bridge) with no end beep;
      (5) `link offline`: holding Pause does nothing and Stop and log is dimmed; (6) the pop-up
      closes on `mode idle`.
- [x] Timer cues on the board's speaker: a chirp when a Pomodoro starts, three beeps when a
      countdown reaches zero (checked with the speaker that came with the board, 2026-12-16).

## Next up

Tracked as sub-issues of #1 and of #17 (the desktop app).

1. Desktop app (#17): merge `spec/17-desktop-app`, then check the native window by hand.
2. Work through "Confirm against the real thing" with the real TaskNotes, broker and vault.
3. #15: finish the board's Link checks above, then #16 I2S DAC and Music Assistant player.
4. Board: bring `display/ui.yaml` in line with the contract's countdown rule ("When Finished is
   sent"): it still keeps `started_at` whenever kind, Task and length match, so back-to-back
   Pomodoros on one Task report the first one's start. The desktop app follows the new rule.

## Later

Ideas with enough shape to keep, not yet scheduled. Move an item to "Next up" when it is
ready to start, and record any design decision in DESIGN.md.

- Home Assistant page, audio cues and voice control.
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
