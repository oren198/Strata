"""#282: a context line that names a fleet scope none of its source notes names.

Flags only: the summary is written as the judge's answer made it. Scope ids are matched as whole
tokens, never scope names, and the scope's own id never counts."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING

from strata.publication import read_publication
from strata.record_store import UNKNOWN_SOURCE
from strata.set_aside import HEAD_PATTERN

if TYPE_CHECKING:
    from strata.fleet_config import FleetConfig
    from strata.record_store import RecordStore

#: the engine's own prefix on a departure line (``scope_manager.departure_label``) or a set-aside
#: mark (#322): the scope it names is the rule's, written by the engine, not by the summary step
_DEPARTURE_LABEL_RE = re.compile(rf"\A{HEAD_PATTERN} \S+ \([^)]*\): ")

#: a line that names a scope its sources do not; one event per line
FLAG_KIND = "summary_line_unsourced_scope"
#: changed lines that could not be checked, their sources being unknown; the value counts them
UNCHECKED_KIND = "summary_line_scope_unchecked"


def _named(text: str, scope_id: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(scope_id)}(?![\w-])", text) is not None


def named_scopes(line: str, scope_ids: Sequence[str], own: str) -> list[str]:
    """The ids of *scope_ids*, other than *own*, that *line* names."""
    line = _DEPARTURE_LABEL_RE.sub("", line)
    return [s for s in scope_ids if s != own and _named(line, s)]


def unsourced_scopes(named: Sequence[str], sources: Iterable[str], present: set[str]) -> list[str]:
    """The ids of *named* that no text of *sources* names and that are not *present*: the scopes
    the source notes came from and the source items were published by."""
    texts = list(sources)
    return [s for s in named if s not in present and not any(_named(t, s) for t in texts)]


def source_scopes(
    item_ids: Sequence[str], *, record_store: RecordStore, fleet: FleetConfig, summaries_dir: str
) -> set[str]:
    """The scopes *item_ids* come from: a note's contributor, a published item's publisher and
    origin."""
    found: set[str] = set()
    for item_id in item_ids:
        note = record_store.get_contribution(item_id)
        if note is not None:
            found.add(note.contributor.scope_id)
    for scope in fleet.scopes:
        for item in read_publication(scope.id, summaries_dir=summaries_dir):
            if item.id in item_ids:
                found.update(s for s in (scope.id, item.origin_scope_id, item.relay_scope_id) if s)
    return found


def source_texts(rests_on: Sequence[str], texts: Mapping[str, str]) -> list[str] | None:
    """The source texts of a line, or ``None`` when its sources are not all known."""
    if not rests_on or UNKNOWN_SOURCE in rests_on:
        return None
    found = [texts.get(i, "") for i in rests_on]
    return found if all(found) else None
