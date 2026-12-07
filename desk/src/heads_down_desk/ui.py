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
BREAK_GREEN = "#4CC38A"
INK_SOFT = "#C4CAD2"
BORDER_DIM = "#4A5361"
AMBER = "#F5A524"
ON_AMBER = "#1A1300"
ON_RED = "#1C0A05"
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
    skip_break = BindableProperty()
    meeting = BindableProperty()
    meeting_time = BindableProperty()
    starts_in = BindableProperty()
    carried = BindableProperty()
    pause_for_meeting = BindableProperty()
    offer = BindableProperty()
    offer_text = BindableProperty()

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
        self.skip_break = screen.skip_break
        self.meeting = screen.meeting
        self.meeting_time = screen.meeting_time
        self.starts_in = screen.starts_in
        self.carried = screen.carried
        self.pause_for_meeting = screen.pause_for_meeting
        self.offer = screen.offer
        self.offer_text = f"{screen.task}?" if screen.offer else "Nothing queued"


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


def _break(shown: Shown, desk: DeskApp) -> None:
    async def skip() -> None:
        await desk.send(CommandName.SKIP_BREAK)

    with _page(shown, Page.BREAK):
        ui.element("div").classes("at").style(
            f"left: 56px; top: 80px; width: 440px; height: 440px; border-radius: 50%;"
            f" border: 28px solid {BREAK_GREEN}; box-sizing: border-box"
        )
        ui.label().classes("at").mark("break-countdown").style(
            "left: 56px; top: 216px; width: 440px; text-align: center; font-size: 128px;"
            " font-weight: 700; line-height: 1"
        ).bind_text_from(shown, "countdown")
        ui.label("BREAK").classes("at caption").style(
            f"left: 56px; top: 366px; width: 440px; text-align: center; color: {BREAK_GREEN}"
        )
        ui.label("Stand up, stretch, refill your water.").classes("at").style(
            "left: 560px; top: 80px; width: 408px; font-size: 44px; font-weight: 700;"
            " line-height: 1.1"
        )
        with (
            ui.element("div")
            .classes("at")
            .style(
                f"left: 560px; top: 208px; width: 408px; height: 150px; border-radius: 20px;"
                f" background: {SURFACE}; padding: 24px; box-sizing: border-box"
            )
            .bind_visibility_from(shown, "task", backward=bool)
        ):
            ui.label("UP NEXT").classes("caption").style("font-size: 18px")
            ui.label().mark("next-task").style(
                "font-size: 32px; font-weight: 500; margin-top: 12px; overflow: hidden;"
                " white-space: nowrap; text-overflow: ellipsis"
            ).bind_text_from(shown, "task")
        (
            ui.button("Skip break", icon="fast_forward", on_click=skip)
            .props("flat no-caps unelevated")
            .classes("at")
            .mark("skip-break")
            .style(
                f"left: 560px; top: 440px; width: 408px; height: 80px; border-radius: 20px;"
                f" border: 1px solid {BORDER_DIM}; color: {INK_SOFT}; font-size: 28px"
            )
            .bind_visibility_from(shown, "skip_break")
        )


def _meeting_soon(shown: Shown, desk: DeskApp) -> None:
    async def pause() -> None:
        await desk.send(CommandName.PAUSE)

    async def not_now() -> None:
        await desk.send(CommandName.NOT_NOW)

    with _page(shown, Page.MEETING_SOON):
        ui.element("div").classes("at").style(
            f"left: 0; top: 0; width: {WIDTH}px; height: 12px; background: {AMBER}"
        )
        ui.label("MEETING SOON").classes("at").style(
            f"left: 56px; top: 48px; font-size: 24px; font-weight: 700; color: {AMBER};"
            " letter-spacing: 4px"
        )
        ui.label().classes("at").mark("meeting").style(
            "left: 56px; top: 82px; width: 560px; font-size: 64px; font-weight: 700;"
            " line-height: 1.1; overflow: hidden; white-space: nowrap; text-overflow: ellipsis"
        ).bind_text_from(shown, "meeting")
        ui.label().classes("at").style(
            f"left: 56px; top: 166px; font-size: 28px; color: {QUIET}"
        ).bind_text_from(shown, "meeting_time")
        ui.label("STARTS IN").classes("at caption").style("right: 56px; top: 52px")
        ui.label().classes("at").mark("starts-in").style(
            f"right: 56px; top: 76px; font-size: 150px; font-weight: 700; color: {AMBER};"
            " line-height: 1"
        ).bind_text_from(shown, "starts_in")
        with (
            ui.row()
            .classes("at items-center")
            .mark("carried")
            .style(
                f"left: 56px; top: 300px; width: 912px; height: 68px; border-radius: 18px;"
                f" background: {SURFACE}; padding: 0 24px; box-sizing: border-box; gap: 16px"
            )
            .bind_visibility_from(shown, "carried", backward=bool)
        ):
            ui.icon("schedule").style(f"color: {FOCUS_RED}; font-size: 36px")
            ui.label().style(f"font-size: 28px; color: {INK_SOFT}").bind_text_from(shown, "carried")
        (
            ui.button("Pause for meeting", on_click=pause)
            .props("flat no-caps unelevated")
            .classes("at")
            .mark("pause-for-meeting")
            .style(
                f"left: 56px; top: 464px; width: 594px; height: 92px; border-radius: 20px;"
                f" background: {AMBER}; color: {ON_AMBER}; font-size: 32px; font-weight: 700"
            )
            .bind_visibility_from(shown, "pause_for_meeting")
        )
        (
            ui.button("Not now", on_click=not_now)
            .props("flat no-caps unelevated")
            .classes("at")
            .mark("not-now")
            .style(
                f"left: 670px; top: 464px; width: 298px; height: 92px; border-radius: 20px;"
                f" border: 1px solid {BORDER}; color: {INK}; font-size: 32px"
            )
        )


def _after_meeting(shown: Shown, desk: DeskApp) -> None:
    async def start() -> None:
        await desk.send(CommandName.START_POMODORO, shown.offer)

    async def dismiss() -> None:
        await desk.send(CommandName.DISMISS)

    with _page(shown, Page.AFTER_MEETING):
        ui.icon("check").classes("at").style(
            f"left: 56px; top: 50px; color: {BREAK_GREEN}; font-size: 36px"
        )
        ui.label().classes("at caption").style("left: 100px; top: 54px").bind_text_from(
            shown, "meeting", backward=lambda title: f"{title} ended"
        )
        with (
            ui.column()
            .classes("at justify-center")
            .style("left: 56px; top: 160px; width: 912px; height: 260px; gap: 12px")
        ):
            ui.label("Start a new Pomodoro on").style(
                f"font-size: 36px; color: {INK_SOFT}"
            ).bind_visibility_from(shown, "offer", backward=bool)
            ui.label().mark("offer").style(
                "font-size: 64px; font-weight: 700; line-height: 1.1"
            ).bind_text_from(shown, "offer_text")
            ui.label("25 min focus").style(f"font-size: 28px; color: {QUIET}").bind_visibility_from(
                shown, "offer", backward=bool
            )
        (
            ui.button("Yes, start", icon="play_arrow", on_click=start)
            .props("flat no-caps unelevated")
            .classes("at")
            .mark("start")
            .style(
                f"left: 56px; top: 464px; width: 594px; height: 92px; border-radius: 20px;"
                f" background: {FOCUS_RED}; color: {ON_RED}; font-size: 32px; font-weight: 700"
            )
            .bind_visibility_from(shown, "offer", backward=bool)
            .bind_enabled_from(shown, "live")
        )
        (
            ui.button("No, show agenda", on_click=dismiss)
            .props("flat no-caps unelevated")
            .classes("at")
            .mark("dismiss")
            .style(
                f"left: 670px; top: 464px; width: 298px; height: 92px; border-radius: 20px;"
                f" border: 1px solid {BORDER}; color: {INK}; font-size: 28px"
            )
        )


PAGES: tuple[Callable[[Shown, DeskApp], None], ...] = (
    _disconnected,
    _placeholder,
    _focus,
    _break,
    _meeting_soon,
    _after_meeting,
)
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
