"""Labels that sit on one line: subject, skill and session id (1.23.0).

The judge's prompt, the summary file, the operator file and the publication file write a
subject, a skill and a session id on one line each. A value with a line break could add lines
that look as if the engine wrote them. Nothing is refused: a value with a line break is put on
one line, and the caller says so. Stored rows stay as written, so rendering and comparing code
use :func:`collapse` as well.
"""

from __future__ import annotations

import re

# C0 (U+0000-U+001F), DEL (U+007F), C1 (U+0080-U+009F), and the line and paragraph separators.
_BREAKS = "\u0000-\u001f\u007f-\u009f  "
_RUN = re.compile(f"[{_BREAKS}]+")
_ANY = re.compile(f"[{_BREAKS}]")


def is_single_line(value: str) -> bool:
    """False when *value* has a control character (C0, DEL, C1) or U+2028 / U+2029."""
    return _ANY.search(value) is None


def collapse(value: str | None) -> str | None:
    """Return *value* on one line.

    The same object comes back when it is already on one line. Otherwise each run of those
    characters, with the whitespace around it, becomes one space and the ends are stripped.
    ``None`` stays ``None``, and so does a value with nothing left after that (the caller then
    treats the label as unset).
    """
    if value is None or is_single_line(value):
        return value
    pieces = [piece.strip() for piece in _RUN.split(value)]
    return " ".join(piece for piece in pieces if piece) or None


def collapse_keyed(value: str | None) -> str | None:
    """:func:`collapse` for comparing or looking up a label: an empty label is ``None`` too."""
    collapsed = collapse(value)
    return collapsed if collapsed else None


def note_for(field: str) -> str:
    """The one sentence a result carries when *field* was put on one line."""
    return f"The {field} was put on one line."


def collapse_noting(value: str | None, field: str, notes: list[str]) -> str | None:
    """:func:`collapse`, appending :func:`note_for` to *notes* when the value changed."""
    collapsed = collapse(value)
    if collapsed is not value and value is not None:
        notes.append(note_for(field))
    return collapsed


#: Skill names the engine uses for its own writers. A session bound under one of them can pass
#: for the engine in the record, so binding warns. It still binds: nothing that works is refused.
RESERVED_SKILLS = frozenset({"operator", "scope-manager", "mechanical-propagation"})


def is_reserved_skill(skill: str | None) -> bool:
    """True when *skill* is one of :data:`RESERVED_SKILLS`, in any case, on one line."""
    collapsed = collapse(skill)
    return collapsed is not None and collapsed.casefold() in RESERVED_SKILLS


def reserved_skill_warning(skill: str | None) -> str | None:
    """The warning for a reserved skill name, or ``None`` for any other value."""
    if not is_reserved_skill(skill):
        return None
    return (
        f"The skill name {collapse(skill)!r} is one the engine uses for its own writes. "
        "It binds, but its contributions can pass for the engine's in the record. "
        "Consider another name."
    )
