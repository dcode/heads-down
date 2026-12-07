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
from heads_down_desk.display import LINK_TEXT, Link, Page, Screen

if TYPE_CHECKING:
    from collections.abc import Callable

    from heads_down_desk.app import DeskApp

WIDTH = 1024
HEIGHT = 600

# The board's palette (display/ui.yaml).
BG = "#0E1116"
BG_OFFLINE = "#0B0D11"
SURFACE = "#1A1F27"
BORDER = "#39424F"
TRACK = "#222933"
INK = "#E8EAED"
QUIET = "#9AA3AE"
FOCUS_RED = "#F2674A"
AMBER = "#F5A524"
AMBER_SOFT = "#F5C46B"
AMBER_TINT = "#3A2A0B"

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
    live = BindableProperty()
    link_text = BindableProperty()
    clock = BindableProperty()
    date = BindableProperty()

    def __init__(self) -> None:
        """Start on the disconnected Page, with the Link offline."""
        self.show(Screen(Page.DISCONNECTED, link=Link.OFFLINE))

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
        self.live = screen.link is Link.LIVE
        self.link_text = LINK_TEXT[screen.link]
        self.clock = screen.clock
        self.date = screen.date


def _page(shown: Shown, page: Page) -> ui.element:
    return (
        ui.element("div")
        .classes("at")
        .style(f"left: 0; top: 0; width: {WIDTH}px; height: {HEIGHT}px")
        .bind_visibility_from(shown, "page", value=page)
    )


def _disconnected(shown: Shown, _desk: DeskApp) -> None:
    with _page(shown, Page.DISCONNECTED).style(f"background: {BG_OFFLINE}"):
        ui.label().classes("at").mark("clock").style(
            f"left: 0; top: 90px; width: {WIDTH}px; text-align: center; font-size: 150px;"
            " font-weight: 700; line-height: 1"
        ).bind_text_from(shown, "clock")
        ui.label().classes("at").style(
            f"left: 0; top: 270px; width: {WIDTH}px; text-align: center; font-size: 32px;"
            f" font-weight: 700; color: {QUIET}"
        ).bind_text_from(shown, "date")
        with (
            ui.row()
            .classes("at items-center justify-center no-wrap")
            .style(
                f"left: 192px; top: 360px; width: 640px; height: 96px; border-radius: 20px;"
                f" background: {AMBER_TINT}; border: 1px solid {AMBER}; color: {AMBER_SOFT}"
            )
        ):
            ui.icon("link_off").style(f"font-size: 44px; color: {AMBER}")
            ui.label().style("font-size: 44px; font-weight: 700").bind_text_from(shown, "link_text")
        ui.label("This screen updates as soon as the Bridge is back.").classes("at").style(
            f"left: 162px; top: 484px; width: 700px; text-align: center; font-size: 28px;"
            f" color: {QUIET}"
        )


def _link_badge(shown: Shown) -> None:
    """The corner indicator, on top of every Page whenever the Link is not live."""
    with (
        ui.row()
        .classes("at items-center no-wrap")
        .mark("link")
        .style(
            f"right: 12px; top: 6px; height: 34px; padding: 0 14px; gap: 6px;"
            f" border-radius: 17px; background: {AMBER_TINT}; border: 1px solid {AMBER};"
            f" color: {AMBER_SOFT}; font-size: 22px; z-index: 10"
        )
        .bind_visibility_from(shown, "live", backward=lambda live: not live)
    ):
        ui.icon("link_off").style(f"font-size: 26px; color: {AMBER}")
        ui.label().bind_text_from(shown, "link_text")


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
            .bind_enabled_from(shown, "live")
        )


PAGES: tuple[Callable[[Shown, DeskApp], None], ...] = (_disconnected, _placeholder, _focus)
"""Builders for every Page; each draws its Page, visible only while it is current."""


def install(desk: DeskApp) -> Callable[[], None]:
    """Register the app with NiceGUI, to run once NiceGUI starts.

    Args:
        desk: The app whose Screen the window shows.

    Returns:
        The root function to pass to `ui.run`, which builds the page for each client.
    """
    shown = Shown()
    desk.watch(shown.show)
    app.on_startup(desk.run)

    def root() -> None:
        ui.add_css(CSS)
        with ui.element("div").classes("canvas"):
            for build in PAGES:
                build(shown, desk)
            _link_badge(shown)

    return root
