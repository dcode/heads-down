# Display firmware (ESPHome + LVGL)

The display runs ESPHome with LVGL on a Waveshare ESP32-P4-WIFI6-Touch-LCD-7B
(1024 × 600). The UI lives in one shared file, so the same pages run on the
board and in a desktop simulator.

| File | What it is |
| --- | --- |
| `ui.yaml` | All LVGL pages, fonts, colours and UI logic. Hardware-agnostic. |
| `esphome-overrides.txt` | Intel-Mac dependency pins that `python -m heads_down.sim` passes to `uvx --overrides`. |
| `components/sdl_tap/` | Simulator-only touchscreen, so quick clicks and trackpad taps register. |
| `sim.yaml` | Desktop simulator: `host` platform with an SDL window and mouse-as-touch. |
| `device.yaml` | The real board: MIPI DSI panel, GT911 touch, Wi-Fi through the C6, MQTT over TLS. |
| `secrets.example.yaml` | Template for the untracked `secrets.yaml` that `device.yaml` reads. |

## Run the simulator

Needs SDL2 (`brew install sdl2`, or `sdl2-compat`) and the Xcode command-line tools.

From anywhere in the repo:

```sh
uv run python -m heads_down.sim                  # build and open the simulator
uv run python -m heads_down.sim --compile-only   # build only
uv run python -m heads_down.sim --clean          # clear ESPHome's build cache first
uv run python -m heads_down.sim -- --no-logs     # anything after -- goes to esphome
```

The command runs a pinned ESPHome (`2026.11.2`) through `uvx` in its own
environment, so ESPHome never becomes a dependency of the bridge. Use
`--esphome VERSION` or the `HEADS_DOWN_ESPHOME` environment variable to try
another release. It warns if `sdl2-config` isn't on your PATH.

A 1024 × 600 window opens. Mouse clicks act as touches; click and drag
sideways to swipe. The first build takes a few minutes; later ones are quick.

The simulator adds a small **"sim: next screen ›"** pill at the top that steps
through every page. On the real board the bridge decides which mode page is
showing, so that pill exists only in `sim.yaml`.

## Pages

| Page id | Screen | Shown when |
| --- | --- | --- |
| `page_focus` | Countdown ring, task, Pause/Resume | A Pomodoro is running |
| `page_break` | Break ring, nudge, up next, Skip break | A break is running |
| `page_agenda` | Today's meetings and time blocks, "now" line | Idle (swipe page 1) |
| `page_tasks` | Today's tasks; tap one to start a Pomodoro | Idle (swipe page 2) |
| `page_now_playing` | Music Assistant player: art, track, transport, volume | Idle (swipe page 3) |
| `page_meeting_soon` | Meeting title and countdown; Pause for meeting / Not now | 5 min before a meeting |
| `page_after` | "Start a new Pomodoro on …?" | A meeting's end time passes |
| `page_disconnected` | Bridge offline | The `disconnected` Mode |

### Gestures

- **Swipe sideways** between the idle Pages (and from the disconnected clock to Now playing).
- **Look away from the timer:** on the focus or Break Page, swipe up starting on the bottom edge
  (the 40 px strip with the handle; at least 60 px up, more up than sideways). The idle Pages show
  while the countdown keeps running, with a countdown chip at the bottom; tap the chip to go back.
  Nothing is sent to the Bridge. Any Mode change returns to that Mode's Page by itself, and Task
  rows don't start a Pomodoro while looking away. In the simulator, drag up from the bottom edge.
- **Hold Pause to stop:** holding Pause (or Resume) for about a second opens "Stop this
  Pomodoro?" with Keep going and Stop and log; Stop and log sends `stop_pomodoro`. Like Pause, it
  works only while the Link is live, and the pop-up closes if the Mode changes. A quick tap still
  pauses or resumes.

## Drive it with the fake Bridge

ESPHome's `host` platform has no `mqtt` component, so the simulator talks to a fake Bridge over
local HTTP instead, carrying the contract's State and Command JSON unchanged (see
[DESIGN.md](../docs/DESIGN.md)). In one terminal:

```sh
uv run python -m heads_down.sim_bridge                # serves 127.0.0.1:8766, starts idle
uv run python -m heads_down.sim_bridge --mode focus   # or start in any Mode
```

Then run `uv run python -m heads_down.sim` in another. Type `mode meeting-soon` (any Mode name) in the
bridge terminal to force a Mode. Taps send Commands to the bridge, which moves through the Modes
like the real one: tap a task to start a Pomodoro, then Pause, Resume; a Pomodoro runs into a Break
and then idle. Each Command it receives is printed.

The UI follows the State's Mode, counts down locally from `ends_at`, and sends `start_pomodoro`,
`pause`, `resume`, `stop_pomodoro` (holding Pause, then "Stop and log"), `dismiss` (from the
after-meeting "No, show agenda"), `not_now` (from the meeting-soon "Not now") and `skip_break` (the
"Skip break" button, shown only while the State has `skip_break_allowed`). Every button sends a
Command, except the look-away chip.

Simulate a Link loss by typing `link offline` (the retained status says offline), `link silent` (no
State or heartbeat; the display goes `stale` after 30 s) or `link live`. Stopping the bridge
process is the display's own broker loss. A Finished message the display sends is printed as
`finished {...}`; the fake Bridge accepts it even while pretending to be offline, as the broker's
persistent session would.

To drive it from your own script, serve the same routes: `GET /state` returns a State (503 means
the Bridge is offline, 204 means silence) and `POST /command` and `POST /finished`
accept a Command and a Finished message.

### The fake Bridge over MQTT

For a display that speaks MQTT, such as the desktop app, run the fake Bridge as an MQTT client of
the fake broker. It needs no vault, and the simulator can watch the same State at the same time:

```sh
hatch run sim-broker            # MQTT on localhost:8883, HTTP for the simulator on 8766
hatch run sim-bridge --mqtt     # connects with the fake broker's CA, as client heads-down-sim-bridge
hatch run sim                   # optional
```

It publishes `online` (retained, with an `offline` last will), the State (retained) when it changes
and with every heartbeat, and the heartbeat every 10 s, and it takes Commands and Finished
messages, printing each one. The same `mode` and `link` commands work: `link offline` publishes the
retained `offline` status, `link silent` stops the State and heartbeats, and `link live` brings
them back. `--broker-host`, `--broker-port` and `--ca-file` point it at another broker.

## Build and flash the board

Copy `secrets.example.yaml` to `secrets.yaml` (untracked) and fill in Wi-Fi, time zone, OTA
password and the broker. Then, from `display/`, with the board on USB:

```sh
uvx --python 3.13 --from esphome==2026.11.2 --overrides esphome-overrides.txt \
  esphome run device.yaml                 # build, flash, then follow the log
```

After the first flash, `esphome run` can also update the board over Wi-Fi. Pins and versions are
explained in `device.yaml`'s comments. Don't use ESPHome 2026.11.0, which broke Wi-Fi through an
older C6 firmware. ESPHome stops supporting Intel Macs by 2027.6, so build on an Apple Silicon Mac
or in a Linux container after that.

Before the first flash, back up the factory firmware with `esptool read-flash 0 0x2000000` so the
launcher demo can be restored.

## Current state

- All eight pages render real State and send Commands in the simulator.
- `ui.yaml` expects the including config to define the script `transmit_command` and to call the
  script `apply_state` with each State JSON document. `device.yaml` does both over MQTT.
- The Link (`live`, `stale`, `offline`) is derived in `ui.yaml` from three reports the including
  config makes: `link_broker(up)`, `link_bridge_status(online)` and `link_heard` (a State or
  heartbeat arrived). A badge shows in the top-right corner whenever it is not `live`; a running
  countdown keeps its Page; Pause, Resume and starting a Pomodoro are disabled (every Command is
  held back); with nothing counting down the display shows `page_disconnected` (clock and a
  "bridge offline" banner, swipe for now playing). A countdown that ends while the Link is not
  `live` is sent through the script `transmit_finished` (a Finished message). The display boots on
  the disconnected Page until the first State arrives.
- `ui.yaml` also needs the including config to define the script `transmit_finished`. `device.yaml`
  maps it to `focus/desk/finished` at QoS 1.
- The agenda renders at most five entries; the now-playing page is still sample data.
- `ui.yaml` calls the including config's `play_cue` with `start` (a Pomodoro begins) or `end` (a
  countdown reaches zero). The board plays a tune on its speaker; the simulator logs `Cue: …`.
- Fonts come from Google Fonts at build time: Roboto Condensed for text,
  Material Icons for glyphs.

## Using the real Bridge with the simulator

Until the board arrives, the simulator can stand in for it. The fake broker speaks MQTT (over TLS,
with a throwaway CA in `~/.config/heads-down/sim/`) to the real Bridge and HTTP to the simulator.
Run it **instead of** the fake Bridge, each command in its own terminal:

```sh
hatch run sim-broker                                         # prints the [mqtt] settings to use
uv run heads-down --config ~/.config/heads-down/sim.toml # the real Bridge
hatch run sim
```

`sim.toml` is a copy of your Bridge config with the printed `[mqtt]` table. The Bridge reads
`mqtt-password` from the keychain; the fake broker accepts any value, so keep an existing one and
otherwise run `keyring set heads-down mqtt-password`. The Bridge works on your real vault and
TaskNotes, so taps in the simulator start and pause real Pomodoros.

Other MQTT clients can connect to the same port alongside the Bridge, such as a second display
with its own client id, using the same CA file and any user name and password. The desktop app is
one; [desk/README.md](../desk/README.md) has the commands to run it next to the real Bridge.

### The real board with the fake broker

The board on Wi-Fi can connect to the fake broker too, before a real broker is set up. Start it
in LAN mode:

```sh
hatch run sim-broker --lan       # or --lan-ip 192.0.2.10 if the detected address is wrong
```

It listens for MQTT on every interface (`--host ADDRESS` picks one), keeps the simulator's HTTP
on loopback, and prints, after the Bridge's `[mqtt]` table, what the board needs: this machine's
LAN address and the CA file. The server certificate is issued again from the same CA when it does
not yet name that address, so a Bridge or desktop app that trusts the CA needs no change. In
`display/secrets.yaml` set:

```yaml
mqtt_host: "192.0.2.10"   # the printed LAN address
mqtt_ca: |                # the contents of the printed CA file (~/.config/heads-down/sim/ca.pem)
  -----BEGIN CERTIFICATE-----
  ...
  -----END CERTIFICATE-----
```

The printed output includes this block ready to paste. `mqtt_username` and `mqtt_password` can be
anything. The certificate also names this machine's `.local` name, which can be used as
`mqtt_host` instead. macOS may ask whether Python may accept incoming connections; allow it.

**LAN mode exposes an unauthenticated broker to the local network:** anyone on it can connect
with any user name and password and read or publish every topic. Use it on a network you trust
and stop the broker when you are done.
