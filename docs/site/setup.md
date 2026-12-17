# Setting up

!!! warning "Early days"

    The Bridge has not yet been run against a wide range of real setups, and the board firmware is
    not written. Expect rough edges.

## 1. Install

You need [uv](https://docs.astral.sh/uv/); it fetches Python 3.14 for you.

```sh
git clone https://github.com/dcode/heads-down
cd heads-down
uv sync
```

## 2. Prepare your vault

**Meetings** are notes tagged `meeting` with this frontmatter. `cancelled: true` or
`response: declined` hides one. Without `end`, a meeting lasts 30 minutes.

```yaml
---
title: Sprint planning
date: 2026-01-05
start: 2026-01-05T10:30
end: 2026-01-05T11:00
tags: [meeting]
---
```

**Time blocks** live under `timeblocks` in the day's daily note, with `HH:MM` times. The Bridge finds
the daily note the way TaskNotes does: from the Periodic Notes plugin's daily note settings if you
use it, otherwise from Obsidian's Daily notes settings. If today's note can't be found, the Bridge
logs its expected path once a day; set `daily_note_folder` and `daily_note_format` under `[vault]`
to point it elsewhere.

**Tasks** come from TaskNotes. Turn on its HTTP API and copy the token.

## 3. Configure the Bridge

Copy [`config.example.toml`](https://github.com/dcode/heads-down/blob/main/config.example.toml) to
`~/.config/heads-down/config.toml` and edit the broker, TaskNotes URL and vault path.

Secrets go in the OS keychain, never in the file:

```sh
uv run keyring set heads-down mqtt-password
uv run keyring set heads-down tasknotes-token
```

## 4. Run it

```sh
uv run heads-down
```

On macOS you can start it at login:

```sh
uv run heads-down install-agent
uv run heads-down agent-status
uv run heads-down uninstall-agent
```

Logs go to `~/Library/Logs/heads-down/bridge.log`.

## No board yet?

Run the [desktop app](desktop-app.md) as your display, or run your real Bridge against the
simulator: see [the real Bridge with the simulator](development.md#the-real-bridge-with-the-simulator).
