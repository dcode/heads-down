"""Run the Bridge at login as a launchd user agent (macOS).

`install-agent` writes a launchd property list and loads it, `uninstall-agent` unloads and
removes it, and `agent-status` reports whether it is loaded. The property list holds only the
command line: secrets stay in the keychain, which the Bridge reads itself at startup.

Every `launchctl` call goes through a `Launchctl` callable, so tests never touch the system.
"""

import argparse
import os
import plistlib
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from heads_down.errors import HeadsDownError

LABEL = "io.github.heads-down.bridge"
"""The launchd label, and the property list's file name."""

THROTTLE_SECONDS = 30
"""Minimum gap between restarts, so a broken config doesn't spin."""

COMMANDS = ("install-agent", "uninstall-agent", "agent-status")

type Launchctl = Callable[[Sequence[str]], int]
type Which = Callable[[str], str | None]


class AgentError(HeadsDownError):
    """The launchd agent can't be managed, and the user can fix why."""


@dataclass(frozen=True, slots=True)
class AgentSpec:
    """What the agent runs."""

    executable: Path
    config: Path
    log_dir: Path


@dataclass(frozen=True, slots=True)
class AgentPaths:
    """Where the agent's files live."""

    plist: Path
    log_dir: Path


def default_paths() -> AgentPaths:
    """Return the per-user locations, under the current user's home."""
    library = Path.home() / "Library"
    return AgentPaths(
        plist=library / "LaunchAgents" / f"{LABEL}.plist",
        log_dir=library / "Logs" / "heads-down",
    )


def build_plist(spec: AgentSpec) -> dict[str, object]:
    """Render the launchd property list: start at login, restart after a failure."""
    log = str(spec.log_dir / "bridge.log")
    return {
        "Label": LABEL,
        "ProgramArguments": [str(spec.executable), "--config", str(spec.config)],
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": THROTTLE_SECONDS,
        "ProcessType": "Background",
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }


def find_executable(python: Path | None = None, which: Which = shutil.which) -> Path:
    """Find the `heads-down` command: next to this interpreter, else on the PATH."""
    sibling = (python or Path(sys.executable)).parent / "heads-down"
    if sibling.is_file():
        return sibling
    found = which("heads-down")
    if found is None:
        msg = "Couldn't find the heads-down command. Install it first (uv sync or uv tool install)."
        raise AgentError(msg)
    return Path(found)


def run_launchctl(args: Sequence[str], binary: str = "launchctl") -> int:
    """Run `launchctl` and return its exit code, leaving its output visible."""
    return subprocess.run([binary, *args], check=False).returncode


def require_macos(platform: str = sys.platform) -> None:
    """Raise unless this is macOS, the only place launchd exists."""
    if platform != "darwin":
        msg = "The login agent uses launchd, so it only works on macOS."
        raise AgentError(msg)


def _target(uid: int) -> str:
    return f"gui/{uid}/{LABEL}"


def install(spec: AgentSpec, paths: AgentPaths, launchctl: Launchctl, uid: int) -> None:
    """Write the property list and load it, replacing any earlier copy."""
    paths.plist.parent.mkdir(parents=True, exist_ok=True)
    paths.log_dir.mkdir(parents=True, exist_ok=True)
    paths.plist.write_bytes(plistlib.dumps(build_plist(spec)))
    launchctl(["bootout", _target(uid)])  # fails harmlessly when nothing is loaded
    if launchctl(["bootstrap", f"gui/{uid}", str(paths.plist)]) != 0:
        msg = f"launchctl bootstrap failed; check the property list at {paths.plist}."
        raise AgentError(msg)


def uninstall(paths: AgentPaths, launchctl: Launchctl, uid: int) -> None:
    """Unload the agent and delete its property list."""
    launchctl(["bootout", _target(uid)])
    paths.plist.unlink(missing_ok=True)


def status(launchctl: Launchctl, uid: int) -> bool:
    """Return whether launchd has the agent loaded."""
    return launchctl(["print", _target(uid)]) == 0


def _install(
    config: Path | None,
    paths: AgentPaths,
    launchctl: Launchctl,
    uid: int,
    executable: Path | None,
) -> int:
    from heads_down.cli import default_config_path  # noqa: PLC0415 - cli imports this module

    path = (config or default_config_path()).expanduser().resolve()
    if not path.is_file():
        msg = f"Config file not found: {path}. Create it first (see config.example.toml)."
        raise AgentError(msg)
    spec = AgentSpec(executable or find_executable(), path, paths.log_dir)
    install(spec, paths, launchctl, uid)
    print(f"Installed {LABEL}. Logs: {paths.log_dir / 'bridge.log'}")
    return 0


def main(  # noqa: PLR0913 - injected collaborators keep this testable
    argv: Sequence[str],
    *,
    launchctl: Launchctl = run_launchctl,
    paths: AgentPaths | None = None,
    executable: Path | None = None,
    uid: int | None = None,
    platform: str = sys.platform,
) -> int:
    """Run an agent subcommand and return the process exit code."""
    parser = argparse.ArgumentParser(
        prog="heads-down", description="Manage the run-at-login agent (macOS)."
    )
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument("--config", type=Path, help="config file the agent should use")
    args = parser.parse_args(argv)
    try:
        require_macos(platform)
        where = paths or default_paths()
        user = os.getuid() if uid is None else uid
        match args.command:
            case "install-agent":
                return _install(args.config, where, launchctl, user, executable)
            case "uninstall-agent":
                uninstall(where, launchctl, user)
                print(f"Removed {LABEL}.")
                return 0
            case _:
                loaded = status(launchctl, user)
                print(f"{LABEL} is {'running' if loaded else 'not loaded'}.")
                return 0 if loaded else 1
    except HeadsDownError as error:
        print(f"heads-down: {error}", file=sys.stderr)
        return 2
