import re

import pytest

import heads_down
from heads_down.errors import ConfigError, HeadsDownError


def test_version_is_semver() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", heads_down.__version__)


def test_errors_share_one_base() -> None:
    message = "bad setting"
    with pytest.raises(HeadsDownError, match=message):
        raise ConfigError(message)


def test_main_placeholder(capsys: pytest.CaptureFixture[str]) -> None:
    heads_down.main()
    assert "heads-down" in capsys.readouterr().out
