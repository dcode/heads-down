"""The window: a scaled 1024 x 600 canvas, always-on-top, and a remembered size and position."""

import json
import logging
from typing import TYPE_CHECKING

from desk_harness import settle, simulate
from nicegui import ui

from heads_down_desk.ui import install
from heads_down_desk.window import DEFAULT_SIZE, MIN_SIZE, DeskWindow, window_args

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from heads_down_desk.app import DeskApp


def test_a_first_start_opens_a_full_canvas_below_the_title_bar(tmp_path: Path):
    window = DeskWindow(tmp_path / "desk-window.json")

    width, height = window.size
    assert (width, height) == DEFAULT_SIZE
    assert width == 1024
    assert height == 600 + 28
    assert window.on_top is False


def test_size_and_position_are_remembered_across_starts(tmp_path: Path):
    path = tmp_path / "desk-window.json"
    window = DeskWindow(path)

    window.resized(800, 497)
    window.moved(120, 64)

    again = DeskWindow(path)
    assert again.size == (800, 497)
    assert window_args(again)["x"] == 120
    assert window_args(again)["y"] == 64


def test_the_settings_file_is_plain_json(tmp_path: Path):
    path = tmp_path / "desk-window.json"
    DeskWindow(path).toggle_on_top()

    assert json.loads(path.read_text())["on_top"] is True


def test_always_on_top_is_remembered_and_applied(tmp_path: Path):
    path = tmp_path / "desk-window.json"
    applied: list[bool] = []
    window = DeskWindow(path)
    window.watch_on_top(applied.append)

    window.toggle_on_top()
    assert applied == [True]
    assert DeskWindow(path).on_top is True

    window.toggle_on_top()
    assert applied == [True, False]
    assert DeskWindow(path).on_top is False


def test_a_new_window_is_placed_by_the_system(tmp_path: Path):
    args = window_args(DeskWindow(tmp_path / "desk-window.json"))

    assert "x" not in args
    assert "y" not in args
    assert args["on_top"] is False


def test_window_args_keep_the_canvas_usable_at_half_size(tmp_path: Path):
    path = tmp_path / "desk-window.json"
    DeskWindow(path).toggle_on_top()

    args = window_args(DeskWindow(path))

    assert args["on_top"] is True
    assert args["min_size"] == MIN_SIZE == (512, 300 + 28)
    assert args["zoomable"] is False
    assert args["background_color"] == "#0E1116"


def test_a_damaged_settings_file_falls_back_to_defaults(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    path = tmp_path / "desk-window.json"
    path.write_text('{"width": "wide"')

    with caplog.at_level(logging.WARNING):
        window = DeskWindow(path)

    assert window.size == DEFAULT_SIZE
    assert window.on_top is False
    assert str(path) in caplog.text


def test_a_settings_file_with_wrong_types_falls_back_to_defaults(tmp_path: Path):
    path = tmp_path / "desk-window.json"
    path.write_text('{"width": "wide", "height": 600, "on_top": "yes", "x": null}')

    window = DeskWindow(path)

    assert window.size == DEFAULT_SIZE
    assert window.on_top is False


def test_a_settings_file_without_a_position_lets_the_system_place_the_window(tmp_path: Path):
    path = tmp_path / "desk-window.json"
    path.write_text('{"width": 800, "height": 497, "on_top": true}')

    window = DeskWindow(path)

    assert window.size == (800, 497)
    assert window.position is None
    assert window.on_top is True


def test_saving_creates_the_settings_directory(tmp_path: Path):
    path = tmp_path / "missing" / "desk-window.json"

    DeskWindow(path).moved(10, 20)

    assert DeskWindow(path).position == (10, 20)


async def test_the_canvas_scales_to_fit_the_window(desk: DeskApp, tmp_path: Path):
    async with simulate(lambda: install(desk, DeskWindow(tmp_path / "w.json"))) as user:
        await user.open("/")
        page = (await user.http_client.get("/")).text

    assert "scale(var(--fit" in page
    assert "Math.min(innerWidth / 1024, innerHeight / 600)" in page
    assert "overflow: hidden" in page


async def test_always_on_top_can_be_toggled_from_the_window(desk: DeskApp, tmp_path: Path):
    path = tmp_path / "w.json"
    applied: list[bool] = []
    window = DeskWindow(path)
    window.watch_on_top(applied.append)

    async with simulate(lambda: install(desk, window)) as user:
        await user.open("/")
        await settle()
        user.find(marker="on-top").click()
        await settle()

    assert applied == [True]
    assert DeskWindow(path).on_top is True


async def test_the_on_top_toggle_shows_the_remembered_choice(desk: DeskApp, tmp_path: Path):
    path = tmp_path / "w.json"
    DeskWindow(path).toggle_on_top()

    async with simulate(lambda: install(desk, DeskWindow(path))) as user:
        await user.open("/")
        await user.should_see("Keep on top: on")
        user.find(marker="on-top").click()
        await user.should_see("Keep on top: off")


def test_a_repeated_report_does_not_rewrite_the_file(tmp_path: Path):
    path = tmp_path / "desk-window.json"
    window = DeskWindow(path)
    window.resized(900, 555)
    path.unlink()

    window.resized(900, 555)

    assert not path.exists()


def test_a_position_reported_in_fractions_is_remembered_in_whole_pixels(tmp_path: Path):
    path = tmp_path / "desk-window.json"
    window = DeskWindow(path)

    window.moved(448.0, 226.6)
    window.resized(1024.0, 628.0)

    again = DeskWindow(path)
    assert again.position == (448, 227)
    assert again.size == (1024, 628)


async def test_buttons_take_the_boards_colors_not_the_themes(desk: DeskApp, tmp_path: Path):
    # A Quasar color sets the text color with !important, over each button's own style.
    async with simulate(lambda: install(desk, DeskWindow(tmp_path / "w.json"))) as user:
        await user.open("/")
        assert user.client is not None
        buttons = [e for e in user.client.elements.values() if isinstance(e, ui.button)]

        assert len(buttons) > 10
        assert [b.text or b.props.get("icon") for b in buttons if "color" in b.props] == []
