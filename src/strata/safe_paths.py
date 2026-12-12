"""One helper for every file path that contains an id (ADR 0002 addendum, D4).

An id is used as part of a file name. A path built from it must be INSIDE the directory it is meant
for. Subfolders are allowed (a scope called ``a/b`` works today); leaving the directory is not, and
nothing is created when a path is refused.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path


class UnsafeIdError(ValueError, OSError):
    """An id would lead to a file outside the directory it belongs in.

    Also an ``OSError``, so every place that already guards its session bookkeeping against a disk
    failure treats an unsafe id the same way: it logs the reason and carries on."""


def _fs_ignores_case(directory: str | Path) -> bool:
    """Whether the file system under *directory* treats names that differ only by case as one.

    Probed on the real directory (its case-swapped spelling names the same file). Tests replace
    this to fake a case-insensitive file system; nothing is created.
    """
    try:
        real = Path(directory)
        swapped = Path(str(real.resolve()).swapcase())
        return real.exists() and swapped.exists() and os.path.samefile(real, swapped)
    except OSError:
        return False


def contained_path(directory: str | Path, filename: str, *, keep_out: Sequence[Path] = ()) -> Path:
    """``directory / filename`` when that stays inside *directory* (and inside none of *keep_out*).

    *filename* is the id with its suffix already attached (``"<id>.md"``). The check is lexical
    and on ABSOLUTE paths (so ``"."`` works): ``..`` segments and an absolute id are resolved the
    way the file system would, and the result must lie below *directory*. Where the file system
    ignores case, a *keep_out* folder matches whatever its case. The returned path is of the same
    kind as ``directory / filename`` (relative stays relative). Raises :class:`UnsafeIdError`
    before anything is created.
    """
    if "\x00" in filename:
        raise UnsafeIdError(f"id {filename!r} contains a null character")
    root = Path(os.path.abspath(os.fspath(directory) or "."))
    joined = Path(os.path.abspath(os.path.join(root, filename)))
    if joined == root or root not in joined.parents:
        raise UnsafeIdError(f"id {filename!r} leads outside {str(directory)!r}; it was refused")
    fold = (
        (lambda p: Path(str(p).casefold()))
        if keep_out and _fs_ignores_case(root)
        else (lambda p: p)
    )
    for forbidden in keep_out:
        banned = fold(Path(os.path.abspath(os.fspath(forbidden))))
        candidate = fold(joined)
        if candidate == banned or banned in candidate.parents:
            raise UnsafeIdError(
                f"id {filename!r} would put its file in {banned.name!r}, the operator's folder; "
                "it was refused"
            )
    return Path(os.path.normpath(os.path.join(os.fspath(directory) or ".", filename)))
