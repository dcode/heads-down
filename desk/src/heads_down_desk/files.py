"""Writing the app's small JSON files beside its settings, so a crash never leaves half a file."""

import json
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path


def write_json_atomically(path: Path, data: Any) -> None:  # noqa: ANN401 - any JSON value
    """Write `data` to `path` as indented JSON, replacing the file in one step.

    The JSON goes to a temporary file beside it first, which then replaces `path`, so a reader
    sees either the old file or the new one. Missing parent directories are created.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps(data, indent=2) + "\n")
    partial.replace(path)
