# heads-down

_A heads-up display for heads-down work._

A small desk touchscreen that shows **one thing at a time**. A Python program called the
**Bridge** reads your [Obsidian](https://obsidian.md) vault, decides what the desk should show and
sends it to the display over MQTT.

![A running Pomodoro: a countdown ring and the current task](assets/screenshots/focus.png)

- **While you focus** it shows only the timer and the task.
- **Before a meeting** it breaks in, and you decide whether to pause.
- **When idle** it shows the day's agenda, your tasks and a music player.

!!! note "Project status"

    The Bridge is written and tested against fakes. The firmware for the real board is not written
    yet, so today the display runs as a [desktop simulator](development.md). All screenshots on
    this site are captured from it, with sample data.

## What you need

| Part | Notes |
| --- | --- |
| Obsidian with [TaskNotes](https://tasknotes.dev) | Its HTTP API turned on |
| An MQTT broker with TLS | Mosquitto, for example |
| A computer that holds the vault | Runs the Bridge |
| Waveshare ESP32-P4 7" touchscreen | Firmware still to come |

Continue with [Using the display](using.md) or [Setting up](setup.md).
