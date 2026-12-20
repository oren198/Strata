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
  records it, a `condensation_drops` row for a context note or a `retirements` row for a
  directive (a retirement that was restored does not count). Both are ``None`` while the note
  is in the summary, while ``in_summary`` is ``None``, and when no row records the leaving.

A context note's drop row counts only if no lineage stored at a LATER summary version still
names the note: a row from before the note came back (or from a reword the lineage kept) does
not say when it left.

Reads only. Nothing here writes, judges or changes a summary.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from strata.lineage import context_hash, context_lines

if TYPE_CHECKING:
    from strata.record_store import ContributionState, Judgment, RecordStore
    from strata.summary_store import SummaryStore


@dataclass(frozen=True)
class SummaryMembership:
    """Which admitted notes the current summary of one scope rests on."""

    directive_ids: frozenset[str]
    context_ids: frozenset[str] | None
    """``None`` when the context has text but no lineage is stored for exactly that text."""

    def in_summary(self, contribution_id: str, decision: str) -> bool | None:
        if decision == "accept_as_directive":
            return contribution_id in self.directive_ids
        if self.context_ids is None:
            return None
        return contribution_id in self.context_ids


def summary_membership(
    scope_id: str, *, record_store: RecordStore, summary_store: SummaryStore
) -> SummaryMembership:
    """The current summary's directive ids and context lineage for *scope_id*."""
    summary = summary_store.read(scope_id)
    if summary is None:
        return SummaryMembership(frozenset(), frozenset())
    directive_ids = frozenset(d.id for d in summary.directives)
    if not context_lines(summary.context):
        return SummaryMembership(directive_ids, frozenset())  # an empty context rests on nothing
    lineage = record_store.context_lineage_for(scope_id, context_hash(summary.context))
    if lineage is None:
        return SummaryMembership(directive_ids, None)
    return SummaryMembership(
        directive_ids, frozenset(i for entry in lineage for i in entry.sources)
    )


def note_status(
    contribution_id: str,
    scope_id: str,
    state: ContributionState,
    judgment: Judgment | None,
    *,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> dict | None:
    """The four note keys for an admitted note, or ``None`` for any other (declined, pending,
    held, rejected, lapsed, an engine note): those get none of the keys."""
    if not state.accepted or judgment is None:
        return None
    membership = summary_membership(
        scope_id, record_store=record_store, summary_store=summary_store
    )
    in_summary = membership.in_summary(contribution_id, judgment.decision)
    dropped_at: str | None = None
    dropped_by: str | None = None
    if in_summary is False:
        row = _leaving_row(contribution_id, scope_id, judgment.decision, record_store)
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
        and membership.in_summary(s.contribution_id, s.decision) is False
    ]


def _leaving_row(
    contribution_id: str, scope_id: str, decision: str, record_store: RecordStore
) -> tuple[str, str] | None:
    """``(created_at, id)`` of the newest row recording the note's leaving, or ``None``."""
    if decision == "accept_as_directive":
        retirement = record_store.retirement_for_directive(contribution_id, scope_id=scope_id)
        if retirement is None or record_store.restoration_of(retirement.id) is not None:
            return None  # never retired, or retired and restored: not what took it out
        return retirement.created_at, retirement.id
    drops = record_store.list_condensation_drops(scope_id=scope_id, contribution_id=contribution_id)
    if not drops:
        return None
    newest = drops[-1]  # list_condensation_drops is oldest first
    later = record_store.context_lineage_versions_naming(scope_id, contribution_id)
    if any(version > newest.summary_version for version in later):
        return None  # a later stored context still rested on the note: this row is not its leaving
    return newest.created_at, newest.id
