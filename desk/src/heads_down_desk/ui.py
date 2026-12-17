"""The window's contents: NiceGUI elements bound to the app's current Screen.

`install` registers the app with NiceGUI and returns the root function that builds the page.
Every Page is drawn on one 1024 x 600 canvas, in the board's coordinates and colors, and only
the current Page is visible. Elements are bound to a `Shown` value that the app updates, so this
module holds no rules: adding a Page means adding a builder to `PAGES` and fields to `Shown`.
"""

from typing import TYPE_CHECKING, Any, Self, cast

from nicegui import app, ui
from nicegui.binding import BindableProperty, bind_from

from heads_down.contract import CommandName
from heads_down_desk.display import (
    IDLE_PAGES,
    LINK_TEXT,
    MAX_ROWS,
    TIMELINE_HOURS,
    Link,
    Page,
    Screen,
)
from heads_down_desk.window import BACKGROUND, CANVAS, FIT_CSS, FIT_SCRIPT

if TYPE_CHECKING:
    from collections.abc import Callable

    from nicegui.events import KeyEventArguments

    from heads_down_desk.app import DeskApp
    from heads_down_desk.display import Slot
    from heads_down_desk.window import DeskWindow

WIDTH, HEIGHT = CANVAS

# The board's palette (display/ui.yaml).
BG = BACKGROUND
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
ROW = "#161B22"
ROW_BORDER = "#262E39"
RED_TINT = "#2A1A16"
AMBER_SOFT = "#F5C46B"
AMBER_TINT = "#3A2A0B"
BLOCK_BLUE = "#2F5D8F"
BLOCK_SOFT = "#8FB8E6"
BLOCK_TINT = "#15202C"
VIOLET = "#A78BFA"
ART_BG = "#1C2230"
ART_BORDER = "#2A3240"
ART_ICON = "#5B6575"

CSS = f"""
html, body {{ margin: 0; height: 100%; overflow: hidden; background: {BG}; }}
.nicegui-content {{ padding: 0; gap: 0; }}
.canvas {{
    position: relative; width: {WIDTH}px; height: {HEIGHT}px; overflow: hidden;
    background: {BG}; color: {INK}; font-family: "Roboto Condensed", Roboto, sans-serif;
}}
.canvas .at {{ position: absolute; }}
.caption {{ font-size: 24px; color: {QUIET}; letter-spacing: 3px; }}
.small {{ font-size: 22px; color: {QUIET}; }}
.h32 {{ font-size: 32px; font-weight: 700; line-height: 1; }}
.ellipsis {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.canvas .q-btn {{ min-height: 0; padding: 0; }}
.slot {{
    left: 140px; width: 836px; border-radius: 12px; border: 1px solid; box-sizing: border-box;
    overflow: hidden;
}}
.slot.meeting {{ background: {AMBER_TINT}; border-color: {AMBER}; color: {AMBER_SOFT}; }}
.slot.block {{ background: {BLOCK_TINT}; border-color: {BLOCK_BLUE}; color: {BLOCK_SOFT}; }}
"""

CONTROL_LABELS = {CommandName.PAUSE: "Pause", CommandName.RESUME: "Resume"}
CONTROL_ICONS = {CommandName.PAUSE: "pause", CommandName.RESUME: "play_arrow"}
BACK_LABELS = {
    Page.AGENDA: "\u2039 Agenda",
    Page.TASKS: "\u2039 Tasks",
    Page.DISCONNECTED: "\u2039 Clock",
}
"""What a back link says, named for the Page it returns to."""


class Shown:
    """The current Screen, as properties NiceGUI elements bind to."""

    page = BindableProperty()
    time_left = BindableProperty()
    task = BindableProperty()
    control = BindableProperty()
    control_label = BindableProperty()
    control_icon = BindableProperty()
    live = BindableProperty()
    link_text = BindableProperty()
    skip_break = BindableProperty()
    meeting = BindableProperty()
    meeting_time = BindableProperty()
    starts_in = BindableProperty()
    carried = BindableProperty()
    pause_for_meeting = BindableProperty()
    offer = BindableProperty()
    offer_text = BindableProperty()
    date = BindableProperty()
    time = BindableProperty()
    hours = BindableProperty()
    slots = BindableProperty()
    now_y = BindableProperty()
    tasks = BindableProperty()
    back_text = BindableProperty()
    chip = BindableProperty()
    start_allowed = BindableProperty()
    stop_allowed = BindableProperty()
    confirm_stop = BindableProperty()

    def __init__(self) -> None:
        """Start on the disconnected Page, with the Link offline."""
        self.show(Screen(Page.DISCONNECTED, link=Link.OFFLINE))

    def show(self, screen: Screen) -> None:
        """Take a new Screen; bound elements update straight away."""
        control = screen.control or CommandName.PAUSE
        self.page = screen.page
        self.time_left = screen.time_left
        self.task = screen.task
        self.control = control
        self.control_label = CONTROL_LABELS[control]
        self.control_icon = CONTROL_ICONS[control]
        self.live = screen.link is Link.LIVE
        self.link_text = LINK_TEXT[screen.link]
        self.skip_break = screen.skip_break
        self.meeting = screen.meeting
        self.meeting_time = screen.meeting_time
        self.starts_in = screen.starts_in
        self.carried = screen.carried
        self.pause_for_meeting = screen.pause_for_meeting
        self.offer = screen.offer
        self.offer_text = f"{screen.task}?" if screen.offer else "Nothing queued"
        self.date = screen.date
        self.time = screen.time
        self.hours = screen.hours
        self.slots = screen.slots
        self.now_y = screen.now_y
        self.tasks = screen.tasks
        self.back_text = "" if screen.back_to is None else BACK_LABELS[screen.back_to]
        self.chip = screen.chip
        self.start_allowed = screen.start_allowed
        self.stop_allowed = screen.stop_allowed
        self.confirm_stop = screen.confirm_stop


def _page(shown: Shown, page: Page) -> ui.element:
    return (
        ui.element("div")
        .classes("at")
        .style(f"left: 0; top: 0; width: {WIDTH}px; height: {HEIGHT}px")
        .bind_visibility_from(shown, "page", value=page)
    )


def _disconnected(shown: Shown, desk: DeskApp) -> None:
    with _page(shown, Page.DISCONNECTED).style(f"background: {BG_OFFLINE}"):
        ui.label().classes("at").mark("clock").style(
            f"left: 0; top: 90px; width: {WIDTH}px; text-align: center; font-size: 150px;"
            " font-weight: 700; line-height: 1"
        ).bind_text_from(shown, "time")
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
        ui.button("Now playing \u203a", on_click=lambda: desk.turn(1), color=None).props(
            "flat no-caps unelevated"
        ).classes("at small").mark("now-playing").style(
            f"right: 48px; top: 540px; height: 40px; color: {QUIET}"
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


def _ring(shown: Shown, color: str, caption: str, caption_color: str, *, marker: str) -> None:
    """Draw a countdown's ring in `color`, the time left inside it and its caption below."""
    ui.element("div").classes("at").style(
        f"left: 56px; top: 80px; width: 440px; height: 440px; border-radius: 50%;"
        f" border: 28px solid {color}; box-sizing: border-box"
    )
    ui.label().classes("at").mark(marker).style(
        "left: 56px; top: 216px; width: 440px; text-align: center; font-size: 128px;"
        " font-weight: 700; line-height: 1"
    ).bind_text_from(shown, "time_left")
    ui.label(caption).classes("at caption").style(
        f"left: 56px; top: 366px; width: 440px; text-align: center; color: {caption_color}"
    )


def _focus(shown: Shown, desk: DeskApp) -> None:
    async def press() -> None:
        await desk.send(shown.control)

    def hold() -> None:
        if shown.stop_allowed:
            desk.ask_stop()

    with _page(shown, Page.FOCUS):
        _ring(shown, FOCUS_RED, "FOCUS", QUIET, marker="countdown")
        ui.label("WORKING ON").classes("at caption").style("left: 560px; top: 84px")
        ui.label().classes("at").mark("task").style(
            "left: 560px; top: 122px; width: 408px; font-size: 52px; font-weight: 700;"
            " line-height: 1.1"
        ).bind_text_from(shown, "task")
        with (
            ui.element("div")
            .classes("at")
            .mark("hold")
            .style("left: 560px; top: 432px; width: 408px; height: 88px")
            .on("pointerdown", js_handler=HOLD_START)
            .on("pointerup", js_handler=HOLD_END)
            .on("pointerleave", js_handler=HOLD_END)
            .on("pointercancel", js_handler=HOLD_END)
            .on("hold", hold)
        ):
            (
                ui.button(on_click=press, color=None)
                .props("flat no-caps unelevated")
                .mark("control")
                .style(
                    f"width: 100%; height: 100%; border-radius: 20px; background: {SURFACE};"
                    f" border: 1px solid {BORDER}; color: {INK}; font-size: 32px; font-weight: 500"
                )
                .bind_text_from(shown, "control_label")
                .bind_icon_from(shown, "control_icon")
                .bind_enabled_from(shown, "live")
            )
        ui.label("Hold to stop").classes("at").mark("hold-hint").style(
            f"left: 560px; top: 526px; width: 408px; text-align: center; font-size: 20px;"
            f" color: {QUIET}"
        ).bind_visibility_from(shown, "stop_allowed")
        _handle(desk)


HOLD_MS = 1000
"""How long the focus Page's button must be held to ask to stop the Pomodoro."""

HOLD_START = f"""(e) => {{
    const el = e.currentTarget;
    clearTimeout(el.hdHold);
    el.hdHeld = false;
    el.hdHold = setTimeout(() => {{
        el.hdHeld = true;
        el.dispatchEvent(new CustomEvent("hold"));
    }}, {HOLD_MS});
}}"""
"""Browser code for a press on the focus Page's button: a `hold` event once held long enough."""

HOLD_END = """(e) => {
    const el = e.currentTarget;
    clearTimeout(el.hdHold);
    if (el.hdHeld) {
        el.hdHeld = false;
        const swallow = (c) => { c.stopPropagation(); c.preventDefault(); };
        window.addEventListener("click", swallow, { capture: true });
        setTimeout(() => window.removeEventListener("click", swallow, { capture: true }), 300);
    }
}"""
"""Browser code for a release: cancels a hold not yet due, and keeps a finished hold's release
from also clicking Pause."""


def _handle(desk: DeskApp) -> None:
    """The handle at the bottom of a timer Page that shows the idle Pages (the board's swipe up)."""
    (
        ui.button("Agenda", icon="expand_less", on_click=desk.look_away, color=None)
        .props("flat no-caps unelevated")
        .classes("at small")
        .mark("look-away")
        .style(
            f"left: 196px; top: 540px; width: 160px; height: 44px; border-radius: 22px;"
            f" border: 1px solid {BORDER}; color: {QUIET}"
        )
    )


def _chip(shown: Shown, desk: DeskApp) -> None:
    """The countdown chip over the idle Pages while the user looks away; it returns to the timer."""
    with (
        ui.button(on_click=desk.look_back, color=None)
        .props("flat no-caps unelevated")
        .classes("at")
        .mark("chip")
        .style(
            f"left: 432px; top: 24px; width: 160px; height: 48px; border-radius: 24px;"
            f" background: {SURFACE}; border: 1px solid {BORDER}; color: {INK}; font-size: 28px;"
            " font-weight: 700; z-index: 5"
        )
        .bind_text_from(shown, "time_left")
        .bind_visibility_from(shown, "chip", backward=lambda chip: chip is not None)
    ):
        for page, color in ((Page.FOCUS, FOCUS_RED), (Page.BREAK, BREAK_GREEN)):
            ui.icon("timer", size="26px").style(
                f"color: {color}; margin-left: 8px"
            ).bind_visibility_from(shown, "chip", value=page)


def _confirm_stop(shown: Shown, desk: DeskApp) -> None:
    """The confirmation to stop the Pomodoro, over the whole canvas while it is up."""
    with (
        ui.element("div")
        .classes("at")
        .mark("confirm-stop")
        .style(
            f"left: 0; top: 0; width: {WIDTH}px; height: {HEIGHT}px;"
            " background: rgba(0, 0, 0, 0.7); z-index: 20"
        )
        .bind_visibility_from(shown, "confirm_stop"),
        ui.element("div")
        .classes("at")
        .style(
            f"left: 212px; top: 150px; width: 600px; height: 300px; border-radius: 24px;"
            f" background: {SURFACE}; border: 1px solid {BORDER}"
        ),
    ):
        ui.label("Stop this Pomodoro?").classes("at").style(
            "left: 40px; top: 36px; font-size: 40px; font-weight: 700"
        )
        ui.label("The time worked so far is logged on the Task.").classes("at").style(
            f"left: 40px; top: 100px; width: 520px; font-size: 26px; color: {INK_SOFT}"
        )
        (
            ui.button("Keep going", on_click=desk.keep_going, color=None)
            .props("flat no-caps unelevated")
            .classes("at")
            .mark("keep-going")
            .style(
                f"left: 40px; top: 196px; width: 250px; height: 72px; border-radius: 18px;"
                f" background: {INK}; color: {BG}; font-size: 28px; font-weight: 700"
            )
        )
        (
            ui.button("Stop and log", icon="stop", on_click=desk.stop, color=None)
            .props("flat no-caps unelevated")
            .classes("at")
            .mark("stop")
            .style(
                f"left: 310px; top: 196px; width: 250px; height: 72px; border-radius: 18px;"
                f" border: 1px solid {FOCUS_RED}; color: {FOCUS_RED}; font-size: 28px"
            )
            .bind_enabled_from(shown, "live")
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
        ui.button(icon="push_pin", on_click=press, color=None)
        .props("flat round dense")
        .classes("at")
        .mark("on-top")
        .style(f"left: 8px; top: 556px; width: 36px; height: 36px; color: {look()}")
    )
    with pin:
        tip = ui.tooltip(hint())


def _break(shown: Shown, desk: DeskApp) -> None:
    async def skip() -> None:
        await desk.send(CommandName.SKIP_BREAK)

    with _page(shown, Page.BREAK):
        _ring(shown, BREAK_GREEN, "BREAK", BREAK_GREEN, marker="break-countdown")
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
            ui.button("Skip break", icon="fast_forward", on_click=skip, color=None)
            .props("flat no-caps unelevated")
            .classes("at")
            .mark("skip-break")
            .style(
                f"left: 560px; top: 440px; width: 408px; height: 80px; border-radius: 20px;"
                f" border: 1px solid {BORDER_DIM}; color: {INK_SOFT}; font-size: 28px"
            )
            .bind_visibility_from(shown, "skip_break")
        )
        _handle(desk)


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
            ui.button("Pause for meeting", on_click=pause, color=None)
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
            ui.button("Not now", on_click=not_now, color=None)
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
            ui.button("Yes, start", icon="play_arrow", on_click=start, color=None)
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
            ui.button("No, show agenda", on_click=dismiss, color=None)
            .props("flat no-caps unelevated")
            .classes("at")
            .mark("dismiss")
            .style(
                f"left: 670px; top: 464px; width: 298px; height: 92px; border-radius: 20px;"
                f" border: 1px solid {BORDER}; color: {INK}; font-size: 28px"
            )
        )


HIDDEN = ("", "display: none")
"""The look of a `Placed` div that has nothing to show."""


class Placed(ui.element):
    """A div whose classes and inline style follow a bound value, its look."""

    look = BindableProperty(on_change=lambda sender, look: cast("Placed", sender).set_look(look))

    def __init__(self) -> None:
        """Create the div with nothing to show."""
        super().__init__("div")
        self.look = HIDDEN

    def set_look(self, look: tuple[str, str]) -> None:
        """Replace the div's classes and inline style with `(classes, style)`."""
        classes, style = look
        self.classes(replace=f"at {classes}").style(replace=style)

    def bind_look_from(self, target: object, name: str, backward: Callable[[Any], Any]) -> Self:
        """Follow `target.name`, turned into a look by `backward`."""
        bind_from(self, "look", target, name, backward)
        return self


def _nth[T](items: tuple[T, ...], index: int) -> T | None:
    return items[index] if index < len(items) else None


def _slot_look(slots: tuple[Slot, ...], index: int) -> tuple[str, str]:
    slot = _nth(slots, index)
    if slot is None:
        return HIDDEN
    kind = "meeting" if slot.meeting else "block"
    return f"slot {kind}", f"top: {slot.top}px; height: {slot.height}px"


def _now_look(now_y: int | None) -> tuple[str, str]:
    if now_y is None:
        return HIDDEN
    return "", f"left: 116px; top: {now_y - 7}px; width: 860px; height: 13px"


def _footer(shown: Shown, desk: DeskApp, page: Page, forward: str) -> None:
    """Draw a multi-Page footer: where the Page sits among the idle Pages and the way to the others.

    The back link is named for the Page it returns to, which depends on the Mode on screen.
    """
    for index, each in enumerate(IDLE_PAGES):
        ui.element("div").classes("at").style(
            f"left: {488 + 18 * index}px; top: 554px; width: 12px; height: 12px;"
            f" border-radius: 50%; background: {INK if each is page else BORDER}"
        )
    link = "flat no-caps unelevated"
    ui.button(on_click=lambda: desk.turn(-1), color=None).props(link).classes("at small").mark(
        "back"
    ).style(f"left: 48px; top: 540px; height: 40px; color: {QUIET}").bind_text_from(
        shown, "back_text"
    ).bind_visibility_from(shown, "back_text", backward=bool)
    if forward:
        ui.button(forward, on_click=lambda: desk.turn(1), color=None).props(link).classes(
            "at small"
        ).mark("forward").style(f"right: 48px; top: 540px; height: 40px; color: {QUIET}")


def _agenda(shown: Shown, desk: DeskApp) -> None:
    with _page(shown, Page.AGENDA):
        ui.label().classes("at h32").style("left: 48px; top: 30px").bind_text_from(shown, "date")
        ui.label().classes("at h32").style(
            f"right: 48px; top: 30px; color: {QUIET}"
        ).bind_text_from(shown, "time")
        for index in range(TIMELINE_HOURS):
            top = 77 + 104 * index
            ui.label().classes("at small").style(f"left: 48px; top: {top}px").bind_text_from(
                shown, "hours", backward=lambda hours, index=index: _nth(hours, index) or ""
            )
            ui.element("div").classes("at").style(
                f"left: 128px; top: {top + 13}px; width: 848px; height: 1px; background: {TRACK}"
            )
        for index in range(MAX_ROWS):
            with Placed().bind_look_from(
                shown, "slots", lambda s, index=index: _slot_look(s, index)
            ):
                ui.label().classes("at ellipsis").style(
                    f"left: 18px; top: 8px; width: 560px; font-size: 24px; font-weight: 700;"
                    f" color: {INK}"
                ).bind_text_from(
                    shown,
                    "slots",
                    backward=lambda s, index=index: getattr(_nth(s, index), "title", ""),
                )
                ui.label().classes("at").style(
                    "right: 18px; top: 11px; font-size: 22px"
                ).bind_text_from(
                    shown,
                    "slots",
                    backward=lambda s, index=index: getattr(_nth(s, index), "span", ""),
                )
        now_line = (
            Placed()
            .mark("now-line")
            .bind_look_from(shown, "now_y", _now_look)
            .bind_visibility_from(shown, "now_y", backward=lambda y: y is not None)
        )
        with now_line:
            ui.element("div").classes("at").style(
                f"left: 6px; top: 5px; width: 854px; height: 3px; background: {FOCUS_RED}"
            )
            ui.element("div").classes("at").style(
                f"left: 0; top: 0; width: 13px; height: 13px; border-radius: 50%;"
                f" background: {FOCUS_RED}"
            )
        for left, color, text in ((48, AMBER, "Meeting"), (168, BLOCK_BLUE, "Time block")):
            ui.element("div").classes("at").style(
                f"left: {left}px; top: 553px; width: 14px; height: 14px; border-radius: 3px;"
                f" background: {color}"
            )
            ui.label(text).classes("at small").style(f"left: {left + 22}px; top: 546px")
        _footer(shown, desk, Page.AGENDA, "Tasks \u203a")


def _tasks(shown: Shown, desk: DeskApp) -> None:
    async def start(index: int) -> None:
        # The list can shrink, or the user look away, between drawing the row and the click.
        task = _nth(shown.tasks, index)
        if task is not None and shown.start_allowed:
            await desk.send(CommandName.START_POMODORO, task.id)

    with _page(shown, Page.TASKS):
        ui.label("Today's tasks").classes("at h32").style("left: 48px; top: 30px")
        ui.label("Click one to start a Pomodoro").classes("at caption").style(
            "right: 48px; top: 36px; letter-spacing: 0"
        ).bind_visibility_from(shown, "start_allowed")
        for index in range(MAX_ROWS):
            row = (
                ui.button(on_click=lambda index=index: start(index), color=None)
                .props("flat no-caps unelevated")
                .classes("at")
                .mark(f"task-{index + 1}")
                .style(
                    f"left: 48px; top: {90 + 84 * index}px; width: 928px; height: 74px;"
                    f" border-radius: 14px; background: {ROW}; border: 1px solid {ROW_BORDER};"
                    f" color: {INK}"
                )
                .bind_visibility_from(
                    shown, "tasks", backward=lambda t, index=index: index < len(t)
                )
                .bind_enabled_from(shown, "start_allowed")
            )
            with row:
                ui.label().classes("at ellipsis").style(
                    "left: 22px; top: 20px; width: 800px; text-align: left; font-size: 27px;"
                    " font-weight: 500"
                ).bind_text_from(
                    shown,
                    "tasks",
                    backward=lambda t, index=index: getattr(_nth(t, index), "title", ""),
                )
                ui.icon("play_arrow", size="26px").classes("at").style(
                    f"left: 862px; top: 10px; width: 54px; height: 54px; border-radius: 50%;"
                    f" background: {RED_TINT}; color: {FOCUS_RED}; line-height: 54px"
                )
        _footer(shown, desk, Page.TASKS, "Now playing \u203a")


def _now_playing(shown: Shown, desk: DeskApp) -> None:
    with _page(shown, Page.NOW_PLAYING):
        with (
            ui.element("div")
            .classes("at")
            .style(
                f"left: 48px; top: 40px; width: 420px; height: 420px; border-radius: 20px;"
                f" background: {ART_BG}; border: 1px solid {ART_BORDER}; box-sizing: border-box"
            )
        ):
            ui.icon("music_note", size="80px").classes("at").style(
                f"left: 169px; top: 150px; color: {ART_ICON}"
            )
            ui.label("Album art").classes("at small").style(
                "left: 0; top: 250px; width: 418px; text-align: center"
            )
        with (
            ui.element("div")
            .classes("at")
            .style(
                f"left: 516px; top: 40px; height: 48px; padding: 0 18px; border-radius: 24px;"
                f" background: {ROW}; display: flex; align-items: center; gap: 8px"
            )
        ):
            ui.icon("speaker", size="26px").style(f"color: {VIOLET}")
            ui.label("Desk speakers").style(f"font-size: 22px; color: {INK}")
            ui.icon("expand_more", size="26px").style(f"color: {QUIET}")
        ui.label("Music Assistant").classes("at small").style("right: 48px; top: 52px")
        ui.label("Low Light").classes("at ellipsis").style(
            "left: 516px; top: 146px; width: 460px; font-size: 44px; font-weight: 700"
        )
        ui.label("The Night Shift").classes("at ellipsis").style(
            f"left: 516px; top: 202px; width: 460px; font-size: 28px; color: {INK_SOFT}"
        )
        ui.label("Desk Sessions").classes("at small ellipsis").style(
            "left: 516px; top: 242px; width: 460px"
        )
        ui.element("div").classes("at").style(
            f"left: 526px; top: 304px; width: 440px; height: 8px; border-radius: 4px;"
            f" background: linear-gradient(to right, {VIOLET} 41.6%, {TRACK} 41.6%)"
        )
        ui.label("1:42").classes("at small").style("left: 516px; top: 326px")
        ui.label("4:05").classes("at small").style("right: 48px; top: 326px")
        ghost = f"border-radius: 50%; border: 1px solid {BORDER}; color: {INK}; font-size: 22px"
        ui.button(icon="skip_previous", color=None).props("flat unelevated").classes("at").style(
            f"left: 594px; top: 380px; width: 72px; height: 72px; {ghost}"
        )
        play = (
            ui.button(icon="pause", color=None)
            .props("flat unelevated")
            .classes("at")
            .mark("play")
            .style(
                f"left: 698px; top: 368px; width: 96px; height: 96px; border-radius: 50%;"
                f" background: {INK}; color: {BG}; font-size: 26px"
            )
        )
        play.on_click(lambda: play.set_icon("play_arrow" if play.icon == "pause" else "pause"))
        ui.button(icon="skip_next", color=None).props("flat unelevated").classes("at").style(
            f"left: 826px; top: 380px; width: 72px; height: 72px; {ghost}"
        )
        ui.icon("volume_up", size="26px").classes("at").style(
            f"left: 516px; top: 492px; color: {QUIET}"
        )
        ui.element("div").classes("at").style(
            f"left: 566px; top: 503px; width: 352px; height: 8px; border-radius: 4px;"
            f" background: linear-gradient(to right, {INK_SOFT} 65%, {TRACK} 65%)"
        )
        ui.label("65").classes("at small").style("right: 48px; top: 492px")
        _footer(shown, desk, Page.NOW_PLAYING, "")


KEYS: dict[str, Callable[[DeskApp], None]] = {
    "ArrowLeft": lambda desk: desk.turn(-1),
    "ArrowRight": lambda desk: desk.turn(1),
    "ArrowDown": lambda desk: desk.look_away(),
    "ArrowUp": lambda desk: desk.look_back(),
    "Escape": lambda desk: desk.close_overlay(),
    # The keyboard's long press on Pause: a letter with a modifier, since macOS's press-and-hold
    # accent menu turns off key repeat for letters.
    "Shift+s": lambda desk: desk.ask_stop(),
}
"""What each key does. A letter held with Shift is named `Shift+` and the lowercase letter."""


def _key_name(event: KeyEventArguments) -> str:
    name = event.key.name
    return f"Shift+{name.lower()}" if len(name) == 1 and event.modifiers.shift else name


def _on_key(desk: DeskApp, event: KeyEventArguments) -> None:
    action = KEYS.get(_key_name(event))
    if event.action.keydown and action is not None:
        action(desk)


PAGES: tuple[Callable[[Shown, DeskApp], None], ...] = (
    _disconnected,
    _focus,
    _break,
    _meeting_soon,
    _after_meeting,
    _agenda,
    _tasks,
    _now_playing,
)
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
            _chip(shown, desk)
            _link_badge(shown)
            _confirm_stop(shown, desk)
            if window is not None:
                _on_top_toggle(window)
        ui.keyboard(on_key=lambda event: _on_key(desk, event), ignore=[])

    return root
