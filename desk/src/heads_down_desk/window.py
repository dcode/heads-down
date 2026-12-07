"""The native window: its remembered size, position and always-on-top choice, and its scaling.

`DeskWindow` keeps those three in a small JSON file beside the app's settings, outside the
repository, and writes it whenever one changes. The window process (pywebview) reports moves and
resizes and applies always-on-top; that wiring is in `cli.open_window`, so everything here runs
without a window.

The page draws one 1024 x 600 canvas. `FIT_CSS` and `FIT_SCRIPT` scale the whole canvas to the
window, keeping its aspect ratio and letterboxing the rest: pywebview cannot lock a window's
aspect ratio, and a CSS transform scales without reflow and keeps clicks on target.
"""

import json
import logging
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

log = logging.getLogger(__name__)

CANVAS = (1024, 600)
"""The board's screen, which the page draws at this size before scaling."""
TITLE_BAR = 28
"""The macOS title bar's height. pywebview sizes the window's frame, title bar included."""
DEFAULT_SIZE = (CANVAS[0], CANVAS[1] + TITLE_BAR)
"""A first start's window: the full canvas below the title bar."""
MIN_SIZE = (CANVAS[0] // 2, CANVAS[1] // 2 + TITLE_BAR)
"""The smallest window: half the canvas, where controls are still clickable and text readable."""
BACKGROUND = "#0E1116"
"""The board's background, also behind the letterboxed canvas and before the page loads."""

FIT_CSS = f"""
html, body {{ margin: 0; height: 100%; overflow: hidden; background: {BACKGROUND}; }}
body .canvas {{
    position: fixed; left: 50%; top: 50%; transform-origin: center;
    transform: translate(-50%, -50%) scale(var(--fit, 1));
}}
"""
"""Center the canvas in the window and scale it by `--fit`."""

FIT_SCRIPT = """
<script>
(() => {
    const fit = () => document.documentElement.style.setProperty(
        "--fit", Math.min(innerWidth / 1024, innerHeight / 600));
    new ResizeObserver(fit).observe(document.documentElement);
    addEventListener("resize", fit);
    fit();
})();
</script>
"""
"""Set `--fit` to the largest scale at which the whole canvas shows, now and on every resize."""


@dataclass(frozen=True, slots=True)
class Placement:
    """What is remembered about the window.

    Attributes:
        width: The window's width, as pywebview reports it.
        height: The window's height, title bar included.
        x: The left edge on screen, or None to let the system place a new window.
        y: The top edge on screen, or None.
        on_top: Whether the window stays above other windows.
    """

    width: int = DEFAULT_SIZE[0]
    height: int = DEFAULT_SIZE[1]
    x: int | None = None
    y: int | None = None
    on_top: bool = False


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _read(path: Path) -> Placement:
    if not path.exists():
        return Placement()
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        log.warning("ignoring unreadable window settings in %s: %s", path, error)
        return Placement()
    valid = (
        isinstance(data, dict)
        and _is_int(data.get("width"))
        and _is_int(data.get("height"))
        and all(data.get(edge) is None or _is_int(data.get(edge)) for edge in ("x", "y"))
        and isinstance(data.get("on_top"), bool)
    )
    if not valid:
        log.warning("ignoring window settings of the wrong shape in %s", path)
        return Placement()
    return Placement(data["width"], data["height"], data.get("x"), data.get("y"), data["on_top"])


class DeskWindow:
    """The window's remembered size, position and always-on-top choice."""

    def __init__(self, path: Path) -> None:
        """Load what was remembered, or the defaults.

        Args:
            path: The JSON file to keep it in; it need not exist yet.
        """
        self._path = path
        self._placement = _read(path)
        self._on_top_watchers: list[Callable[[bool], None]] = []

    def watch_on_top(self, watcher: Callable[[bool], None]) -> None:
        """Call `watcher` with the new choice whenever always-on-top is toggled."""
        self._on_top_watchers.append(watcher)

    @property
    def size(self) -> tuple[int, int]:
        """The window's width and height, title bar included."""
        return self._placement.width, self._placement.height

    @property
    def position(self) -> tuple[int, int] | None:
        """The window's top-left corner on screen, or None if never moved."""
        x, y = self._placement.x, self._placement.y
        return None if x is None or y is None else (x, y)

    @property
    def on_top(self) -> bool:
        """Whether the window stays above other windows."""
        return self._placement.on_top

    def toggle_on_top(self) -> None:
        """Flip always-on-top, apply it to the window and remember it."""
        self._update(on_top=not self.on_top)
        for watcher in self._on_top_watchers:
            watcher(self.on_top)

    def resized(self, width: float, height: float) -> None:
        """Remember a new size, as the window reports it, in whole pixels."""
        self._update(width=round(width), height=round(height))

    def moved(self, x: float, y: float) -> None:
        """Remember a new position, in whole pixels (macOS reports fractions)."""
        self._update(x=round(x), y=round(y))

    def _update(self, **changes: Any) -> None:  # noqa: ANN401 - fields of Placement
        placement = replace(self._placement, **changes)
        if placement == self._placement:
            return
        self._placement = placement
        self._path.parent.mkdir(parents=True, exist_ok=True)
        partial = self._path.with_suffix(".tmp")
        partial.write_text(json.dumps(asdict(placement), indent=2) + "\n")
        partial.replace(self._path)


def window_args(window: DeskWindow) -> dict[str, Any]:
    """Return the pywebview window options for NiceGUI's `app.native.window_args`."""
    args: dict[str, Any] = {
        "on_top": window.on_top,
        "min_size": MIN_SIZE,
        "zoomable": False,
        "background_color": BACKGROUND,
    }
    if window.position is not None:
        args["x"], args["y"] = window.position
    return args
