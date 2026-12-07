# heads-down

_A heads up display for heads down work._

## What is it?

A desk touchscreen that shows one thing at a time.

- **During a Pomodoro** it shows only the timer and the current task.
- **Five minutes before a meeting** it breaks in, and you decide whether to
  pause.
- **When idle** it shows the day's agenda, a task list and a Music Assistant
  player.

A Python **bridge** reads an Obsidian vault ([TaskNotes](https://tasknotes.dev)
plus meeting and daily notes), decides what the desk should show, and publishes
it over MQTT. The display is an ESPHome and LVGL firmware that renders that
state. The same display also runs as a desktop app, in a window on your
computer, next to the board or instead of it.

## Status

Early. The Bridge and the MQTT contract are written and tested against fakes. The firmware for the
real board is not, so the display runs as a desktop simulator or as the desktop app
([`desk/`](desk/README.md)) for now.

**Documentation:** <https://dcode.github.io/heads-down/>

## How it fits together

```text
Obsidian vault ──▶ bridge ──MQTT──▶ display (ESP32-P4, 1024 × 600)
  TaskNotes API       │  focus/desk/state          │
  meeting notes       ◀──────────────────────────  │ focus/desk/command
  daily notes         │                            └─▶ Music Assistant (directly)
                      └──MQTT──▶ desktop app (same contract, its own client id)
```

The vault is the source of truth. The bridge publishes one state snapshot; the
display counts down locally from an `ends_at` timestamp. Music bypasses the
bridge, so it keeps working if the bridge is offline. See the [decision
records](docs/adr/) for why.

## Layout

| Path | What |
| --- | --- |
| `src/heads_down/` | The bridge and the `python -m heads_down.sim` simulator launcher |
| `desk/` | The desktop app: the display in a native window (NiceGUI). See [desk/README.md](desk/README.md) |
| `display/` | ESPHome + LVGL firmware: shared UI, simulator and (later) device config. See [display/README.md](display/README.md) |
| `tests/` | Tests for the Bridge, and the harness the desktop app's tests share |
| `GLOSSARY.md` | The project's vocabulary: Mode, Page, Link, Pomodoro, Session and more |
| `docs/adr/` | Architecture decision records |
| `docs/agents/` | Issue tracker, triage labels and domain-doc config for coding agents |

## Development

Needs [uv](https://docs.astral.sh/uv/) and Python 3.14.

```sh
uv sync                 # install the project and dev tools
uv run pytest           # tests, with coverage
uv run ruff check       # lint
uv run ty check         # type check (warnings are errors)
uv run pre-commit run --all-files   # every hook
uv run heads-down       # run the bridge (see config.example.toml)
uv run python -m heads_down.sim   # build and open the display simulator
uv run heads-down-desk  # open the desktop app (see desk/README.md)
hatch run screenshots desk   # recapture the desktop app's screenshots for the docs
```

The simulator needs SDL2 and the Xcode command-line tools; see
[display/README.md](display/README.md).

## Running the Bridge at login (macOS)

A launchd user agent starts the Bridge at login and restarts it if it exits with an error
(at most once every 30 seconds). The agent definition holds only the command line. Secrets stay in
the keychain, which the Bridge reads itself, so nothing sensitive is written to disk.

```sh
uv run heads-down install-agent      # write ~/Library/LaunchAgents/<label>.plist and load it
uv run heads-down agent-status       # exit code 0 if loaded, 1 if not
uv run heads-down uninstall-agent    # unload it and delete the plist
```

`install-agent` uses the default config file, or `--config PATH`, and must be run again if the
`heads-down` command moves. Logs go to `~/Library/Logs/heads-down/bridge.log`. Store the keychain
secrets first (see `config.example.toml`), and allow the Bridge access to them when macOS asks.

Work is tracked in [GitHub issues](https://github.com/dcode/heads-down/issues).

## Releasing

Releases are GitHub releases only. Bump the version with `hatch version minor|patch|major`, commit,
tag `v<version>` on that commit and push the tag. CI checks that the tag matches `__version__`.

## License

See [LICENSE](LICENSE).
