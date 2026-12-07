#!/usr/bin/env python3
# /// script
# requires-python = ">=3.14"
# dependencies = ["pillow", "playwright", "pyobjc-framework-Quartz; sys_platform == 'darwin'"]
# ///
"""Capture the documentation's screenshots from the display simulator and the desktop app.

**Board shots** (macOS only) each start the fake Bridge in one Mode, run the compiled simulator
and capture its window, even if other windows cover it. The terminal needs the Screen Recording
permission.

**Desk shots** (`desk-*`) run the fake broker, the fake Bridge over MQTT and the real desktop app,
serving its page to a headless Chromium at 1024 x 600 instead of a native window
(`scripts/desk_page.py`), and step the fake Bridge through every Mode from its console. Nothing
is drawn on screen and no permission is needed. The fake broker's certificates and the app's
settings and saved files live in a temporary directory. The fake Bridge and the app run in a time
zone picked so the local time is 11:40, inside the sample agenda, whatever the real time.

Usage::

    hatch run screenshots                 # build the simulator, then capture every screen
    hatch run screenshots focus break     # only these
    hatch run screenshots board           # every board shot
    hatch run screenshots desk            # every desktop-app shot (no simulator build)

Desk shots use Playwright's Chromium if it is installed
(``uv run --with playwright playwright install chromium``), else Google Chrome.
"""

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "site" / "assets" / "screenshots"
PROGRAM = ROOT / "display/.esphome/build/heads-down-sim/.pioenvs/heads-down-sim/program"
SIZE = (1024, 600)
SETTLE_S = 8.0
DESK_SETTLE_S = 2.5
"""Long enough for the fake Bridge's and the app's one-second ticks to show a change."""
LOCAL_TIME = (11, 40)
"""The local time of day for desk shots: inside the fake Bridge's sample agenda."""
MINUTES_PER_DAY = 24 * 60
STARTUP_S = 60.0


@dataclass(frozen=True, slots=True)
class Shot:
    """One board screenshot: the fake Bridge's Mode (None for no Bridge) and how far to swipe."""

    name: str
    mode: str | None
    swipes: int = 0


SHOTS = (
    Shot("focus", "focus"),
    Shot("break", "break"),
    Shot("meeting-soon", "meeting-soon"),
    Shot("after-meeting", "after-meeting"),
    Shot("idle-agenda", "idle"),
    Shot("idle-tasks", "idle", 1),
    Shot("idle-now-playing", "idle", 2),
    Shot("disconnected", None),
)


@dataclass(frozen=True, slots=True)
class DeskShot:
    """One desktop-app screenshot, taken after the steps that lead to it.

    Attributes:
        name: The file name, without `.png`.
        console: Lines typed at the fake Bridge's console, each followed by a pause.
        keys: Keys pressed in the page afterwards.
        click: Text of a button clicked afterwards.
    """

    name: str
    console: tuple[str, ...] = ()
    keys: tuple[str, ...] = ()
    click: str | None = None


DESK_SHOTS = (
    DeskShot("desk-idle-agenda", ("link live", "mode idle")),
    DeskShot("desk-idle-tasks", keys=("ArrowRight",)),
    DeskShot("desk-idle-now-playing", keys=("ArrowRight",)),
    DeskShot("desk-focus", ("mode focus",)),
    DeskShot("desk-focus-paused", click="Pause"),
    DeskShot("desk-break", ("mode break",)),
    DeskShot("desk-meeting-soon", ("mode meeting-soon",)),
    DeskShot("desk-after-meeting", ("mode after-meeting",)),
    DeskShot("desk-disconnected", ("mode idle", "link offline")),
    DeskShot("desk-focus-offline", ("link live", "mode focus", "link offline")),
)
"""In order: each shot starts from where the one before left the fake Bridge and the page."""

GROUPS = {
    "board": tuple(shot.name for shot in SHOTS),
    "desk": tuple(shot.name for shot in DESK_SHOTS),
}


def window_id(pid: int) -> int:
    """Return the id of the window owned by a process."""
    import Quartz  # noqa: PLC0415 - macOS only, and only for board shots

    options = Quartz.kCGWindowListOptionOnScreenOnly
    for window in Quartz.CGWindowListCopyWindowInfo(options, 0):
        if window["kCGWindowOwnerPID"] == pid:
            return int(window["kCGWindowNumber"])
    msg = "The simulator opened no window."
    raise RuntimeError(msg)


def capture(pid: int, target: Path) -> None:
    """Capture a process's window without its title bar, at the display's own size."""
    from PIL import Image  # noqa: PLC0415 - only board shots need it

    with tempfile.TemporaryDirectory() as directory:
        raw = Path(directory) / "window.png"
        command = ["screencapture", "-x", "-o", f"-l{window_id(pid)}", str(raw)]
        subprocess.run(command, check=True)
        with Image.open(raw) as image:
            height = round(image.width * SIZE[1] / SIZE[0])
            content = image.crop((0, image.height - height, image.width, image.height))
            content.convert("RGB").resize(SIZE, Image.Resampling.LANCZOS).save(
                target, optimize=True
            )


def take(shot: Shot) -> None:
    """Run the fake Bridge and the simulator for one shot and save it."""
    swipes = str(shot.swipes)
    env = os.environ | {"HEADS_DOWN_SIM_SCREENSHOT": "1", "HEADS_DOWN_SIM_SWIPES": swipes}
    processes: list[subprocess.Popen[bytes]] = []
    devnull = subprocess.DEVNULL
    quiet = {"stdin": devnull, "stdout": devnull, "stderr": devnull}
    try:
        if shot.mode is not None:
            command = ["uv", "run", "python", "-m", "heads_down.sim_bridge", "--mode", shot.mode]
            processes.append(subprocess.Popen(command, cwd=ROOT, **quiet))
            time.sleep(1.5)
        processes.append(subprocess.Popen([str(PROGRAM)], env=env, **quiet))
        time.sleep(SETTLE_S)
        capture(processes[-1].pid, OUT / f"{shot.name}.png")
    finally:
        for process in reversed(processes):
            process.terminate()
            process.wait(timeout=10)


def free_port() -> int:
    """Return a TCP port that is free on the loopback interface right now."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def pinned_zone(now: datetime) -> str:
    """Return a POSIX `TZ` value in which `now` reads as `LOCAL_TIME`, to the minute."""
    target = LOCAL_TIME[0] * 60 + LOCAL_TIME[1]
    offset = (target - (now.hour * 60 + now.minute)) % MINUTES_PER_DAY
    if offset > MINUTES_PER_DAY // 2:
        offset -= MINUTES_PER_DAY
    sign = "-" if offset >= 0 else "+"  # POSIX offsets are west of UTC: the opposite sign
    hours, minutes = divmod(abs(offset), 60)
    return f"HDS{sign}{hours:02d}:{minutes:02d}"


def wait_for_line(stream: IO[str], marker: str) -> None:
    """Read `stream` until a line contains `marker`, or fail if it ends first."""
    for line in stream:
        if marker in line:
            return
    msg = f"exited before printing {marker!r}"
    raise RuntimeError(msg)


def wait_for_page(url: str) -> None:
    """Poll `url` until it answers, or fail after `STARTUP_S`."""
    deadline = time.monotonic() + STARTUP_S
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2):  # noqa: S310 - a loopback http URL
                return
        except OSError:
            time.sleep(0.5)
    msg = f"the desktop app did not serve {url}"
    raise RuntimeError(msg)


def take_desk(chosen: set[str]) -> None:
    """Run the fake broker, the fake Bridge and the app, and capture the chosen desk shots."""
    from playwright.sync_api import Error, sync_playwright  # noqa: PLC0415 - desk shots only

    with ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        mqtt_port, http_port, page_port = free_port(), free_port(), free_port()
        certs = directory / "certs"
        ca = certs / "ca.pem"
        config = directory / "desk.toml"
        config.write_text(
            f'[mqtt]\nhost = "localhost"\nport = {mqtt_port}\nusername = "desk"\nca_file = "{ca}"\n'
        )
        env = os.environ | {"TZ": pinned_zone(datetime.now(UTC))}

        def start(
            *command: str, stdin: int = subprocess.DEVNULL, stdout: int = subprocess.PIPE
        ) -> subprocess.Popen[str]:
            """Start a project command, stopped on the way out; read output with `wait_for_line`."""
            process = subprocess.Popen(
                ["uv", "run", "python", *command],  # noqa: S607 - uv from PATH, as `main` runs it
                cwd=ROOT,
                env=env,
                stdin=stdin,
                stdout=stdout,
                stderr=subprocess.STDOUT,
                text=True,
            )
            stack.callback(process.wait, timeout=10)
            stack.callback(process.terminate)
            return process

        broker = start(
            "-m",
            "heads_down.sim_broker",
            f"--mqtt-port={mqtt_port}",
            f"--http-port={http_port}",
            f"--cert-dir={certs}",
        )
        assert broker.stdout is not None  # noqa: S101 - piped in start
        wait_for_line(broker.stdout, "Fake broker ready")
        bridge = start(
            "-m",
            "heads_down.sim_bridge",
            "--mqtt",
            f"--broker-port={mqtt_port}",
            f"--ca-file={ca}",
            stdin=subprocess.PIPE,
        )
        assert bridge.stdin is not None  # noqa: S101 - piped above
        assert bridge.stdout is not None  # noqa: S101 - piped in start
        wait_for_line(bridge.stdout, "fake Bridge on")
        page = ("scripts/desk_page.py", f"--port={page_port}", f"--config={config}")
        start(*page, stdout=subprocess.DEVNULL)
        url = f"http://127.0.0.1:{page_port}/"
        wait_for_page(url)

        chromium = stack.enter_context(sync_playwright()).chromium
        try:
            browser = chromium.launch()
        except Error:  # Playwright's own Chromium is not installed: use Google Chrome
            browser = chromium.launch(channel="chrome")
        stack.callback(browser.close)
        tab = browser.new_page(viewport={"width": SIZE[0], "height": SIZE[1]})
        tab.goto(url)
        tab.wait_for_load_state("networkidle")
        for shot in DESK_SHOTS:
            for line in shot.console:
                bridge.stdin.write(line + "\n")
                bridge.stdin.flush()
                time.sleep(DESK_SETTLE_S)
            for key in shot.keys:
                tab.keyboard.press(key)
            if shot.click is not None:
                tab.get_by_role("button", name=shot.click, exact=True).click()
                tab.mouse.move(0, 0)  # no hover highlight in the shot
            time.sleep(DESK_SETTLE_S)
            if shot.name in chosen:
                tab.screenshot(path=OUT / f"{shot.name}.png")
                print(f"captured {shot.name}")


def main(names: list[str]) -> int:
    """Capture the named shots or groups, or all of them; build the simulator if needed."""
    wanted = {name for word in names for name in GROUPS.get(word, (word,))}
    if unknown := wanted - set(GROUPS["board"]) - set(GROUPS["desk"]):
        print(f"Unknown shots: {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    chosen = [shot for shot in SHOTS if not names or shot.name in wanted]
    OUT.mkdir(parents=True, exist_ok=True)
    if chosen:
        build = ["uv", "run", "python", "-m", "heads_down.sim", "--compile-only"]
        subprocess.run(build, cwd=ROOT, check=True)
    for shot in chosen:
        take(shot)
        print(f"captured {shot.name}")
    desk = {name for name in GROUPS["desk"] if not names or name in wanted}
    if desk:
        take_desk(desk)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
