"""The window's contents: NiceGUI elements bound to the app's current Screen.

`install` registers the app with NiceGUI and returns the root function that builds the page.
Every Page is drawn on one 1024 x 600 canvas, in the board's coordinates and colors, and only
the current Page is visible. Elements are bound to a `Shown` value that the app updates, so this
module holds no rules: adding a Page means adding a builder to `PAGES` and fields to `Shown`.
"""

from typing import TYPE_CHECKING

from nicegui import app, ui
from nicegui.binding import BindableProperty

from heads_down.contract import CommandName
from heads_down_desk.display import Page, Screen
from heads_down_desk.window import FIT_CSS, FIT_SCRIPT

if TYPE_CHECKING:
    from collections.abc import Callable

    from heads_down_desk.app import DeskApp
    from heads_down_desk.window import DeskWindow

WIDTH = 1024
HEIGHT = 600

# The board's palette (display/ui.yaml).
BG = "#0E1116"
SURFACE = "#1A1F27"
BORDER = "#39424F"
TRACK = "#222933"
INK = "#E8EAED"
QUIET = "#9AA3AE"
FOCUS_RED = "#F2674A"

CSS = f"""
html, body {{ margin: 0; height: 100%; overflow: hidden; background: {BG}; }}
.nicegui-content {{ padding: 0; gap: 0; }}
.canvas {{
    position: relative; width: {WIDTH}px; height: {HEIGHT}px; overflow: hidden;
    background: {BG}; color: {INK}; font-family: "Roboto Condensed", Roboto, sans-serif;
}}
.canvas .at {{ position: absolute; }}
.caption {{ font-size: 24px; color: {QUIET}; letter-spacing: 3px; }}
"""

CONTROL_LABELS = {CommandName.PAUSE: "Pause", CommandName.RESUME: "Resume"}
CONTROL_ICONS = {CommandName.PAUSE: "pause", CommandName.RESUME: "play_arrow"}


class Shown:
    """The current Screen, as properties NiceGUI elements bind to."""

    page = BindableProperty()
    mode = BindableProperty()
    countdown = BindableProperty()
    task = BindableProperty()
    control = BindableProperty()
    control_label = BindableProperty()
    control_icon = BindableProperty()

    def __init__(self) -> None:
        """Start on the waiting Page."""
        self.show(Screen(Page.WAITING))

    def show(self, screen: Screen) -> None:
        """Take a new Screen; bound elements update straight away."""
        control = screen.control or CommandName.PAUSE
        self.page = screen.page
        self.mode = screen.mode
        self.countdown = screen.countdown
        self.task = screen.task
        self.control = control
        self.control_label = CONTROL_LABELS[control]
        self.control_icon = CONTROL_ICONS[control]


def _page(shown: Shown, page: Page) -> ui.element:
    return (
        ui.element("div")
        .classes("at")
        .style(f"left: 0; top: 0; width: {WIDTH}px; height: {HEIGHT}px")
        .bind_visibility_from(shown, "page", value=page)
    )


def _waiting(shown: Shown, _desk: DeskApp) -> None:
    with _page(shown, Page.WAITING):
        ui.label("Waiting for the Bridge").classes("at caption").style(
            f"left: 0; top: 280px; width: {WIDTH}px; text-align: center"
        )


def _placeholder(shown: Shown, _desk: DeskApp) -> None:
    with _page(shown, Page.PLACEHOLDER):
        ui.label().classes("at").style(
            f"left: 0; top: 260px; width: {WIDTH}px; text-align: center; font-size: 44px;"
            " font-weight: 700"
        ).bind_text_from(shown, "mode")


def _focus(shown: Shown, desk: DeskApp) -> None:
    async def press() -> None:
        await desk.send(shown.control)

    with _page(shown, Page.FOCUS):
        ui.element("div").classes("at").style(
            f"left: 56px; top: 80px; width: 440px; height: 440px; border-radius: 50%;"
            f" border: 28px solid {FOCUS_RED}; box-sizing: border-box"
        )
        ui.label().classes("at").mark("countdown").style(
            "left: 56px; top: 216px; width: 440px; text-align: center; font-size: 128px;"
            " font-weight: 700; line-height: 1"
        ).bind_text_from(shown, "countdown")
        ui.label("FOCUS").classes("at caption").style(
            "left: 56px; top: 366px; width: 440px; text-align: center"
        )
        ui.label("WORKING ON").classes("at caption").style("left: 560px; top: 84px")
        ui.label().classes("at").mark("task").style(
            "left: 560px; top: 122px; width: 408px; font-size: 52px; font-weight: 700;"
            " line-height: 1.1"
        ).bind_text_from(shown, "task")
        (
            ui.button(on_click=press)
            .props("flat no-caps unelevated")
            .classes("at")
            .mark("control")
            .style(
                f"left: 560px; top: 432px; width: 408px; height: 88px; border-radius: 20px;"
                f" background: {SURFACE}; border: 1px solid {BORDER}; color: {INK};"
                " font-size: 32px; font-weight: 500"
            )
            .bind_text_from(shown, "control_label")
            .bind_icon_from(shown, "control_icon")
        )


def _on_top_toggle(window: DeskWindow) -> None:
    """A small pin in the bottom-left corner, outside the board's layout, for always-on-top."""

    def look() -> str:
        return INK if window.on_top else QUIET

    def hint() -> str:
        return f"Keep on top: {'on' if window.on_top else 'off'}"

    def press() -> None:
        window.toggle_on_top()
        pin.style(f"color: {look()}")
        tip.set_text(hint())

    pin = (
        ui.button(icon="push_pin", on_click=press)
        .props("flat round dense")
        .classes("at")
        .mark("on-top")
        .style(f"left: 8px; top: 556px; width: 36px; height: 36px; color: {look()}")
    )
    with pin:
        tip = ui.tooltip(hint())


PAGES: tuple[Callable[[Shown, DeskApp], None], ...] = (_waiting, _placeholder, _focus)
"""Builders for every Page; each draws its Page, visible only while it is current."""


def install(desk: DeskApp, window: DeskWindow | None = None) -> Callable[[], None]:
    """Register the app with NiceGUI, to run once NiceGUI starts.

    Args:
        desk: The app whose Screen the window shows.
        window: The native window's remembered settings; with it, the page offers
            always-on-top.

    Returns:
        The root function to pass to `ui.run`, which builds the page for each client.
    """
    shown = Shown()
    desk.watch(shown.show)
    app.on_startup(desk.run)

    def root() -> None:
        ui.add_css(CSS)
        ui.add_css(FIT_CSS)
        ui.add_head_html(FIT_SCRIPT)
        with ui.element("div").classes("canvas"):
            for build in PAGES:
                build(shown, desk)
            if window is not None:
                _on_top_toggle(window)

    return root
