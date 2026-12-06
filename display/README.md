# Display firmware (ESPHome + LVGL)

The display runs ESPHome with LVGL on a Waveshare ESP32-P4-WIFI6-Touch-LCD-7B
(1024 × 600). The UI lives in one shared file, so the same pages run on the
board and in a desktop simulator.

| File | What it is |
| --- | --- |
| `ui.yaml` | All LVGL pages, fonts, colours and UI logic. Hardware-agnostic. |
| `sim.yaml` | Desktop simulator: `host` platform with an SDL window and mouse-as-touch. |
| `device.yaml` | The real board (not written yet). |

## Run the simulator

Needs SDL2 (`brew install sdl2`, or `sdl2-compat`) and the Xcode command-line tools.

From anywhere in the repo:

```sh
uv run heads-down-sim                  # build and open the simulator
uv run heads-down-sim --compile-only   # build only
uv run heads-down-sim --clean          # clear ESPHome's build cache first
uv run heads-down-sim -- --no-logs     # anything after -- goes to esphome
```

The command runs a pinned ESPHome (`2026.11.2`) through `uvx` in its own
environment, so ESPHome never becomes a dependency of the bridge. Use
`--esphome VERSION` or the `HEADS_DOWN_ESPHOME` environment variable to try
another release. It warns if `sdl2-config` isn't on your PATH.

A 1024 × 600 window opens. Mouse clicks act as touches; click and drag
sideways to swipe. The first build takes a few minutes; later ones are quick.

The simulator adds a small **"sim: next screen ›"** pill at the top that steps
through every page. On the real board the bridge decides which mode page is
showing, so that pill exists only in `sim.yaml`.

## Pages

| Page id | Screen | Shown when |
| --- | --- | --- |
| `page_focus` | Countdown ring, task, Pause/Resume | A Pomodoro is running |
| `page_break` | Break ring, nudge, up next, Skip break | A break is running |
| `page_agenda` | Today's meetings and time blocks, "now" line | Idle (swipe page 1) |
| `page_tasks` | Today's tasks; tap one to start a Pomodoro | Idle (swipe page 2) |
| `page_now_playing` | Music Assistant player: art, track, transport, volume | Idle (swipe page 3) |
| `page_meeting_soon` | Meeting title and countdown; Pause for meeting / Not now | 5 min before a meeting |
| `page_after` | "Start a new Pomodoro on …?" | A meeting's end time passes |
| `page_disconnected` | Bridge offline | Bridge offline; also the boot page |

## Current state

- All eight pages are built from the mockups, with sample data.
- A local countdown stands in for the bridge: Pause/Resume, tapping a task,
  Skip break and the meeting buttons all work. MQTT replaces this next.
- Widgets the bridge will update have ids (`lbl_task`, `lbl_time`,
  `agenda_slot1`–`5`, `lbl_meeting_countdown`, `lbl_np_title`, and so on).
- Fonts come from Google Fonts at build time: Roboto Condensed for text,
  Material Icons for glyphs.
