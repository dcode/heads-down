# Roadmap

Read this first when coming back to the project. The design and the reasons behind it are in
[DESIGN.md](DESIGN.md). Update this file in the same commit as the work it describes.

Last updated: 2026-12-06.

## Where things stand

- **Version:** 0.1.0, not yet tagged.
- **State:** the display UI runs in a desktop simulator with sample data; the Bridge is a
  placeholder. The design is recorded in [issue #1](https://github.com/dcode/heads-down/issues/1),
  [DESIGN.md](DESIGN.md), the glossary and three ADRs.
- **Tests:** passing, 100% branch coverage. All hooks clean.
- **Next action:** break issue #1 into implementation tickets (see "Next up").

## Done

- [x] Project: uv, hatch, ruff, ty, rumdl, taplo, pre-commit, pytest with branch coverage,
      CI on Linux and macOS, tag releases, Dependabot
- [x] Display UI: all eight LVGL pages at 1024 × 600 with sample data
- [x] Desktop simulator and the `heads-down-sim` launcher
- [x] Glossary, ADRs 0001–0003 and the design spec

## Confirm against the real thing

Behavior that has automated tests but has never run against the real service, data or
environment. Give the exact command to run, and tick each one when it is checked.

- [ ] The display builds and runs on the real Waveshare board (`device.yaml` is not written yet).
- [ ] ESPHome's `host` platform supports the `mqtt` component (needed to run the simulator against
      a real Bridge).

## Next up

Rough order. Each item is one pull request or one focused commit. These become sub-issues of #1.

1. MQTT contract v1 (State, Command, finished message) and the Bridge test harness.
2. Bridge skeleton: config, keychain secrets, TLS MQTT, retained status, heartbeat.
3. Idle: today's Tasks, then Meetings and Time blocks from the vault.
4. Focus, then Break, then Meeting break-in, then after-meeting.
5. Finished-message reconciliation and the run-at-login agent.
6. Display speaks the contract, then the Link indicator and `disconnected` fallback.
7. `device.yaml` for the real board, then the I2S DAC and Sendspin player.

## Later

Ideas with enough shape to keep, not yet scheduled. Move an item to "Next up" when it is
ready to start, and record any design decision in DESIGN.md.

- Home Assistant page, audio cues and voice control.

## Open questions

Decisions waiting on information or on the owner. Remove an entry once it is answered, and
record the answer where it belongs (DESIGN.md or the code).

- Do ad-hoc meetings created in a chat app appear on the synced calendar, and so as Meeting notes
  with an end time?
- What are the exact `response` values in Meeting notes? Only `declined` is confirmed.
- How does the Bridge record a finished Pomodoro that TaskNotes has no Session for?
- Does `after-meeting` need a dismiss Command, and what is the State shape while paused?
