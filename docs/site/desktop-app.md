# Desktop app

The desktop app is the display in a window on your computer. It is a real second display: it
speaks the same MQTT contract as the board, under its own client id, so it can run on its own or
next to the board. Both show the same Modes and Pages, and an action on one shows on the other.

![The desktop app in focus: countdown, Task and Pause](assets/screenshots/desk-focus.png)

The window draws the board's 1024 × 600 screen. Resize it and the whole screen scales, keeping
its shape; nothing reflows or scrolls. It goes down to half size, where every control still
works.

!!! note "macOS first"

    The app runs from a checkout; there is no installer. Only macOS is checked, though nothing in
    it is meant to be macOS-only.

## What it shows

The Bridge picks the Mode, as on the board (see [Using the display](using.md)). Use the mouse
for the board's taps.

=== "Focus"

    The countdown and the Task. **Pause** and **Resume** go to the Bridge, which pauses the
    Pomodoro in TaskNotes; a paused countdown stops ticking.

    ![Focus with a running Pomodoro](assets/screenshots/desk-focus.png)

    ![Focus with a paused Pomodoro and a Resume button](assets/screenshots/desk-focus-paused.png)

=== "Break"

    The Break countdown. **Skip break** shows only when the Bridge would honor it. When the State
    names a next Task, an "Up next" card shows it.

    ![Break countdown with Skip break](assets/screenshots/desk-break.png)

=== "Meeting soon"

    Breaks in before a Meeting. A running Pomodoro is never paused for you: click **Pause for
    meeting**, or **Not now**.

    ![Meeting soon with Pause for meeting and Not now](assets/screenshots/desk-meeting-soon.png)

=== "After a meeting"

    Offers a new Pomodoro on the Task you were working on, or goes back to the agenda.

    ![After a meeting: Yes, start or No, show agenda](assets/screenshots/desk-after-meeting.png)

=== "Idle: agenda"

    Today's Meetings (amber) and Time blocks (blue), with a red line at the current time.

    ![Idle agenda](assets/screenshots/desk-idle-agenda.png)

=== "Idle: Tasks"

    Today's Tasks. Click one to start a Pomodoro on it.

    ![Idle Tasks](assets/screenshots/desk-idle-tasks.png)

=== "Idle: now playing"

    Laid out like the board's player, with sample data until Music Assistant playback is settled.

    ![Idle now playing](assets/screenshots/desk-idle-now-playing.png)

Move between the idle Pages with the footer links (`‹ Agenda`, `Tasks ›`, ...) or the **Left** and
**Right** arrow keys. Idle always begins on the agenda.

### Looking away and stopping early

During a Pomodoro or a Break, click **Agenda** under the countdown, or press **Down**, to see the
idle Pages while the countdown keeps running. A chip at the top shows the time left; click it, or
press **Up** or **Escape**, to go back. Tasks can't be started from there. When the Mode changes,
the window goes to the new Page by itself.

To end a Pomodoro early, hold **Pause** (or **Resume**) for about a second, or press
**Shift+S**, then choose **Stop and log**. The time worked so far is logged on the Task and the
display returns to idle with no Break. **Keep going**, or Escape, closes the question. Stopping
needs the Bridge to be reachable.

### When the Bridge is away

The app judges the Link to the Bridge itself, by the same rules as the board. Whenever the Link
is not live, a badge in the top-right corner says **Bridge not responding** (nothing heard for
30 s) or **Bridge offline** (the Bridge said so, or the app lost the broker).

=== "Counting down"

    A running countdown carries on. Pause, Resume and starting a Pomodoro are disabled until the
    Bridge is back.

    ![Focus with a Bridge offline badge and a disabled Pause](assets/screenshots/desk-focus-offline.png)

=== "Nothing counting down"

    A clock, the date and a banner.

    ![Disconnected: a clock with a Bridge offline banner](assets/screenshots/desk-disconnected.png)

You are **not** warned about Meetings while the badge shows. After losing the broker, including
after the computer sleeps, the app reconnects by itself every 5 seconds.

A Pomodoro or Break that runs out while the Link is not live is reported to the Bridge as soon as
the app reaches the broker again, so the time is recorded. Quitting the app does not lose that
report, nor a countdown in progress. If both the app and the board report the same Pomodoro, it
is recorded once.

## Install

You need [uv](https://docs.astral.sh/uv/); it fetches Python 3.14 for you. No SDL, compiler or
ESPHome toolchain is needed.

```sh
git clone https://github.com/dcode/heads-down
cd heads-down
uv sync
```

`uv sync` installs the app with the development tools. The Bridge's own package does not depend
on the app, so a Bridge-only install stays lean.

## Configure

The app's settings live in `~/.config/heads-down/desk.toml` (or
`$XDG_CONFIG_HOME/heads-down/desk.toml`), beside the Bridge's, outside the repository. Copy
[`desk/desk.example.toml`](https://github.com/dcode/heads-down/blob/main/desk/desk.example.toml)
there and edit it:

```toml
[mqtt]
host = "broker.example.invalid"
port = 8883                             # optional, default 8883 (TLS)
username = "desk"
ca_file = "~/.config/heads-down/ca.pem" # the CA that signed the broker's certificate
# client_id = "heads-down-desk"   # optional; the persistent session is kept under this id
# keepalive_s = 15                # optional
```

- **The broker** must speak MQTT over TLS. `ca_file` is the only certificate the app trusts for
  it: the CA that signed the broker's certificate, as a PEM file.
- **The user name** is the app's own. A broker that gives each client its own user can keep the
  app apart from the Bridge and the board.
- **The client id** defaults to `heads-down-desk`. Keep it stable: the broker holds messages for
  this id while the app is closed.

The password is never in the file. Store it in the OS keychain, under the service `heads-down`:

```sh
uv run keyring set heads-down desk-mqtt-password
```

A missing setting, CA file or keychain entry stops the app with a message naming it, and exit code
2.

## Run

```sh
uv run heads-down-desk                        # uses ~/.config/heads-down/desk.toml
uv run heads-down-desk --config path/to/desk.toml
```

The window's page is served by a local web server bound to `127.0.0.1` on a free port, so nothing
is reachable from the network.

### The window

- The **pin** in the bottom-left corner keeps the window above other windows. Click it again to
  turn that off.
- The window opens where you left it, at the same size, with the same pin setting. These are kept
  in `desk-window.json` beside `desk.toml`; delete it to go back to the defaults.
- The countdown in progress and any unsent report are kept in `desk-countdown.json` beside
  `desk.toml`. Deleting it while a report is waiting loses that report.

### Against a real broker

With the Bridge already running against your broker (see [Setting up](setup.md)), point
`desk.toml` at the same broker and run `uv run heads-down-desk`. The app and the board can run
at the same time.

### Against the fake broker

No broker install is needed: the project's fake broker serves the app, the Bridge and the
simulator at once. It listens on `127.0.0.1` only and accepts any user name and password.

```mermaid
flowchart LR
    fakebroker{{"Fake broker<br/>hatch run sim-broker"}}
    bridge["Real Bridge<br/>or fake Bridge"]
    desk["Desktop app<br/>heads-down-desk"]
    sim["Simulator<br/>hatch run sim (optional)"]
    bridge <-->|"MQTT over TLS"| fakebroker
    desk <-->|"MQTT over TLS"| fakebroker
    sim <-->|"HTTP"| fakebroker
```

1. Start the fake broker. It prints the `[mqtt]` table to use, with the path of its throwaway CA:

    ```sh
    hatch run sim-broker
    ```

2. Write `~/.config/heads-down/desk-sim.toml` with that table, changing `username` to `"desk"`.
   The fake broker accepts any password, but the app still reads one from the keychain, so set
   `desk-mqtt-password` to anything once.

3. Start a Bridge, in its own terminal. Either the **fake Bridge**, which needs no vault:

    ```sh
    hatch run sim-bridge --mqtt
    ```

    Type `mode focus` (or `idle`, `break`, `meeting-soon`, `after-meeting`) at its prompt to
    force a Mode, and `link offline`, `link silent` or `link live` to try a lost Link.

    Or your **real Bridge**, with `sim.toml` set up as in
    [The real Bridge with the simulator](development.md#the-real-bridge-with-the-simulator):

    ```sh
    uv run heads-down --config ~/.config/heads-down/sim.toml
    ```

4. Start the app:

    ```sh
    uv run heads-down-desk --config ~/.config/heads-down/desk-sim.toml
    ```

!!! warning

    With the real Bridge, this is your real vault and TaskNotes: clicking in the app starts and
    pauses real Pomodoros.

The ESPHome simulator (`hatch run sim`) can watch at the same time, as a third display.
