"""One helper for every file path that contains an id (ADR 0002 addendum, D4).

An id is used as part of a file name. A path built from it must be INSIDE the directory it is meant
for. Subfolders are allowed (a scope called ``a/b`` works today); leaving the directory is not, and
nothing is created when a path is refused.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any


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


class ScopeFileConflict(ValueError):
    """A write would overwrite a file that names a different scope."""


def file_owner(path: Path) -> str | None:
    """The scope a summary or publication file NAMES in its front matter, or None."""
    import yaml  # noqa: PLC0415

    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    try:
        front = yaml.safe_load(text[3:end])
    except yaml.YAMLError:
        return None
    owner = front.get("scope_id") if isinstance(front, dict) else None
    return owner if isinstance(owner, str) else None


def _existing(folder: Path, name: str, fold: Any) -> Path | None:
    """The file in *folder* whose name equals *name* once *fold* is applied, if there is one."""
    try:
        return next((p for p in folder.iterdir() if fold(p.name) == fold(name)), None)
    except OSError:
        return None


_ALL_KINDS = ("summary", "publication", "operator")


def _names_of(scope_id: str, kinds: Sequence[str]) -> list[tuple[str, str]]:
    table = {
        "summary": ("", f"{scope_id}.md"),
        "publication": ("", f"{scope_id}.pub.md"),
        "operator": ("operator", f"{scope_id}.md"),
    }
    return [table[k] for k in kinds]


def scope_files_conflict(
    fleet: Any, scope_id: str, summaries_dir: str | Path, kinds: Sequence[str] = _ALL_KINDS
) -> str | None:
    """The refusal text when a file *scope_id* would write holds another scope, else None.

    *kinds* names the files the operation will write: ``"summary"`` (``<id>.md``),
    ``"publication"`` (``<id>.pub.md``) and ``"operator"`` (``operator/<id>.md``). Only those are
    looked at, so ``x`` goes on contributing beside ``x.pub`` as long as ``x`` never publishes.
    Archived scopes count as scopes of the fleet; a file naming a scope no longer in it does not
    (a rename by case, a removed ``x.pub``). Needs no disk access unless two scopes of the fleet
    really share a file name.
    """
    directory = Path(summaries_dir)
    others = [s.id for s in getattr(fleet, "scopes", []) if s.id != scope_id]
    if not others:
        return None
    fold = (lambda n: n.casefold()) if _fs_ignores_case(directory) else (lambda n: n)
    mine = _names_of(scope_id, kinds)
    for other in others:
        theirs = {(folder, fold(name)) for folder, name in _names_of(other, _ALL_KINDS)}
        for folder, name in mine:
            if (folder, fold(name)) not in theirs:
                continue
            path = _existing(directory / folder, name, fold)
            if path is not None and file_owner(path) == other:
                return (
                    f"{path.name} already holds the memory of scope {other!r}; scope "
                    f"{scope_id!r} was not allowed to overwrite it, and nothing was recorded. "
                    "The two ids lead to the same file name; rename one of them in fleet.yaml."
                )
    return None


def ensure_scope_files_free(
    fleet: Any, scope_id: str, summaries_dir: str | Path, kinds: Sequence[str] = _ALL_KINDS
) -> None:
    """Raise :class:`ScopeFileConflict` BEFORE anything is recorded or judged when
    :func:`scope_files_conflict` finds one (ADR 0002 addendum D5)."""
    problem = scope_files_conflict(fleet, scope_id, summaries_dir, kinds)
    if problem is not None:
        raise ScopeFileConflict(problem)
