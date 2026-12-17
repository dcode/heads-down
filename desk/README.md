# heads-down desk

The heads-down display as a native desktop window: a second display that speaks the Bridge
contract over MQTT, under its own client id, beside the board or on its own. It is a separate
package in this repository's uv workspace, so the Bridge's dependencies stay lean
([ADR 0004](../docs/adr/0004-nicegui-desktop-app-as-a-separate-package.md)).

User documentation, with screenshots of every Page: the
[Desktop app](https://dcode.github.io/heads-down/desktop-app/) page of the documentation site
([source](../docs/site/desktop-app.md)).

It shows the focus Page (countdown and Task, running or paused) with Pause and Resume;
the Break Page with its countdown, the next Task and Skip break when the Bridge allows it; the
meeting-soon Page with the time to the Meeting, any Pomodoro carried along, "Pause for meeting"
and "Not now"; the after-meeting Page, which offers a new Pomodoro on the next Task or goes
back to the agenda; and the three idle Pages:

- **Agenda:** today's Meetings (amber) and Time blocks (blue) on a five-hour timeline that starts
  at the hour of the earliest entry, with a red line at the current time.
- **Tasks:** up to five of today's Tasks; click one to start a Pomodoro on it.
- **Now playing:** laid out like the board's, with sample data until real playback is settled.

Move between them with the footer links (`‹ Agenda`, `Tasks ›`, ...) or the Left and Right arrow
keys. Idle always begins on the agenda, and the Page you pick stays while new States arrive.

During a Pomodoro or a Break, click the "Agenda" handle under the countdown, or press Down, to
look at the idle Pages without stopping anything. A countdown chip at the top keeps running; click
it, or press Up or Escape, to go back. Tasks can't be started while you look away. When the Mode
changes (the countdown ends, a Break starts, a Meeting breaks in), the window goes to the new Page
by itself.

To stop a Pomodoro early, hold Pause (or Resume) for about a second, or press **Shift+S**. A
confirmation offers "Keep going" (Escape does the same) or "Stop and log", which sends
`stop_pomodoro`: the Bridge stops the Pomodoro and logs the time worked on the Task
([ADR 0005](../docs/adr/0005-stop-pomodoro-logs-the-time-worked.md)). Stopping works only while
the Link is live, and the confirmation closes by itself if the Mode changes.

Every Mode has its Page. See [docs/ROADMAP.md](../docs/ROADMAP.md) for what is still to check
by hand.

## The window

The window opens with the board's full 1024 × 600 screen below the title bar. Resize it to any
size and the whole screen scales to fit, keeping its shape, with the rest of the window filled
with the background; nothing reflows and nothing scrolls. It goes down to half size, where every
control still works.

The pin in the bottom-left corner keeps the window above other windows; click it again to turn
that off. The choice, the window's size and its position are kept in `desk-window.json` beside the
settings file (by default `~/.config/heads-down/desk-window.json`) and restored at the next start.
Delete that file to go back to the default size and placement.

It judges the Link to the Bridge itself, by the rules in
[docs/CONTRACT.md](../docs/CONTRACT.md#display-rules). Whenever the Link isn't live a corner
indicator says "Bridge not responding" (no State or heartbeat for 30 s) or "Bridge offline" (the
Bridge said so, or the app has lost the broker), and Pause, Resume, stopping and starting a
Pomodoro are disabled. A running countdown carries on; with nothing counting down the window
shows a clock with a banner. After losing the broker, including after the computer sleeps, the
app reconnects by itself every 5 seconds. A countdown that ran out while it was away is not
shown again until the Bridge sends a fresh State.

A Pomodoro or Break that runs out while the Link isn't live is reported to the Bridge as soon as
the app reaches the broker again, with the time it really started (kept across a pause and
resume), so the time is recorded. The countdown in progress and any report not yet sent are kept
in `desk-countdown.json` beside the settings file (by default
`~/.config/heads-down/desk-countdown.json`), so quitting and reopening the app loses neither: a
countdown still running carries on, and one that ended while the app was closed is reported and
not shown at 0:00. Deleting the file while a report is waiting loses that report.

## Setup

`uv sync` at the repository root installs it with the dev tools. Settings live in
`~/.config/heads-down/desk.toml` (or `$XDG_CONFIG_HOME/heads-down/desk.toml`), outside the
repository; copy [desk.example.toml](desk.example.toml). The password is read from the keychain:

```sh
uv run keyring set heads-down desk-mqtt-password
uv run heads-down-desk                    # or: --config path/to/desk.toml
```

A missing setting or keychain entry stops it with a message naming it, and exit code 2. The
window's page is served by a local web server bound to `127.0.0.1` on a free port.

## Against the fake broker and the real Bridge

No broker install is needed. Run each command in its own terminal:

```sh
hatch run sim-broker                                       # prints the [mqtt] settings to use
uv run heads-down --config ~/.config/heads-down/sim.toml   # the real Bridge
uv run heads-down-desk --config ~/.config/heads-down/desk-sim.toml
```

`sim.toml` is set up as in [display/README.md](../display/README.md). `desk-sim.toml` holds just
the printed `[mqtt]` table, with `username = "desk"`. The fake broker accepts any password, but
the app still reads `desk-mqtt-password` from the keychain, so set it to anything once. The
ESPHome simulator (`hatch run sim`) can run at the same time as a third display.

For UI work with no vault, run the fake Bridge over MQTT instead of the real one
(`hatch run sim-bridge --mqtt`, see [display/README.md](../display/README.md)) and force a Mode
with `mode focus` (or `idle`, `break`, `meeting-soon`, `after-meeting`) at its prompt.

## Tests

The tests in `desk/tests` run with the rest of the suite (`uv run pytest` at the root) and drive
the app from outside: State goes in through the in-memory broker in `tests/harness`, time moves on
its fake clock, and NiceGUI's simulated user checks what is on screen. No window or browser opens.

## Screenshots

`hatch run screenshots desk` recaptures `docs/site/assets/screenshots/desk-*.png` with no window:
it runs the fake broker, the fake Bridge over MQTT and this app, serving the page to a headless
browser (`scripts/desk_page.py`). See the site's Development page.
