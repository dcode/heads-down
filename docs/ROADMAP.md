# Roadmap

Read this first when coming back to the project. The design and the reasons behind it are in
[DESIGN.md](DESIGN.md). Update this file in the same commit as the work it describes.

Last updated: 2026-12-06.

## Where things stand

- **Version:** 0.1.0, tagged `v0.1.0`. The minor version is bumped when an independent, working
  feature is completed.
- **State:** the display UI runs in a desktop simulator with sample data; the Bridge is a
  placeholder. The design is recorded in [issue #1](https://github.com/dcode/heads-down/issues/1),
  [DESIGN.md](DESIGN.md), the glossary and three ADRs.
- **Tests:** passing, 100% branch coverage. All hooks clean.
- **Next action:** start the unblocked ticket, #3 (MQTT contract and test harness).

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

Tracked as sub-issues of #1, with native blocked-by edges. Start with #3; #5, #6, #7 and #12 can run
in parallel once #4 is done.

1. #3 MQTT contract v1 and Bridge test harness
2. #4 Bridge skeleton, then #5 idle Tasks, #6 idle agenda, #7 Focus, #12 run at login
3. #8 Break, #9 Meeting break-in, #10 after-meeting, #11 reconcile finished Pomodoros
4. #13 display speaks the contract, then #14 Link indicator and disconnected fallback
5. #15 device config for the real board, then #16 I2S DAC and Music Assistant player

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
