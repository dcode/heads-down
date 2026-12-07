# Development

ESPHome's desktop (`host`) target has no MQTT support, so the simulator speaks HTTP. Two stand-ins
fill the gap, both on `127.0.0.1:8766`. Run **one** of them at a time. The
[desktop app](desktop-app.md) speaks MQTT, so it joins through the fake broker.

```mermaid
flowchart LR
    subgraph ui["UI work: no vault needed"]
        fake["Fake Bridge<br/>hatch run sim-bridge"]
        sim1["Simulator<br/>hatch run sim"]
        sim1 <-->|"HTTP"| fake
        you["You, typing<br/>mode / link"] --> fake
    end
    subgraph app["Desktop app UI work: no vault needed"]
        fake2["Fake Bridge<br/>hatch run sim-bridge --mqtt"]
        broker2["Fake broker<br/>hatch run sim-broker"]
        desk1["Desktop app<br/>heads-down-desk"]
        fake2 <-->|"MQTT over TLS"| broker2
        desk1 <-->|"MQTT over TLS"| broker2
        you2["You, typing<br/>mode / link"] --> fake2
    end
    subgraph real["Using it for real, without the board"]
        bridge["Real Bridge<br/>heads-down"]
        fakebroker["Fake broker<br/>hatch run sim-broker"]
        sim2["Simulator<br/>hatch run sim"]
        desk2["Desktop app<br/>heads-down-desk"]
        tn["TaskNotes + vault"]
        tn <--> bridge
        bridge <-->|"MQTT over TLS :8883"| fakebroker
        sim2 <-->|"HTTP :8766"| fakebroker
        desk2 <-->|"MQTT over TLS :8883"| fakebroker
    end
```

## Run the simulator

Needs SDL2 (`brew install sdl2`) and the Xcode command-line tools. The first build takes a few
minutes.

```sh
hatch run sim
```

Click to tap and drag sideways to swipe. The **sim: next screen** pill steps through every page.

## The fake Bridge

```sh
hatch run sim-bridge
```

Type `mode focus` (or any Mode name) to force a Mode, or `link offline`, `link silent` and
`link live` to try a lost Link.

For a display that speaks MQTT, run it over the fake broker instead, each in its own terminal:

```sh
hatch run sim-broker
hatch run sim-bridge --mqtt
```

It publishes the retained status and State and the heartbeat like the real Bridge, and takes
Commands and Finished messages. The simulator (`hatch run sim`) and the desktop app
(`uv run heads-down-desk`, see [Desktop app](desktop-app.md#against-the-fake-broker)) can watch at
the same time through the fake broker. `link offline` publishes the retained `offline` status and
`link silent` stops the State and heartbeats.

## The real Bridge with the simulator

Each command in its own terminal:

```sh
hatch run sim-broker                                      # prints the [mqtt] settings to use
uv run heads-down --config ~/.config/heads-down/sim.toml  # the real Bridge
hatch run sim
```

`sim.toml` is a copy of your config with the printed `[mqtt]` table. The fake broker accepts any
password. Add the desktop app as another display with
`uv run heads-down-desk --config ~/.config/heads-down/desk-sim.toml`.

!!! warning

    This is your real vault and TaskNotes: tapping in the simulator starts and pauses real
    Pomodoros.

```mermaid
sequenceDiagram
    participant Sim as Simulator
    participant Fake as Fake broker
    participant Bridge as Real Bridge

    Bridge->>Fake: MQTT connect, publish State
    loop every 500 ms
        Sim->>Fake: GET /state
        Fake-->>Sim: 200 State, 204 silent or 503 offline
    end
    Sim->>Fake: POST /command
    Fake->>Bridge: publish focus/desk/command
```

## Checks, screenshots and this site

```sh
hatch run check               # lint, type check and tests
hatch run screenshots         # recapture this site's images
hatch run screenshots board   # only the simulator's (macOS, needs Screen Recording)
hatch run screenshots desk    # only the desktop app's (headless, no permission needed)
hatch run docs                # preview the site
```

Run `hatch run screenshots` after changing the UI and commit the images with the change. Name
single shots to take only those, for example `hatch run screenshots focus desk-break`.

- **Board shots** build the simulator, start the fake Bridge in each Mode and capture the
  simulator's window.
- **Desk shots** start the fake broker, the fake Bridge over MQTT and the real desktop app, which
  serves its page to a headless Chromium at 1024 × 600 instead of a window. The fake Bridge is
  stepped through every Mode and Link loss from its console, and the arrow keys and a click do the
  rest. Both run in a time zone chosen so the local time reads 11:40, inside the sample agenda.
  It uses Playwright's Chromium if installed
  (`uv run --with playwright playwright install chromium`), else Google Chrome.

```mermaid
flowchart LR
    push["push to main"] --> ci["CI: hooks, tests, build"]
    push --> docs["Docs: zensical build"] --> pages["GitHub Pages"]
    tag["push a v* tag"] --> release["Release: check version, CI, GitHub release"]
```
