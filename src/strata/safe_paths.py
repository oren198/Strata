"""One helper for every file path that contains an id (ADR 0002 addendum, D4).

An id is used as part of a file name. A path built from it must be INSIDE the directory it is meant
for. Subfolders are allowed (a scope called ``a/b`` works today); leaving the directory is not, and
nothing is created when a path is refused.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path


class UnsafeIdError(ValueError):
    """An id would lead to a file outside the directory it belongs in."""


def contained_path(directory: str | Path, filename: str, *, keep_out: Sequence[Path] = ()) -> Path:
    """``directory / filename`` when that stays inside *directory* (and inside none of *keep_out*).

    *filename* is the id with its suffix already attached (``"<id>.md"``). The check is lexical:
    ``..`` segments and an absolute id are resolved the way the file system would, and the result
    must lie below *directory*. Raises :class:`UnsafeIdError` before anything is created.
    """
    if "\x00" in filename:
        raise UnsafeIdError(f"id {filename!r} contains a null character")
    root = Path(os.path.normpath(os.fspath(directory)))
    joined = Path(os.path.normpath(os.path.join(root, filename)))
    if joined == root or root not in joined.parents:
        raise UnsafeIdError(f"id {filename!r} leads outside {str(directory)!r}; it was refused")
    for forbidden in keep_out:
        banned = Path(os.path.normpath(os.fspath(forbidden)))
        if joined == banned or banned in joined.parents:
            raise UnsafeIdError(
                f"id {filename!r} would put its file in {banned.name!r}, the operator's folder; "
                "it was refused"
            )
    return joined
