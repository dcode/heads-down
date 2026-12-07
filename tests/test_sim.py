import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from heads_down import sim
from heads_down.sim import SimError, SimOptions


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A fake repo with display/sim.yaml and a nested working directory."""
    (tmp_path / "display").mkdir()
    (tmp_path / "display" / "sim.yaml").write_text("esphome:\n")
    (tmp_path / "src" / "deep").mkdir(parents=True)
    return tmp_path


class Recorder:
    """Stands in for subprocess: records commands and returns scripted codes."""

    def __init__(self, codes: Sequence[int] = ()) -> None:
        self.calls: list[tuple[list[str], Path]] = []
        self._codes = list(codes)

    def __call__(self, command: Sequence[str], cwd: Path) -> int:
        self.calls.append((list(command), cwd))
        return self._codes.pop(0) if self._codes else 0


def all_tools(_: str) -> str | None:
    return "/usr/bin/tool"


def no_sdl(name: str) -> str | None:
    return None if name == "sdl2-config" else "/usr/bin/tool"


def no_tools(_: str) -> str | None:
    return None


# --- find_sim_config ---------------------------------------------------------------


def test_finds_config_in_start_directory(repo: Path) -> None:
    assert sim.find_sim_config(repo) == repo / "display" / "sim.yaml"


def test_finds_config_from_nested_directory(repo: Path) -> None:
    assert sim.find_sim_config(repo / "src" / "deep") == repo / "display" / "sim.yaml"


def test_missing_config_raises(tmp_path: Path) -> None:
    with pytest.raises(SimError, match="Couldn't find"):
        sim.find_sim_config(tmp_path)


# --- command building ----------------------------------------------------------------


def test_esphome_command_pins_version_and_python(tmp_path: Path) -> None:
    options = SimOptions(config=tmp_path / "sim.yaml", esphome_version="2026.1.0")
    assert sim.esphome_command(options, "run") == [
        "uvx",
        "--python",
        sim.ESPHOME_PYTHON,
        "--from",
        "esphome==2026.1.0",
        "--overrides",
        sim.OVERRIDES_FILE,
        "esphome",
        "run",
        "sim.yaml",
    ]


def test_esphome_command_appends_extra_args(tmp_path: Path) -> None:
    options = SimOptions(config=tmp_path / "sim.yaml", extra_args=("--no-logs",))
    assert sim.esphome_command(options, "run")[-2:] == ["sim.yaml", "--no-logs"]


@pytest.mark.parametrize(
    ("compile_only", "clean", "actions"),
    [
        (False, False, ["run"]),
        (True, False, ["compile"]),
        (False, True, ["clean", "run"]),
        (True, True, ["clean", "compile"]),
    ],
)
def test_plan_orders_actions(
    tmp_path: Path, compile_only: bool, clean: bool, actions: list[str]
) -> None:
    options = SimOptions(config=tmp_path / "sim.yaml", compile_only=compile_only, clean=clean)
    assert [command[8] for command in sim.plan(options)] == actions


# --- preflight -----------------------------------------------------------------------------


def test_preflight_passes_with_all_tools() -> None:
    assert sim.preflight(all_tools) == []


def test_preflight_warns_without_sdl() -> None:
    warnings = sim.preflight(no_sdl)
    assert len(warnings) == 1
    assert "sdl2" in warnings[0]


def test_preflight_fails_without_uvx() -> None:
    with pytest.raises(SimError, match="uvx"):
        sim.preflight(no_tools)


# --- parse_args ---------------------------------------------------------------------------


def test_parse_args_defaults(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(repo / "src" / "deep")
    monkeypatch.delenv(sim.ENV_ESPHOME_VERSION, raising=False)
    options = sim.parse_args([])
    assert options == SimOptions(config=(repo / "display" / "sim.yaml").resolve())


def test_parse_args_flags_and_passthrough(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(repo)
    options = sim.parse_args(
        ["--compile-only", "--clean", "--esphome", "2026.12.0", "--", "--no-logs", "-v"]
    )
    assert options.compile_only
    assert options.clean
    assert options.esphome_version == "2026.12.0"
    assert options.extra_args == ("--no-logs", "-v")


def test_parse_args_reads_version_from_env(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(repo)
    monkeypatch.setenv(sim.ENV_ESPHOME_VERSION, "2027.1.0")
    assert sim.parse_args([]).esphome_version == "2027.1.0"


def test_parse_args_explicit_config(repo: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    other = tmp_path_factory.mktemp("elsewhere") / "custom.yaml"
    other.write_text("esphome:\n")
    assert sim.parse_args(["--config", str(other)]).config == other.resolve()


def test_parse_args_rejects_missing_explicit_config(tmp_path: Path) -> None:
    with pytest.raises(SimError, match="not found"):
        sim.parse_args(["--config", str(tmp_path / "nope.yaml")])


# --- main ------------------------------------------------------------------------------------


def test_main_runs_simulator_in_display_dir(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(repo)
    recorder = Recorder()
    assert sim.main([], runner=recorder, which=all_tools) == 0
    [(command, cwd)] = recorder.calls
    assert command[8:] == ["run", "sim.yaml"]
    assert cwd == (repo / "display").resolve()


def test_main_stops_after_failed_step(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(repo)
    recorder = Recorder(codes=[3])
    assert sim.main(["--clean"], runner=recorder, which=all_tools) == 3
    assert len(recorder.calls) == 1


def test_main_warns_but_continues_without_sdl(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(repo)
    recorder = Recorder()
    assert sim.main([], runner=recorder, which=no_sdl) == 0
    assert "warning: sdl2-config" in capsys.readouterr().err
    assert len(recorder.calls) == 1


def test_main_reports_errors_without_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert sim.main([], runner=Recorder(), which=all_tools) == sim.EXIT_ERROR
    assert capsys.readouterr().err.startswith("heads-down-sim: Couldn't find")


def test_main_handles_ctrl_c(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(repo)

    def interrupted(command: Sequence[str], cwd: Path) -> int:
        raise KeyboardInterrupt

    assert sim.main([], runner=interrupted, which=all_tools) == sim.EXIT_INTERRUPTED


def test_main_reads_sys_argv(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(repo)
    monkeypatch.setattr("sys.argv", ["heads-down-sim", "--compile-only"])
    recorder = Recorder()
    assert sim.main(runner=recorder, which=all_tools) == 0
    assert recorder.calls[0][0][8] == "compile"


def test_run_command_returns_exit_code(tmp_path: Path) -> None:
    assert sim.run_command([sys.executable, "-c", "raise SystemExit(4)"], tmp_path) == 4
