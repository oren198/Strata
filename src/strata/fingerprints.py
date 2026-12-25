"""What a finding is about, as one hash (1.26 S6a, #268).

A judge words the same problem differently every time, so a finding is recognised by the items it
is about: its kind, their ids, and a sha256 of each item's text with the whitespace collapsed. The
judge's wording, dates and counters are left out. The hash changes when an involved text changes.
Reads only.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING

from strata.operator import read_operator_layer
from strata.publication import read_publication

if TYPE_CHECKING:
    from strata.fleet_config import FleetConfig
    from strata.record_store import RecordStore
    from strata.summary_store import Directive, SummaryStore


def canonical(text: str) -> str:
    """*text* stripped, with every run of whitespace as one space."""
    return " ".join(text.split())


def by_operator(directive: Directive) -> bool:
    """Did the operator write *directive* into the summary in person (``strata operator
    supersede``)?"""
    return directive.source_scope_id == "operator" and directive.source_skill == "operator"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fingerprint(kind: str, texts: Mapping[str, str]) -> str:
    """The fingerprint of a finding of *kind* about the items in *texts* (id to text)."""
    items = [[item_id, _sha256(canonical(texts[item_id]))] for item_id in sorted(texts)]
    return _sha256(json.dumps([kind, items]))


class ItemTexts:
    """The current text of any item, by id: a directive as its scope's summary holds it, a
    publication, an operator directive, a held context, or else the note as it was sent. An id
    with no text anywhere has the empty text. The files are read once, on first use."""

    def __init__(
        self, *, record_store: RecordStore, summary_store: SummaryStore, fleet: FleetConfig
    ) -> None:
        self._store = record_store
        self._summaries = summary_store
        self._fleet = fleet
        self._texts: dict[str, str] | None = None
        self._operator: dict[str, str] = {}

    def _load(self) -> dict[str, str]:
        if self._texts is None:
            self._texts = {}
            folder = str(self._summaries.summaries_dir)
            for scope in self._fleet.scopes:
                for published in read_publication(scope.id, summaries_dir=folder):
                    self._texts[published.id] = published.content
                for item in read_operator_layer(scope.id, summaries_dir=folder):
                    self._texts[item.id] = item.content
                    self._operator[item.id] = scope.id
                summary = self._summaries.read(scope.id)
                for directive in summary.directives if summary is not None else ():
                    self._texts[directive.id] = directive.content
                    if by_operator(directive):
                        self._operator[directive.id] = scope.id
        return self._texts

    def operator_scope(self, item_id: str) -> str | None:
        """The scope an operator directive is attached to; ``None`` when *item_id* is not one."""
        self._load()
        return self._operator.get(item_id)

    def of(self, item_ids: Iterable[str]) -> dict[str, str]:
        """``{id: text}`` for *item_ids*."""
        return {item_id: self._text(item_id) for item_id in item_ids}

    def _text(self, item_id: str) -> str:
        current = self._load().get(item_id)
        if current is not None:
            return current
        held = self._store.get_held_condense(item_id)
        if held is not None:
            return held.new_context
        notice = self._store.get_pending_notice(item_id)
        note = self._store.get_contribution(notice.contribution_id if notice else item_id)
        return "" if note is None else note.content
