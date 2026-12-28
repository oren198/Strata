"""1.25 A1: "what happened to my note?", answered mechanically on read.

For an ADMITTED note (:attr:`ContributionState.accepted`) a read adds four keys:

- ``admitted_at``: the judgment's ``created_at``.
- ``in_summary``: whether the CURRENT summary rests on the note, from what the engine already
  stores about that, never from the text:
  - a context note: the `context_lineage` rows stored for exactly the current context text
    (:func:`strata.lineage.context_hash`). True when a line names the note. ``None`` when no
    lineage is stored for that text: the engine cannot say, and the read does not guess;
  - a directive: its own id among the summary's directives (a directive keeps its
    contribution id in the summary).
- ``dropped_at`` / ``dropped_by``: when the note left the summary and the id of the row that
  records it: for a context note a `context_line_drops` row (before 1.25 a
  `condensation_drops` row); for a directive, its newest `directive_drops` row (1.25 B3) when one
  exists, else its `retirements` row (a retirement that was restored does not count). Both are
  ``None`` while the note is in the summary, while ``in_summary`` is ``None``, and when no row
  records the leaving.

A context note's drop row counts only if no lineage stored at a LATER summary version still
names the note: a row from before the note came back (or from a reword the lineage kept) does
not say when it left.

Reads only. Nothing here writes, judges or changes a summary.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from strata.record_store import UNKNOWN_SOURCE, read_as

_logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from strata.record_store import ContributionState, Judgment, RecordStore
    from strata.summary_store import SummaryStore


@dataclass(frozen=True)
class SummaryMembership:
    """Which admitted notes the current summary of one scope rests on."""

    directive_ids: frozenset[str]
    context_ids: frozenset[str] | None
    """The ids the current context lines rest on; ``None`` when the rows can't be read."""
    unknown_since: int | None = None
    """The newest ``since_version`` among lines of unknown sources, ``None`` when there are none.
    Such a line could rest on a note admitted at or before that version."""
    admitted_version: Mapping[str, int | None] = field(default_factory=dict)

    def in_summary(self, contribution_id: str, decision: str) -> bool | None:
        if decision == "accept_as_directive":
            return contribution_id in self.directive_ids
        if self.context_ids is None:
            return None
        if contribution_id in self.context_ids:
            return True
        if self.unknown_since is None:
            return False
        # a line of unknown sources that was there before the note was admitted can't rest on it;
        # only one that could postdate the note leaves the answer unknown (1.25 B1)
        version = self.admitted_version.get(contribution_id)
        return False if version is not None and self.unknown_since < version else None


def summary_membership(
    scope_id: str, *, record_store: RecordStore, summary_store: SummaryStore, seed: bool = True
) -> SummaryMembership:
    """The current summary's directive ids and context lineage for *scope_id*. With *seed* false
    the line rows of a store from before 1.25 are worked out and not written."""
    summary = summary_store.read(scope_id)
    if summary is None:
        return SummaryMembership(frozenset(), frozenset())
    directive_ids = frozenset(d.id for d in summary.directives)
    # the rows mirror the file; a store from before 1.25 is seeded here, on first read
    try:
        read = record_store.sync_context_lines if seed else record_store.read_context_lines
        rows = read(scope_id, summary.version, summary.context)
    except Exception:  # noqa: BLE001 — a read never fails because of the mirror
        _logger.warning("context lines of %s not synced", scope_id, exc_info=True)
        rows = record_store.current_context_lines(scope_id)
        if "\n".join(r.text for r in rows) != summary.context:
            return SummaryMembership(directive_ids, None)  # unsure: null, never a guess
    unknown = [r.since_version for r in rows if r.rests_on == [UNKNOWN_SOURCE]]
    return SummaryMembership(
        directive_ids,
        frozenset(i for r in rows for i in r.rests_on if i != UNKNOWN_SOURCE),
        max(unknown) if unknown else None,
        record_store.admitted_versions(scope_id),
    )


def note_status(
    contribution_id: str,
    scope_id: str,
    state: ContributionState,
    judgment: Judgment | None,
    *,
    record_store: RecordStore,
    summary_store: SummaryStore,
    seed: bool = True,
) -> dict | None:
    """The four note keys for an admitted note, or ``None`` for any other (declined, pending,
    held, rejected, lapsed, an engine note): those get none of the keys."""
    if not state.accepted or judgment is None:
        return None
    membership = summary_membership(
        scope_id, record_store=record_store, summary_store=summary_store, seed=seed
    )
    stands = read_as(judgment.decision, judgment.disposition)
    in_summary = membership.in_summary(contribution_id, stands)
    dropped_at: str | None = None
    dropped_by: str | None = None
    if in_summary is False:
        row = _leaving_row(contribution_id, scope_id, stands, record_store)
        if row is not None:
            dropped_at, dropped_by = row
    return {
        "admitted_at": judgment.created_at,
        "in_summary": in_summary,
        "dropped_at": dropped_at,
        "dropped_by": dropped_by,
    }


def admitted_not_in_summary_ids(
    scope_id: str, *, record_store: RecordStore, summary_store: SummaryStore
) -> list[str]:
    """Ids of *scope_id*'s admitted notes whose ``in_summary`` is False. A context note whose
    membership the engine cannot say (no lineage for the current text) is not listed."""
    membership = summary_membership(
        scope_id, record_store=record_store, summary_store=summary_store
    )
    return [
        s.contribution_id
        for s in record_store.list_contribution_states(scope_id=scope_id)
        if s.accepted
        and s.decision is not None
        and membership.in_summary(s.contribution_id, read_as(s.decision, s.disposition)) is False
    ]


def _leaving_row(
    contribution_id: str, scope_id: str, decision: str, record_store: RecordStore
) -> tuple[str, str] | None:
    """``(created_at, id)`` of the newest row recording the note's leaving, or ``None``."""
    if decision == "accept_as_directive":
        drops = record_store.list_directive_drops(scope_id=scope_id, directive_id=contribution_id)
        if drops:  # 1.25 B3: the write that dropped it recorded it, by whatever path
            return drops[-1].created_at, drops[-1].id  # oldest first: the newest is its leaving
        retirement = record_store.retirement_for_directive(contribution_id, scope_id=scope_id)
        if retirement is None or record_store.restoration_of(retirement.id) is not None:
            return None  # never retired, or retired and restored: not what took it out
        return retirement.created_at, retirement.id
    standing = {i for line in record_store.current_context_lines(scope_id) for i in line.rests_on}
    if contribution_id not in standing:
        for drop in reversed(record_store.list_context_line_drops(scope_id=scope_id)):
            if contribution_id in drop["dropped_ids"]:
                return drop["created_at"], drop["id"]
    # history from before 1.25, which has no line rows
    drops = record_store.list_condensation_drops(scope_id=scope_id, contribution_id=contribution_id)
    if not drops:
        return None
    newest = drops[-1]  # list_condensation_drops is oldest first
    later = record_store.context_lineage_versions_naming(scope_id, contribution_id)
    if any(version > newest.summary_version for version in later):
        return None  # a later stored context still rested on the note: this row is not its leaving
    return newest.created_at, newest.id
