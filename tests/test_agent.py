import plistlib
from collections.abc import Sequence
from pathlib import Path

import pytest

from heads_down import agent, cli


class FakeLaunchctl:
    """Records launchctl invocations and returns scripted exit codes by subcommand."""

    def __init__(self, codes: dict[str, int] | None = None) -> None:
        self.calls: list[list[str]] = []
        self._codes = codes or {}

    def __call__(self, args: Sequence[str]) -> int:
        self.calls.append(list(args))
        return self._codes.get(args[0], 0)


@pytest.fixture
def paths(tmp_path: Path) -> agent.AgentPaths:
    return agent.AgentPaths(
        plist=tmp_path / "LaunchAgents" / f"{agent.LABEL}.plist",
        log_dir=tmp_path / "Logs" / "heads-down",
    )


def spec(tmp_path: Path, paths: agent.AgentPaths | None = None) -> agent.AgentSpec:
    return agent.AgentSpec(
        executable=Path("/venv/bin/heads-down"),
        config=tmp_path / "config.toml",
        log_dir=paths.log_dir if paths else tmp_path / "logs",
    )


def test_plist_runs_at_login_and_restarts_on_failure(tmp_path: Path) -> None:
    data = agent.build_plist(spec(tmp_path))
    assert data["Label"] == agent.LABEL
    assert data["RunAtLoad"] is True
    assert data["KeepAlive"] == {"SuccessfulExit": False}
    assert data["ThrottleInterval"] == agent.THROTTLE_SECONDS
    assert data["ProgramArguments"] == [
        "/venv/bin/heads-down",
        "--config",
        str(tmp_path / "config.toml"),
    ]
    assert data["StandardOutPath"] == str(tmp_path / "logs" / "bridge.log")
    assert data["StandardErrorPath"] == str(tmp_path / "logs" / "bridge.log")


def test_plist_holds_no_secrets(tmp_path: Path) -> None:
    data = agent.build_plist(spec(tmp_path))
    assert "EnvironmentVariables" not in data
    assert set(data) == {
        "Label",
        "ProgramArguments",
        "RunAtLoad",
        "KeepAlive",
        "ThrottleInterval",
        "ProcessType",
        "StandardOutPath",
        "StandardErrorPath",
    }


def test_install_writes_plist_and_bootstraps(tmp_path: Path, paths: agent.AgentPaths) -> None:
    ctl = FakeLaunchctl({"bootout": 3})
    agent.install(spec(tmp_path, paths), paths, ctl, uid=501)
    loaded = plistlib.loads(paths.plist.read_bytes())
    assert loaded == agent.build_plist(spec(tmp_path, paths))
    assert paths.log_dir.is_dir()
    assert ctl.calls == [
        ["bootout", f"gui/501/{agent.LABEL}"],
        ["bootstrap", "gui/501", str(paths.plist)],
    ]


def test_install_reports_bootstrap_failure(tmp_path: Path, paths: agent.AgentPaths) -> None:
    with pytest.raises(agent.AgentError, match="bootstrap"):
        agent.install(spec(tmp_path, paths), paths, FakeLaunchctl({"bootstrap": 5}), uid=501)


def test_uninstall_unloads_and_removes(tmp_path: Path, paths: agent.AgentPaths) -> None:
    agent.install(spec(tmp_path, paths), paths, FakeLaunchctl(), uid=501)
    ctl = FakeLaunchctl()
    agent.uninstall(paths, ctl, uid=501)
    assert ctl.calls == [["bootout", f"gui/501/{agent.LABEL}"]]
    assert not paths.plist.exists()


def test_uninstall_when_not_installed_is_fine(paths: agent.AgentPaths) -> None:
    agent.uninstall(paths, FakeLaunchctl({"bootout": 3}), uid=501)
    assert not paths.plist.exists()


def test_status() -> None:
    assert agent.status(FakeLaunchctl(), uid=501) is True
    assert agent.status(FakeLaunchctl({"print": 113}), uid=501) is False


def test_default_paths_use_the_current_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    found = agent.default_paths()
    assert found.plist == tmp_path / "Library" / "LaunchAgents" / f"{agent.LABEL}.plist"
    assert found.log_dir == tmp_path / "Library" / "Logs" / "heads-down"


def test_find_executable_prefers_sibling_of_interpreter(tmp_path: Path) -> None:
    (tmp_path / "heads-down").write_text("")
    found = agent.find_executable(python=tmp_path / "python", which=lambda _: None)
    assert found == tmp_path / "heads-down"


def test_find_executable_falls_back_to_path(tmp_path: Path) -> None:
    found = agent.find_executable(python=tmp_path / "python", which=lambda _: "/usr/bin/heads-down")
    assert found == Path("/usr/bin/heads-down")


def test_find_executable_defaults_to_this_interpreter() -> None:
    try:
        found = agent.find_executable()
    except agent.AgentError:
        return
    assert found.name == "heads-down"


def test_find_executable_missing(tmp_path: Path) -> None:
    with pytest.raises(agent.AgentError, match="heads-down"):
        agent.find_executable(python=tmp_path / "python", which=lambda _: None)


def test_run_launchctl_returns_exit_code() -> None:
    assert agent.run_launchctl([], binary="true") == 0
    assert agent.run_launchctl([], binary="false") == 1


def test_require_macos() -> None:
    with pytest.raises(agent.AgentError, match="macOS"):
        agent.require_macos(platform="linux")
    agent.require_macos(platform="darwin")


def run(argv: list[str], ctl: FakeLaunchctl, paths: agent.AgentPaths) -> int:
    return agent.main(
        argv,
        launchctl=ctl,
        paths=paths,
        executable=Path("/venv/bin/heads-down"),
        uid=501,
        platform="darwin",
    )


def test_main_install_uninstall_status(
    tmp_path: Path, paths: agent.AgentPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "config.toml"
    config.write_text("")
    ctl = FakeLaunchctl()
    assert run(["install-agent", "--config", str(config)], ctl, paths) == 0
    assert "Installed" in capsys.readouterr().out
    assert run(["agent-status"], ctl, paths) == 0
    assert "running" in capsys.readouterr().out
    assert run(["uninstall-agent"], ctl, paths) == 0
    assert "Removed" in capsys.readouterr().out
    assert run(["agent-status"], FakeLaunchctl({"print": 113}), paths) == 1
    assert "not loaded" in capsys.readouterr().out


def test_main_install_defaults_config(
    tmp_path: Path, paths: agent.AgentPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "heads-down").mkdir()
    (tmp_path / "heads-down" / "config.toml").write_text("")
    assert run(["install-agent"], FakeLaunchctl(), paths) == 0
    loaded = plistlib.loads(paths.plist.read_bytes())
    assert loaded["ProgramArguments"][-1] == str(
        (tmp_path / "heads-down" / "config.toml").resolve()
    )


def test_main_install_requires_existing_config(
    tmp_path: Path, paths: agent.AgentPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run(
        ["install-agent", "--config", str(tmp_path / "missing.toml")], FakeLaunchctl(), paths
    )
    assert code == 2
    assert "Config file not found" in capsys.readouterr().err
    assert not paths.plist.exists()


def test_main_reports_wrong_platform(
    paths: agent.AgentPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    code = agent.main(["agent-status"], launchctl=FakeLaunchctl(), paths=paths, platform="linux")
    assert code == 2
    assert "macOS" in capsys.readouterr().err


def test_main_resolves_defaults(
    tmp_path: Path, paths: agent.AgentPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent, "find_executable", lambda: Path("/found/heads-down"))
    config = tmp_path / "config.toml"
    config.write_text("")
    code = agent.main(
        ["install-agent", "--config", str(config)],
        launchctl=FakeLaunchctl(),
        paths=paths,
        platform="darwin",
    )
    assert code == 0
    assert plistlib.loads(paths.plist.read_bytes())["ProgramArguments"][0] == "/found/heads-down"


def test_main_defaults_paths_and_uid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    ctl = FakeLaunchctl()
    assert agent.main(["uninstall-agent"], launchctl=ctl, platform="darwin") == 0
    assert ctl.calls[0][0] == "bootout"


def test_cli_dispatches_agent_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def fake(argv: list[str]) -> int:
        seen.append(argv)
        return 7

    monkeypatch.setattr(agent, "main", fake)
    assert cli.main(["install-agent", "--config", "x"]) == 7
    assert seen == [["install-agent", "--config", "x"]]
