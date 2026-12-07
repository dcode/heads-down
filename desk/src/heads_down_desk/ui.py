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
from heads_down_desk.display import IDLE_PAGES, MAX_ROWS, TIMELINE_HOURS, Page, Screen

if TYPE_CHECKING:
    from collections.abc import Callable

    from nicegui.events import KeyEventArguments

    from heads_down_desk.app import DeskApp
    from heads_down_desk.display import Slot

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
INK_SOFT = "#C4CAD2"
ROW = "#161B22"
ROW_BORDER = "#262E39"
RED_TINT = "#2A1A16"
AMBER = "#F5A524"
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


class Shown:
    """The current Screen, as properties NiceGUI elements bind to."""

    page = BindableProperty()
    mode = BindableProperty()
    countdown = BindableProperty()
    task = BindableProperty()
    control = BindableProperty()
    control_label = BindableProperty()
    control_icon = BindableProperty()
    date = BindableProperty()
    time = BindableProperty()
    hours = BindableProperty()
    slots = BindableProperty()
    now_y = BindableProperty()
    tasks = BindableProperty()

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
        self.date = screen.date
        self.time = screen.time
        self.hours = screen.hours
        self.slots = screen.slots
        self.now_y = screen.now_y
        self.tasks = screen.tasks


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


def _footer(desk: DeskApp, page: Page, back: str, forward: str) -> None:
    """Draw an idle Page's footer: where it sits among the idle Pages and the way to the others."""
    for index, each in enumerate(IDLE_PAGES):
        ui.element("div").classes("at").style(
            f"left: {488 + 18 * index}px; top: 554px; width: 12px; height: 12px;"
            f" border-radius: 50%; background: {INK if each is page else BORDER}"
        )
    for text, step, side in ((back, -1, "left: 48px"), (forward, 1, "right: 48px")):
        if text:
            ui.button(text, on_click=lambda step=step: desk.turn(step)).props(
                "flat no-caps unelevated"
            ).classes("at small").mark("back" if step < 0 else "forward").style(
                f"{side}; top: 540px; height: 40px; color: {QUIET}"
            )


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
        _footer(desk, Page.AGENDA, "", "Tasks \u203a")


def _tasks(shown: Shown, desk: DeskApp) -> None:
    async def start(index: int) -> None:
        # A row is visible only while its Task is listed, so it can only be clicked then.
        await desk.send(CommandName.START_POMODORO, shown.tasks[index].id)

    with _page(shown, Page.TASKS):
        ui.label("Today's tasks").classes("at h32").style("left: 48px; top: 30px")
        ui.label("Click one to start a Pomodoro").classes("at caption").style(
            "right: 48px; top: 36px; letter-spacing: 0"
        )
        for index in range(MAX_ROWS):
            row = (
                ui.button(on_click=lambda index=index: start(index))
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
        _footer(desk, Page.TASKS, "\u2039 Agenda", "Now playing \u203a")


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
        ui.button(icon="skip_previous").props("flat unelevated").classes("at").style(
            f"left: 594px; top: 380px; width: 72px; height: 72px; {ghost}"
        )
        play = (
            ui.button(icon="pause")
            .props("flat unelevated")
            .classes("at")
            .mark("play")
            .style(
                f"left: 698px; top: 368px; width: 96px; height: 96px; border-radius: 50%;"
                f" background: {INK}; color: {BG}; font-size: 26px"
            )
        )
        play.on_click(lambda: play.set_icon("play_arrow" if play.icon == "pause" else "pause"))
        ui.button(icon="skip_next").props("flat unelevated").classes("at").style(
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
        _footer(desk, Page.NOW_PLAYING, "\u2039 Tasks", "")


KEY_STEPS = {"ArrowLeft": -1, "ArrowRight": 1}
"""Keys that move between the idle Pages, and which way."""


def _on_key(desk: DeskApp, event: KeyEventArguments) -> None:
    step = KEY_STEPS.get(event.key.name)
    if step is not None and event.action.keydown:
        desk.turn(step)


PAGES: tuple[Callable[[Shown, DeskApp], None], ...] = (
    _waiting,
    _placeholder,
    _focus,
    _agenda,
    _tasks,
    _now_playing,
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
        ui.keyboard(on_key=lambda event: _on_key(desk, event), ignore=[])

    return root
