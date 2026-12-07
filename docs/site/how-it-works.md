# How it works

The vault is the source of truth. The Bridge turns it into one **State** message; the display
renders that State and sends back **Commands**. Music is the exception: the display talks to Music
Assistant itself, so it keeps working without the Bridge.

There can be more than one display. The board and the [desktop app](desktop-app.md) are both
plain MQTT clients of the broker, each with its own client id, and the Bridge does not know or
care how many are listening.

## Architecture

```mermaid
flowchart TB
    subgraph host["Computer with the vault"]
        obsidian["Obsidian + TaskNotes"]
        vault[("Vault<br/>meeting and daily notes")]
        bridge["Bridge<br/>(Python)"]
        keychain[("OS keychain")]
    end
    subgraph computer["Your computer (the same or another)"]
        desk["Desktop app<br/>NiceGUI window"]
        deskkey[("OS keychain")]
    end
    broker{{"MQTT broker"}}
    display["Desk display<br/>ESPHome + LVGL"]
    music["Music Assistant"]

    obsidian --- vault
    bridge -->|"HTTP on localhost"| obsidian
    obsidian -->|"signed webhooks"| bridge
    bridge -->|"reads, records time"| vault
    keychain -.->|"password, token"| bridge
    bridge <-->|"MQTT over TLS"| broker
    broker <-->|"MQTT over TLS"| display
    broker <-->|"MQTT over TLS"| desk
    deskkey -.->|"password"| desk
    display <-.->|"direct (planned)"| music
```

## Network

| From | To | Protocol | Default port |
| --- | --- | --- | --- |
| Bridge | MQTT broker | MQTT over TLS | 8883 |
| Display | MQTT broker | MQTT over TLS | 8883 |
| Desktop app | MQTT broker | MQTT over TLS | 8883 |
| Desktop app window | Desktop app page | HTTP, loopback | a free port |
| Bridge | TaskNotes | HTTP, loopback | set by `tasknotes.url` |
| TaskNotes | Bridge | HTTP webhooks, loopback | 8765 |

| Topic | Direction | Retained |
| --- | --- | --- |
| `focus/desk/state` | Bridge to displays | yes |
| `focus/desk/command` | displays to Bridge | no |
| `focus/desk/finished` | displays to Bridge | no |
| `focus/desk/bridge` | Bridge to displays (`online` / `offline`) | yes |
| `focus/desk/heartbeat` | Bridge to displays | no |

Every display subscribes to the same topics. A Command from either goes to the Bridge, which
republishes the State, so both displays always show the same thing.

The full message format is in the
[Bridge contract](https://github.com/dcode/heads-down/blob/main/docs/CONTRACT.md).

## A Pomodoro, start to finish

```mermaid
sequenceDiagram
    actor You
    participant Display
    participant Broker
    participant Bridge
    participant TaskNotes

    Bridge->>Broker: connect (will: offline)
    Bridge->>Broker: bridge = online, State = idle
    Broker->>Display: State
    You->>Display: tap a task
    Display->>Broker: Command start_pomodoro
    Broker->>Bridge: Command
    Bridge->>TaskNotes: start Pomodoro
    Bridge->>Broker: State = focus (ends_at)
    Broker->>Display: State
    Note over Display: counts down locally
    loop every few seconds
        Bridge->>TaskNotes: poll status
        Bridge->>Broker: heartbeat
    end
    TaskNotes->>Bridge: webhook pomodoro.completed
    Bridge->>Broker: State = break
    Broker->>Display: State
```

## Losing the Bridge

The display judges the **Link** to the Bridge itself:

```mermaid
stateDiagram-v2
    [*] --> offline
    offline --> live: connected, Bridge online
    live --> stale: nothing heard for 30 s
    stale --> live: State or heartbeat
    live --> offline: last will or broker lost
    stale --> offline: last will or broker lost
```

A countdown that ends while the Link is not `live` is not lost:

```mermaid
sequenceDiagram
    participant Display
    participant Broker
    participant Bridge
    participant TaskNotes
    participant Vault

    Note over Bridge: Bridge goes away
    Broker->>Display: bridge = offline (last will)
    Note over Display: countdown runs out
    Display->>Broker: Finished (QoS 1)
    Note over Broker: held for the Bridge's session
    Bridge->>Broker: reconnect
    Broker->>Bridge: Finished
    Bridge->>TaskNotes: any Session for that interval?
    alt no Session
        Bridge->>Vault: add a time entry to the task note
    end
```

With two displays, both may report the same Pomodoro. Their start times can differ by a moment,
so the Bridge treats a time entry it already wrote on that Task, overlapping the interval, as
covering it:

```mermaid
sequenceDiagram
    participant Board
    participant App as Desktop app
    participant Broker
    participant Bridge
    participant Vault

    Note over Board,App: Link not live, both count down
    Board->>Broker: Finished (started 10:00:00)
    App->>Broker: Finished (started 10:00:01)
    Bridge->>Broker: reconnect
    Broker->>Bridge: both Finished messages
    Bridge->>Vault: time entry for the first
    Note over Bridge: the second overlaps it: skipped
```

## Inside the desktop app

The [desktop app](desktop-app.md) keeps the display rules in plain Python, apart from drawing, so
they are tested without a window.

```mermaid
flowchart TB
    broker{{"MQTT broker"}}
    subgraph app["heads-down-desk (one process)"]
        deskapp["DeskApp<br/>MQTT session, 1 s tick,<br/>reconnects every 5 s"]
        display["Display<br/>Link, countdowns, Page choice,<br/>Finished messages"]
        ui["Page<br/>NiceGUI, 1024 × 600 canvas"]
        saved[("desk-countdown.json")]
    end
    window["Native window<br/>pywebview"]
    placement[("desk-window.json")]

    broker <-->|"State, status, heartbeat /<br/>Commands, Finished"| deskapp
    deskapp -->|"messages, time"| display
    display -->|"Screen"| ui
    ui -->|"clicks, arrow keys"| deskapp
    deskapp <--> saved
    ui <-->|"HTTP + websocket on 127.0.0.1"| window
    window <--> placement
```

`DeskApp` feeds each message to `Display`, which turns the last State and the time into a
`Screen`: which Page is up and what it shows. The page only draws that Screen. The countdown in
progress and unsent Finished messages are saved, so quitting loses neither; the window's size,
position and always-on-top are kept apart from them.
