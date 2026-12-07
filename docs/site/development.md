# Development

ESPHome's desktop (`host`) target has no MQTT support, so the simulator speaks HTTP. Two stand-ins
fill the gap, both on `127.0.0.1:8766`. Run **one** of them at a time.

```mermaid
flowchart LR
    subgraph ui["UI work: no vault needed"]
        fake["Fake Bridge<br/>hatch run sim-bridge"]
        sim1["Simulator<br/>hatch run sim"]
        sim1 <-->|"HTTP"| fake
        you["You, typing<br/>mode / link"] --> fake
    end
    subgraph real["Using it for real, without the board"]
        bridge["Real Bridge<br/>heads-down"]
        fakebroker["Fake broker<br/>hatch run sim-broker"]
        sim2["Simulator<br/>hatch run sim"]
        tn["TaskNotes + vault"]
        tn <--> bridge
        bridge <-->|"MQTT over TLS :8883"| fakebroker
        sim2 <-->|"HTTP :8766"| fakebroker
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
Commands and Finished messages. The simulator (`hatch run sim`) can watch at the same time through
the fake broker. `link offline` publishes the retained `offline` status and `link silent` stops the
State and heartbeats.

## The real Bridge with the simulator

Each command in its own terminal:

```sh
hatch run sim-broker                                      # prints the [mqtt] settings to use
uv run heads-down --config ~/.config/heads-down/sim.toml  # the real Bridge
hatch run sim
```

`sim.toml` is a copy of your config with the printed `[mqtt]` table. The fake broker accepts any
password.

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
hatch run check         # lint, type check and tests
hatch run screenshots   # recapture this site's images (macOS, needs Screen Recording)
hatch run docs          # preview the site
```

Run `hatch run screenshots` after changing the UI and commit the images with the change.

```mermaid
flowchart LR
    push["push to main"] --> ci["CI: hooks, tests, build"]
    push --> docs["Docs: zensical build"] --> pages["GitHub Pages"]
    tag["push a v* tag"] --> release["Release: check version, CI, GitHub release"]
```
