# How it works

The vault is the source of truth. The Bridge turns it into one **State** message; the display
renders that State and sends back **Commands**. Music is the exception: the display talks to Music
Assistant itself, so it keeps working without the Bridge.

## Architecture

```mermaid
flowchart TB
    subgraph host["Computer with the vault"]
        obsidian["Obsidian + TaskNotes"]
        vault[("Vault<br/>meeting and daily notes")]
        bridge["Bridge<br/>(Python)"]
        keychain[("OS keychain")]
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
    display <-.->|"direct (planned)"| music
```

## Network

| From | To | Protocol | Default port |
| --- | --- | --- | --- |
| Bridge | MQTT broker | MQTT over TLS | 8883 |
| Display | MQTT broker | MQTT over TLS | 8883 |
| Bridge | TaskNotes | HTTP, loopback | set by `tasknotes.url` |
| TaskNotes | Bridge | HTTP webhooks, loopback | 8765 |

| Topic | Direction | Retained |
| --- | --- | --- |
| `focus/desk/state` | Bridge to display | yes |
| `focus/desk/command` | display to Bridge | no |
| `focus/desk/finished` | display to Bridge | no |
| `focus/desk/bridge` | Bridge to display (`online` / `offline`) | yes |
| `focus/desk/heartbeat` | Bridge to display | no |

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
