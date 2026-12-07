"""Run the heads-down display UI in ESPHome's desktop simulator.

ESPHome runs through ``uvx`` in its own isolated environment, pinned to a known
version, so it never becomes a dependency of the bridge itself. The bridge keeps
its dependencies lean so it can run in more restrictive environments.

Usage::

    uv run heads-down-sim                  # build and open the simulator window
    uv run heads-down-sim --compile-only   # build without running
    uv run heads-down-sim --clean          # wipe ESPHome's build cache first
    uv run heads-down-sim -- --no-logs     # pass extra arguments to esphome
"""

import argparse
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from heads_down.errors import HeadsDownError

ESPHOME_VERSION = "2026.11.2"
"""ESPHome release the simulator is tested with. Override with ``--esphome``."""

ESPHOME_PYTHON = "3.13"
"""Python that uvx runs ESPHome on, kept separate from the project's own."""

ENV_ESPHOME_VERSION = "HEADS_DOWN_ESPHOME"
SIM_CONFIG = Path("display") / "sim.yaml"
OVERRIDES_FILE = "esphome-overrides.txt"
"""Dependency overrides that sit beside the simulator config (see that file for why)."""

EXIT_ERROR = 2
EXIT_INTERRUPTED = 130

type Runner = Callable[[Sequence[str], Path], int]
type Which = Callable[[str], str | None]


class SimError(HeadsDownError):
    """A problem the user can fix, reported without a traceback."""


@dataclass(frozen=True, slots=True)
class SimOptions:
    """Everything needed to build the esphome commands for one invocation."""

    config: Path
    esphome_version: str = ESPHOME_VERSION
    compile_only: bool = False
    clean: bool = False
    extra_args: tuple[str, ...] = ()


def find_sim_config(start: Path) -> Path:
    """Find ``display/sim.yaml`` in ``start`` or the nearest parent that has it."""
    for directory in (start, *start.parents):
        candidate = directory / SIM_CONFIG
        if candidate.is_file():
            return candidate
    msg = f"Couldn't find {SIM_CONFIG} in {start} or any parent directory."
    raise SimError(msg)


def esphome_command(options: SimOptions, action: str) -> list[str]:
    """Build one ``uvx esphome <action> sim.yaml`` command line."""
    return [
        "uvx",
        "--python",
        ESPHOME_PYTHON,
        "--from",
        f"esphome=={options.esphome_version}",
        "--overrides",
        OVERRIDES_FILE,
        "esphome",
        action,
        options.config.name,
        *options.extra_args,
    ]


def plan(options: SimOptions) -> list[list[str]]:
    """Return the commands to run, in order."""
    steps: list[list[str]] = []
    if options.clean:
        steps.append(esphome_command(options, "clean"))
    steps.append(esphome_command(options, "compile" if options.compile_only else "run"))
    return steps


def preflight(which: Which = shutil.which) -> list[str]:
    """Check the tools the simulator needs. Raise on blockers, return warnings."""
    if which("uvx") is None:
        msg = "uvx isn't on your PATH. Install uv: https://docs.astral.sh/uv/"
        raise SimError(msg)
    warnings: list[str] = []
    if which("sdl2-config") is None:
        warnings.append(
            "sdl2-config not found, so the build may fail. "
            "On macOS: brew install sdl2 (or sdl2-compat)."
        )
    return warnings


def run_command(command: Sequence[str], cwd: Path) -> int:
    """Run one command in ``cwd``, streaming its output, and return its exit code."""
    return subprocess.run(command, cwd=cwd, check=False).returncode


def parse_args(argv: Sequence[str]) -> SimOptions:
    """Parse the command line. Anything after ``--`` goes to esphome unchanged."""
    args = list(argv)
    extra: list[str] = []
    if "--" in args:
        split = args.index("--")
        args, extra = args[:split], args[split + 1 :]

    parser = argparse.ArgumentParser(
        prog="heads-down-sim",
        description="Run the heads-down display UI in ESPHome's desktop simulator.",
        epilog="Arguments after -- are passed to esphome.",
    )
    parser.add_argument(
        "--compile-only",
        action="store_true",
        help="build the simulator without opening its window",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="clear ESPHome's build cache before building",
    )
    parser.add_argument(
        "--config",
        type=Path,
        help=f"simulator config to use (default: nearest {SIM_CONFIG})",
    )
    parser.add_argument(
        "--esphome",
        metavar="VERSION",
        default=os.environ.get(ENV_ESPHOME_VERSION, ESPHOME_VERSION),
        help=f"ESPHome version to run (default: {ESPHOME_VERSION}, or ${ENV_ESPHOME_VERSION})",
    )
    parsed = parser.parse_args(args)

    config_arg: Path | None = parsed.config
    config = config_arg if config_arg is not None else find_sim_config(Path.cwd())
    if not config.is_file():
        msg = f"Config file not found: {config}"
        raise SimError(msg)

    return SimOptions(
        config=config.resolve(),
        esphome_version=str(parsed.esphome),
        compile_only=bool(parsed.compile_only),
        clean=bool(parsed.clean),
        extra_args=tuple(extra),
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: Runner = run_command,
    which: Which = shutil.which,
) -> int:
    """Entry point for ``heads-down-sim``. Returns the process exit code."""
    try:
        options = parse_args(sys.argv[1:] if argv is None else argv)
        for warning in preflight(which):
            print(f"warning: {warning}", file=sys.stderr)
        for command in plan(options):
            print(f"$ {' '.join(command)}", file=sys.stderr)
            code = runner(command, options.config.parent)
            if code != 0:
                return code
    except SimError as error:
        print(f"heads-down-sim: {error}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED
    return 0


if __name__ == "__main__":  # pragma: no cover - module entry point
    sys.exit(main())
