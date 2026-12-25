"""#282: a context line that names a fleet scope none of its source notes names.

Flags only: the summary is written as the judge's answer made it. Scope ids are matched as whole
tokens, never scope names, and the scope's own id never counts."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence

from strata.record_store import UNKNOWN_SOURCE

#: the engine's own prefix on a departure line (``scope_manager.departure_label``): the scope it
#: names is the rule's, written by the engine, not by the summary step
_DEPARTURE_LABEL_RE = re.compile(r"\ADeparture from \S+ \([^)]*\): ")

#: a line that names a scope its sources do not; one event per line
FLAG_KIND = "summary_line_unsourced_scope"
#: changed lines that could not be checked, their sources being unknown; the value counts them
UNCHECKED_KIND = "summary_line_scope_unchecked"


def _named(text: str, scope_id: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(scope_id)}(?![\w-])", text) is not None


def unsourced_scopes(
    line: str, sources: Iterable[str], scope_ids: Sequence[str], own: str
) -> list[str]:
    """The ids of *scope_ids*, other than *own*, that *line* names and no text of *sources*
    does."""
    texts = list(sources)
    line = _DEPARTURE_LABEL_RE.sub("", line)
    return [
        s
        for s in scope_ids
        if s != own and _named(line, s) and not any(_named(t, s) for t in texts)
    ]


def source_texts(rests_on: Sequence[str], texts: Mapping[str, str]) -> list[str] | None:
    """The source texts of a line, or ``None`` when its sources are not all known."""
    if not rests_on or UNKNOWN_SOURCE in rests_on:
        return None
    found = [texts.get(i, "") for i in rests_on]
    return found if all(found) else None
