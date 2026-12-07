#!/usr/bin/env python3
# /// script
# requires-python = ">=3.14"
# dependencies = ["pillow", "pyobjc-framework-Quartz"]
# ///
"""Capture the documentation's screenshots from the display simulator (macOS only).

Each shot starts the fake Bridge in one Mode, runs the compiled simulator and captures its window,
even if other windows cover it. The terminal needs the Screen Recording permission.

Usage::

    hatch run screenshots                 # build the simulator, then capture every screen
    hatch run screenshots focus break     # only these
"""

import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import Quartz  # ty: ignore[unresolved-import] - declared in the script metadata above
from PIL import Image  # ty: ignore[unresolved-import] - declared in the script metadata above

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "site" / "assets" / "screenshots"
PROGRAM = ROOT / "display/.esphome/build/heads-down-sim/.pioenvs/heads-down-sim/program"
SIZE = (1024, 600)
SETTLE_S = 8.0


@dataclass(frozen=True, slots=True)
class Shot:
    """One screenshot: the fake Bridge's Mode (None for no Bridge) and how far to swipe."""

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


def window_id(pid: int) -> int:
    """Return the id of the window owned by a process."""
    options = Quartz.kCGWindowListOptionOnScreenOnly
    for window in Quartz.CGWindowListCopyWindowInfo(options, 0):
        if window["kCGWindowOwnerPID"] == pid:
            return int(window["kCGWindowNumber"])
    msg = "The simulator opened no window."
    raise RuntimeError(msg)


def capture(pid: int, target: Path) -> None:
    """Capture a process's window without its title bar, at the display's own size."""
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


def main(names: list[str]) -> int:
    """Build the simulator and capture the named shots, or all of them."""
    chosen = [shot for shot in SHOTS if not names or shot.name in names]
    if unknown := set(names) - {shot.name for shot in SHOTS}:
        print(f"Unknown shots: {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    build = ["uv", "run", "python", "-m", "heads_down.sim", "--compile-only"]
    subprocess.run(build, cwd=ROOT, check=True)
    OUT.mkdir(parents=True, exist_ok=True)
    for shot in chosen:
        take(shot)
        print(f"captured {shot.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
