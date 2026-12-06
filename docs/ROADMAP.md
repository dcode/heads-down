# Roadmap

Read this first when coming back to the project. The design and the reasons behind it are in
[DESIGN.md](DESIGN.md). Update this file in the same commit as the work it describes.

Last updated: 2026-12-06.

## Where things stand

- **Version:** 0.3.0, tagged `v0.3.0` (Focus, idle agenda and Tasks, run at login). The minor
  version is bumped when an independent, working feature is completed.
- **State:** the display UI runs in a desktop simulator with sample data; the Bridge is a
  placeholder. The design is recorded in [issue #1](https://github.com/dcode/heads-down/issues/1),
  [DESIGN.md](DESIGN.md), the glossary and three ADRs.
- **Tests:** passing, 100% branch coverage. All hooks clean.
- **Next action:** #4 (Bridge skeleton) and #13 (display speaks the contract), both unblocked by #3.

## Done

- [x] Project: uv, hatch, ruff, ty, rumdl, taplo, pre-commit, pytest with branch coverage,
      CI on Linux and macOS, tag releases, Dependabot
- [x] Display UI: all eight LVGL pages at 1024 × 600 with sample data
- [x] Desktop simulator and the `heads-down-sim` launcher
- [x] Glossary, ADRs 0001–0003 and the design spec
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

## Confirm against the real thing

Behavior that has automated tests but has never run against the real service, data or
environment. Give the exact command to run, and tick each one when it is checked.

- [ ] The display builds and runs on the real Waveshare board (`device.yaml` is not written yet).
- [ ] The Link on the real board: the simulator derives it from an HTTP poll, so the broker loss,
      retained status and heartbeat paths run only once `device.yaml` wires MQTT (#15). Also confirm
      that a Finished message queued at QoS 1 reaches the Bridge after it returns.
- [ ] The simulator against a real Bridge: `host` has no `mqtt` component (see DESIGN.md), so it
      needs an MQTT-to-HTTP relay; the display's own MQTT wiring is untested until `device.yaml`.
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
      `interrupted` and `/api/pomodoro/status` then reports no Pomodoro (the after-meeting offer).

## Next up

Tracked as sub-issues of #1, with native blocked-by edges. Start with #4; #5, #6, #7 and #12 can run
in parallel once #4 is done.

1. #4 Bridge skeleton, then #5 idle Tasks, #6 idle agenda, #7 Focus, #12 run at login
2. #8 Break, #9 Meeting break-in, #10 after-meeting, #11 reconcile finished Pomodoros
3. #13 display speaks the contract, then #14 Link indicator and disconnected fallback
4. #15 device config for the real board, then #16 I2S DAC and Music Assistant player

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
