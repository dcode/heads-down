# Build the desktop display with NiceGUI, as a separate workspace package

The desktop app (spec #17) is a second display on the Bridge contract, in a native window. It is
built with NiceGUI in native mode (a pywebview window around NiceGUI's local web server) and lives
in `desk/` as its own package, `heads-down-desk`, a member of a uv workspace whose root is the
Bridge. It depends on the Bridge package for the contract types, MQTT settings, the MQTT client
and keychain access; the Bridge does not depend on it. The maintainer chose NiceGUI, and a check
confirmed that it installs and opens a native window on Python 3.14.

## Considered Options

- **Inside the Bridge package**: one package to build, but NiceGUI, FastAPI, uvicorn and
  pywebview (with pyobjc on macOS) would become Bridge dependencies, against
  [ADR 0001](0001-keep-bridge-dependencies-lean.md).
- **A separate repository**: keeps the dependency lists apart, but the contract and the harness
  would have to be published or copied, and the two displays' rules would drift.
- **A GUI toolkit drawing natively (Qt, Tk)**: no web server, but either a large compiled
  dependency or a poor fit for a fixed 1024 × 600 canvas that scales as a whole.

## Consequences

- The Bridge's dependency list does not change. CI checks that the Bridge wheel alone does not
  install NiceGUI, and that the app's wheel installs beside it.
- The root dev group depends on the app, so `uv sync` installs it and one `uv run pytest` runs
  both packages' tests under the same 100% branch coverage gate. The app's tests in `desk/tests`
  reuse the Bridge harness in `tests/harness`.
- The window's web server binds to `127.0.0.1` on a free port, never to other interfaces.
- The display rules live again in plain Python (`heads_down_desk.display`), separate from
  NiceGUI; the contract document and the tests keep them in step with the board.
- **Testing (checked first, in #20):** NiceGUI's simulated user works with the harness's fake
  clock and with coverage. It runs in the test's event loop with no browser or window, so the
  app's own loops, which sleep on the injected clock, move when a test advances it, and code run
  by clicks and background tasks is measured. Two things follow. `ui.timer` sleeps on real time,
  so the app never uses it: it re-derives the Screen in its own loop on the injected clock.
  NiceGUI's `user_simulation` resets the app before calling `ui.run`, dropping startup handlers
  registered earlier, so the tests use a small copy of it (`desk/tests/desk_harness.py`) that
  registers the app in between. The fallback the spec allowed (a plain model of the screen with a
  hand-checked drawing layer) was not needed.
- The native window runs in a separate process that tests never start; it is checked by hand.
