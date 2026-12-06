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
state.

## Status

Early. The display UI is built and runs in a desktop simulator with sample data.
The bridge, the MQTT contract and the firmware for the real board are not
written yet.

## How it fits together

```text
Obsidian vault ──▶ bridge ──MQTT──▶ display (ESP32-P4, 1024 × 600)
  TaskNotes API       │  focus/desk/state          │
  meeting notes       ◀──────────────────────────  │ focus/desk/command
  daily notes                                      └─▶ Music Assistant (directly)
```

The vault is the source of truth. The bridge publishes one state snapshot; the
display counts down locally from an `ends_at` timestamp. Music bypasses the
bridge, so it keeps working if the bridge is offline. See the [decision
records](docs/adr/) for why.

## Layout

| Path | What |
| --- | --- |
| `src/heads_down/` | The bridge and the `heads-down-sim` simulator launcher |
| `display/` | ESPHome + LVGL firmware: shared UI, simulator and (later) device config. See [display/README.md](display/README.md) |
| `tests/` | Tests for the Python code |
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
uv run heads-down-sim   # build and open the display simulator
```

The simulator needs SDL2 and the Xcode command-line tools; see
[display/README.md](display/README.md).

Work is tracked in [GitHub issues](https://github.com/dcode/heads-down/issues).

## Releasing

Releases are GitHub releases only. Bump the version with `hatch version minor|patch|major`, commit,
tag `v<version>` on that commit and push the tag. CI checks that the tag matches `__version__`.

## License

See [LICENSE](LICENSE).
