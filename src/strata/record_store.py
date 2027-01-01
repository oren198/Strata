"""Strata record store — the persistence layer for the append-only contribution log.

This module owns all SQLite access.  It is the authoritative source of truth for:
  - The **record**: the append-only, immutable log of every contribution ever
    accepted into a scope (see CONTEXT.md § Record).
  - Judgments: the scope-manager's verdict on each contribution, plus the
    failed-judgment *events* that are deliberately not verdicts — carrying
    the mechanical ``judge_failed`` marker (issue #118) when the judge run
    ended in failure, so "attempted, judge errored" is legible on a read
    surface instead of looking like "no verdict yet".
  - The operator's own record (``operator_acts``) and retirement events
    (``retirements``) — ADR 0008. Two separate tables because the operator
    acts in two capacities: writing the operator stratum itself (not judged,
    never enters a scope's record) versus correcting a scope's native memory
    in person (a judgment, lives in that scope's own record). See
    :mod:`strata.operator` for the primitives built on top of these tables.
  - The publication channel's own record (``publication_acts`` +
    ``publication_judgments`` + ``publication_judgment_attempts``) — ADR
    0007. Every publish/withdraw act on a scope's curated outward face,
    distinct from its contribution record, plus the failed-judgment events a
    ``judge_publication()`` call leaves behind (mirroring
    ``judgment_attempts``' issue #57 / #118 treatment) so a judge crash mid-
    publication is legible rather than indistinguishable from an act nobody
    ever judged; see :mod:`strata.publication` for the primitives built on
    top of these tables.

Fleet configuration (strata, scopes, edges) is no longer stored here.  Under
ADR 0002 it lives in ``fleet.yaml`` and is held in memory by
:class:`~strata.fleet_config.FleetConfig`.  The ``scope_id`` column in
``contributions`` is an unvalidated string; scope-existence and active-status
checks are enforced at the application layer via the in-memory
:class:`~strata.fleet_config.FleetConfig`.

Design decisions
----------------
- Pure Python, synchronous ``sqlite3`` (stdlib).  No ORM, no SQLAlchemy.
- Foreign-key enforcement is turned on for every connection via
  ``PRAGMA foreign_keys = ON``.
- ``RecordStore`` is a context-manager-friendly class: open on construct,
  close via ``.close()`` or ``__exit__``.
- IDs are short, prefixed, human-readable in logs:
    ``c_<6hex>``   contributions
    ``j_<6hex>``   judgments
    ``op_<6hex>``  operator acts (ADR 0008)
    ``ret_<6hex>`` retirement events (ADR 0008)
    ``pub_<6hex>`` publication acts (ADR 0007) — a publish act's id doubles
                   as its published item's id
    ``pubj_<6hex>`` publication judgments (ADR 0007)
    ``pubja_<6hex>`` publication judgment attempts (failed judge_publication()
                   events, mirroring ``ja_``)
    ``ce_<6hex>``  change events (ADR 0014 D5) — the structured half of an
                   input-change notice. Distinct from the CHANGE ID a row
                   carries, which the writer of the change mints.

Vocabulary throughout follows CONTEXT.md verbatim.
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
from collections.abc import Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from strata.fleet_config import FleetConfig
from strata.metrics import MetricEvent, log_failure_once
from strata.single_line import collapse
from strata.summary_store import SummaryStore
from strata.supersedes import supersedes_ids

# ---------------------------------------------------------------------------
# ID helpers
# ---------------------------------------------------------------------------


def _new_contribution_id() -> str:
    # 8 bytes (16 hex chars): token_hex(3) had ~50% collision odds by ~5k
    # rows (birthday bound on 16.7M values), and a collision is an
    # IntegrityError → failed contribute.
    return f"c_{secrets.token_hex(8)}"


def _new_judgment_id() -> str:
    return f"j_{secrets.token_hex(8)}"


def _new_directive_proposal_id() -> str:
    return f"dp_{secrets.token_hex(8)}"


def _new_pending_notice_id() -> str:
    return f"pn_{secrets.token_hex(8)}"


def _new_amendment_intent_id() -> str:
    return f"ai_{secrets.token_hex(8)}"


def _new_retirement_request_id() -> str:
    return f"rr_{secrets.token_hex(8)}"


def _new_restore_request_id() -> str:
    return f"rs_{secrets.token_hex(8)}"


def _new_held_condense_id() -> str:
    return f"hc_{secrets.token_hex(8)}"


def _new_review_act_id() -> str:
    return f"ra_{secrets.token_hex(8)}"


def _new_judgment_attempt_id() -> str:
    return f"ja_{secrets.token_hex(8)}"


def _new_operator_act_id() -> str:
    # ADR 0008 D1: operator-stratum act ids are prefixed op_ so they are
    # never mistaken for a contribution id (c_) when they appear as a
    # `supersedes`/`retires` reference — operator-stratum acts never enter a
    # scope's record and vice versa (two capacities, two records).
    return f"op_{secrets.token_hex(8)}"


def _new_fleet_proposal_id() -> str:
    return f"fcp_{secrets.token_hex(8)}"


def _new_fleet_structure_act_id() -> str:
    return f"fsa_{secrets.token_hex(8)}"


def _new_candidate_id() -> str:
    return f"rc_{secrets.token_hex(8)}"


def _new_retirement_id() -> str:
    return f"ret_{secrets.token_hex(8)}"


def _new_condensation_drop_id() -> str:
    return f"cd_{secrets.token_hex(8)}"


def _new_directive_drop_id() -> str:
    return f"dd_{secrets.token_hex(8)}"


def _new_claim_carrier_check_id() -> str:
    return f"ccc_{secrets.token_hex(8)}"


def _new_operator_evidence_id() -> str:
    return f"oev_{secrets.token_hex(8)}"


def _new_publication_act_id() -> str:
    # ADR 0007 D1/D2: publication acts are prefixed pub_ — this id doubles as
    # a published item's own id once accepted (see strata.publication).
    return f"pub_{secrets.token_hex(8)}"


def _new_relation_call_id() -> str:
    return f"rc_{secrets.token_hex(8)}"


def _new_publication_judgment_id() -> str:
    return f"pubj_{secrets.token_hex(8)}"


def _new_publication_judgment_attempt_id() -> str:
    return f"pubja_{secrets.token_hex(8)}"


def _new_claim_correction_id() -> str:
    return f"cc_{secrets.token_hex(8)}"


def _new_change_event_id() -> str:
    # ADR 0014 D5: the structured half of a `manager-refresh` contribution.
    # Distinct from the CHANGE ID it carries, which is minted by the writer of
    # the input change and shared by every event and derived change belonging
    # to that one wave (ADR 0014 D4).
    return f"ce_{secrets.token_hex(8)}"


# ---------------------------------------------------------------------------
# Domain models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ContributorRef:
    """Provenance metadata for a contribution.

    Captures the contributing agent's ``(scope, skill, session, timestamp)``
    provenance as required by CONTEXT.md § Provenance. ``skill`` is optional
    (issue #121): agent identity is scope + session, and a skill carries a
    body or it is omitted — so a skill-less binding records ``skill=None``
    rather than a bare placeholder name.
    """

    scope_id: str
    skill: str | None
    session_id: str
    ts: str


@dataclass(frozen=True)
class Contribution:
    """An agent's submission of memory to a scope's scope-manager.

    The ``proposed_classification`` is the contributor's hint; the scope-manager
    may reclassify it in either direction when recording a judgment.

    This record is **never** updated after it is appended — it is part of the
    append-only log (see CONTEXT.md § Record).
    """

    id: str
    scope_id: str
    content: str
    proposed_classification: Literal["directive", "context"]
    subject: str | None
    supersedes: str | None
    contributor: ContributorRef
    created_at: str
    acted_on: str | None = None
    """The item this contribution reports acting on (ADR 0017 P1, v1.15) — an FK to
    another contribution's id. Mutually exclusive with `supersedes`, rejected together
    at the app boundary (`validate_acted_on`): a correction is the judge's call, not the
    contributor's. Defaults to None so every pre-P1 call site building a Contribution by
    hand (tests, fixtures) keeps working unchanged."""
    acted_on_operator_item: str | None = None
    """The OPERATOR directive this contribution reports acting on (ADR 0017 P5,
    v1.16) — an FK to `operator_acts.id`, never `contributions.id`: operator
    directives never enter a scope's own record (ADR 0008 D4), so they need their
    own target column. Mutually exclusive with `acted_on` (enforced by a CHECK in
    migration 0018, not only at the app boundary) — an outcome names exactly one
    kind of directive. The write boundary (`validate_acted_on`) accepts a single
    `acted_on` argument from the caller and resolves which column it belongs in."""
    raised_from: str | None = None
    """ADR 0017 P5, v1.16: set on a contribution the ENGINE minted (never an agent)
    to raise a `failed` directive-outcome to the directive's issuing scope — the
    id of the outcome contribution that caused the raise. A raised contribution is
    never itself raised again (the mechanism stops at the issuer): callers check
    this is None before raising further. Excluded from write-back/session stats
    (it counts as the reporter's provenance for record purposes, but is not a
    second act by the reporter) and reported separately as system-raised."""
    adopted_from: str | None = None
    """The held proposal this contribution adopts — an FK to another contribution's
    id (migration 0022). Set only on an ordinary contribution from a session bound
    to the target scope, naming a proposal that another position made to that
    same scope (validated at the write boundary, `validate_adopted_from`). A
    directive admitted from it carries the link as provenance."""
    ends: str | None = None
    """The end condition the directive this contribution creates is to carry (migration
    0026), as the JSON of a validated :class:`~strata.summary_store.EndCondition`
    (`strata.forgetting.validate_ends`); ``None`` for no end condition."""
    fulfils: str | None = None
    """The id of a judged-condition directive this contribution is evidence for (migration
    0026); validated at the write boundary (`strata.forgetting.validate_fulfils`)."""
    received_via: str | None = None
    """How the contribution reached the record (migration 0030, ADR 0019 D5): ``"http"`` for one
    sent to ``POST /contribute``, ``"http+token"`` when that request also carried the Console token,
    and ``None`` for everything else. A mark for the people who read the record: it is never part
    of a prompt, and nothing decides anything by it."""


@dataclass(frozen=True)
class Judgment:
    """The scope-manager's verdict on a contribution.

    Exactly one judgment per contribution; a second attempt raises an
    ``IntegrityError`` (UNIQUE constraint on ``contribution_id``).
    """

    id: str
    contribution_id: str
    decision: Literal["accept_as_directive", "accept_as_context", "decline"]
    judged_by: str
    notes: str | None
    created_at: str
    summary_version: int | None = None
    """The summary ``version`` this judgment's amendment wrote (migration 0013).

    Shared by every accepted row of one batch (ADR 0011 D3: one write);
    ``None`` for a decline and for rows judged before the column existed."""

    disposition: str | None = None
    """ADR 0018 (migration 0028): ``None`` when no review applied (today's behaviour), else
    ``held`` | ``approved`` | ``rejected`` | ``lapsed``. It sits beside the verdict, which is
    never overwritten: a held ``accept_as_directive`` was not admitted."""


@dataclass(frozen=True)
class AmendmentIntent:
    """One write-ahead intent for an amendment (migration 0029, v1.22 P2)."""

    id: str
    scope_id: str
    expected_version: int
    state: Literal["pending", "done", "abandoned", "suspect"]
    payload_json: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class HeldCondense:
    """A condense the context-loss guard held (1.24 slice 2c): the proposed text, its lineage and
    drop list, kept for the operator until it is approved, retried or lapses."""

    id: str
    scope_id: str
    contribution_ids: list[str]
    new_context: str
    lineage: list
    dropped_note_ids: list[str]
    old_words: int
    new_words: int
    summary_version: int
    reason: str
    created_at: str
    disposition: Literal["held", "approved", "retried", "lapsed"]
    resolved_at: str | None
    resolved_note: str | None


@dataclass(frozen=True)
class HeldJudgment:
    """A judgment held for the operator (ADR 0018): which contribution, where, since when."""

    contribution_id: str
    scope_id: str
    decision: str
    held_at: str


#: ``rests_on`` of a line whose sources are not known (1.25 B1); never invented
UNKNOWN_SOURCE = "unknown"


def _known(rests_on: Sequence[str]) -> list[str]:
    return [i for i in rests_on if i != UNKNOWN_SOURCE]


@dataclass(frozen=True)
class ContextLine:
    """One line of a scope's context at a summary version (``context_lines``, 1.25 B1)."""

    position: int
    line_id: str
    text: str
    rests_on: list[str]
    since_version: int


@dataclass(frozen=True)
class RestoreRequest:
    """A bound session's own ``strata_restore`` under ``supervised`` / ``manual`` (1.25 A3):
    waiting for the operator. The directive stays retired until it is approved."""

    id: str
    scope_id: str
    directive_id: str
    reason: str
    actor_session_id: str
    requested_at: str
    disposition: Literal["held", "approved", "rejected", "lapsed"]
    resolution: str | None

    @property
    def meaning_check(self) -> dict | None:
        """The stored meaning check (1.27, #331), kept as JSON in ``resolution``."""
        if not (self.resolution or "").startswith('{"'):
            return None
        try:
            return json.loads(self.resolution).get("meaning_check")
        except (ValueError, AttributeError):
            return None


@dataclass(frozen=True)
class RetirementRequest:
    """A bound session's own ``strata_retire`` at level 1 (ADR 0018 D5): actor session, kind,
    notice and time, awaiting the operator. The directive keeps binding until it is approved."""

    id: str
    scope_id: str
    directive_id: str
    kind: Literal["currency", "correction"]
    notice: str
    actor_session_id: str
    requested_at: str
    disposition: Literal["held", "approved", "rejected", "lapsed"]
    reason: str | None


@dataclass(frozen=True)
class ReviewAct:
    """The operator's review act (ADR 0018 D4/D8): who, what, why, and the resulting directive."""

    id: str
    item_id: str
    scope_id: str
    action: Literal["approve", "reject", "lapse", "keep_context"]
    actor: str
    reason: str | None
    directive_id: str | None
    created_at: str


#: The mechanical failed-judgment marker (issue #118).  Written on a
#: :class:`JudgmentAttempt` when the scope-manager's ``judge()`` call failed and
#: its own corrective re-asks are exhausted, so the judge run is over and the
#: contribution is stranded until an explicit re-judge.  Mechanical: no judge or
#: LLM decides this, and it is NOT a verdict — see :class:`JudgmentAttempt`.
JUDGE_FAILED = "judge_failed"


#: Verdicts that admit a contribution into a scope's memory (issue #145).
#:
#: This is the one definition of "accepted". A ``decline`` is the
#: scope-manager rejecting a proposal: it never enters the summary, so it is
#: not in the set. The record, the scope manager, the acted-on check, the
#: freshness evaluator, and the MCP session counter all read this constant.
#: Hosts should too (``from strata import ACCEPTED_DECISIONS``) rather than
#: restate the pair. Adding a verdict to the judgment ``decision`` Literal
#: without adding it here is a bug the suite catches.
ACCEPTED_DECISIONS: frozenset[str] = frozenset({"accept_as_directive", "accept_as_context"})


@dataclass(frozen=True)
class ReviewActKind:
    """What one kind of review act means to everything that reads or writes it."""

    disposition: str
    """What the held judgment reads as afterwards."""
    stands_as: str | None
    """``directive``, ``context`` or ``None``: where the note stands after the act on a held
    directive."""
    note_label: str
    """How the contributing scope's perspective line begins."""
    cli_label: str
    """What the CLI says the item was."""


#: Every act the ``review_acts`` table allows. A new kind goes here, in the migration and in
#: ``ReviewAct.action``; a test fails when the three differ or a reader ignores one.
REVIEW_ACTIONS: dict[str, ReviewActKind] = {
    "approve": ReviewActKind("approved", "directive", "approved", "approved"),
    "reject": ReviewActKind("rejected", None, "rejected", "rejected"),
    "lapse": ReviewActKind("lapsed", None, "lapsed", "lapsed (nothing applied)"),
    "keep_context": ReviewActKind("kept_context", "context", "kept as context", "kept as context"),
}

#: ``judgments.disposition`` as it is read: see migration 0054.
_DISPOSITION = (
    "CASE WHEN {0}disposition = 'rejected' AND {0}weaker_than IS NOT NULL "
    "THEN 'kept_context' ELSE {0}disposition END AS disposition"
)


def standing(decision: str | None, disposition: str | None) -> str | None:
    """Where a judged note stands: ``directive``, ``context``, or ``None`` when it is not in
    memory."""
    if disposition == "kept_context":
        return "context"
    if decision is None or not verdict_admits(decision) or disposition not in (None, "approved"):
        return None
    return "directive" if decision == "accept_as_directive" else "context"


def read_as(decision: str | None, disposition: str | None) -> str | None:
    """The verdict to read a note's place in memory by: a note the operator kept as context
    (#321) is looked for in the context, whatever the judge's verdict on record says."""
    return "accept_as_context" if disposition == "kept_context" else decision


def verdict_admits(decision: str | None) -> bool:
    """Does this VERDICT admit? True for exactly ``accept_as_directive`` and
    ``accept_as_context``; False for ``decline``, ``None`` (no verdict) and any other string.

    The lower-level check (``from strata import verdict_admits``): it reads the verdict alone.
    To ask whether a CONTRIBUTION was admitted, read :attr:`ContributionState.accepted`. Use this
    rather than testing membership in :data:`ACCEPTED_DECISIONS`.
    """
    return decision in ACCEPTED_DECISIONS


#: The engine default for the recency window (ADR 0011 D2): how many of the
#: newest contributions :meth:`RecordStore.list_recent_contributions` returns
#: to the judgment and refresh paths.  Deployments override it via
#: ``Settings.recency_window_size`` (``STRATA_RECENCY_WINDOW_SIZE``); this
#: constant is the fallback for library callers with no settings in hand.
RECENCY_WINDOW_SIZE = 20


#: The engine default for a record page (issue #130): how many contributions
#: one :meth:`RecordStore.page_record` page carries when the caller does not
#: name a size.  20 matches the recency window the judgment path already reads
#: (:data:`RECENCY_WINDOW_SIZE`) — the same "how much recent record is worth
#: looking at" answer, asked by a reader instead of a judge.  Deployments
#: override it via ``Settings.record_page_size``
#: (``STRATA_RECORD_PAGE_SIZE``); this constant is the fallback for library
#: callers with no settings in hand.
RECORD_PAGE_SIZE = 20


@dataclass(frozen=True)
class JudgmentAttempt:
    """A record of the scope-manager's judgment *failing* on a contribution.

    An event, never a verdict (issue #57): a verdict is an exercise of scope
    authority and only the scope-manager (or operator) may write one, so a
    ``judge()`` failure — API outage, malformed model output — is recorded
    here rather than fabricated as a ``decline``.  Append-only: a contribution
    may accumulate several attempts and still, later, gain exactly one
    judgment once a re-judge succeeds.

    ``outcome`` is :data:`JUDGE_FAILED` when this attempt ended the judge run
    (issue #118), and ``None`` when nothing asserts that it did — every row
    written before the marker existed, so an orphan from before #118 is never
    retroactively claimed to have failed terminally.
    """

    id: str
    contribution_id: str
    error_class: str
    message: str | None
    attempted_at: str
    outcome: Literal["judge_failed"] | None = None


@dataclass(frozen=True)
class ContributionState:
    """One contribution's judgment state, derived for read surfaces (issue #118).

    Not a stored row — a read-time join over the contribution, its judgment,
    and its judgment attempts, so every host renders the same three states
    instead of each re-deriving them:

    - ``judged`` — a verdict exists; ``decision`` carries it.
    - ``judge_failed`` — no verdict, and an attempt carries the mechanical
      :data:`JUDGE_FAILED` marker: the judge was attempted and errored, and
      nothing further will happen without an explicit re-judge.
      ``error_class`` / ``error_message`` / ``failed_at`` describe the last
      such failure.
    - ``pending`` — no verdict and no marker: judgment is in flight, has never
      been attempted, or the contribution is a pre-#118 orphan whose attempts
      predate the marker.  ``failed_attempts`` still counts its attempts
      (issue #57), so an orphan reads as "pending, N failed attempts" rather
      than being retroactively declared terminal.
    - ``held`` — a verdict exists and a review level HELD it for the operator (ADR 0018):
      ``decision`` carries the judge's verdict verbatim, but the contribution was never admitted.
      It is not pending (the judge has spoken) and not accepted.
    - ``note`` — an engine note (:func:`is_engine_note`). The engine wrote the
      row to record that a change notice could not be delivered. It is not
      waiting on a judgment, and it is not a judge outage. The recency window
      still reports these rows as ``pending``, so the judge digest does not
      change.

    ``failed_attempts`` counts every attempt event on the contribution,
    marked or not — including attempts that a later successful re-judge
    superseded, which is why it is meaningful even in the ``judged`` state.

    ``accepted`` is derived, not stored. It is THE answer to "was this contribution admitted",
    and it rides in the serialised state of every read surface. It is True only for a judged
    ``accept_as_directive`` or ``accept_as_context`` that review did not hold: False for a
    decline, for judge_failed, pending and note, and for an item that is held, rejected or lapsed
    (``disposition``). An approved item is accepted. It derives from the verdict AND the
    disposition, in the one derivation (:func:`_derive_contribution_state`).
    """

    contribution_id: str
    state: Literal["judged", "judge_failed", "pending", "note", "held", "dismissed"]
    decision: Literal["accept_as_directive", "accept_as_context", "decline"] | None
    failed_attempts: int
    error_class: str | None
    error_message: str | None
    failed_at: str | None
    accepted: bool
    disposition: str | None = None
    dismissed_reason: str | None = None
    """Why an unjudged note was closed (state ``dismissed``, #280)."""


@dataclass(frozen=True)
class RecentContribution:
    """One row of a scope's recency window (ADR 0011 D2).

    The (contribution, state, judgment-notes) triple the scope-manager's
    RECENT CONTRIBUTIONS digest is built from — assembled by
    :meth:`RecordStore.list_recent_contributions`, which is the only read that
    carries the judgment's notes and the contribution's state together.

    ``state`` and ``decision`` mean exactly what they mean on
    :class:`ContributionState`; ``judgment_notes`` is the verdict explanation
    the judge wrote when this row was judged — written once and stored
    immutably, so nothing in the digest can drift. Both ``decision`` and
    ``judgment_notes`` are ``None`` for a ``pending`` or ``judge_failed`` row,
    which the window routinely contains — including the contribution currently
    under judgment, appended to the record before the window is read.
    """

    contribution: Contribution
    state: Literal["judged", "judge_failed", "pending"]
    decision: Literal["accept_as_directive", "accept_as_context", "decline"] | None
    judgment_notes: str | None
    disposition: str | None = None
    """ADR 0018: ``held`` for a judgment a review scope holds for the operator; the digest renders
    it as held, never as precedent. ``None`` when no review applied (every level-0 row)."""


@dataclass(frozen=True)
class RecordEntry:
    """Everything the record holds on ONE contribution (issue #130).

    The by-id read of a scope's record: the contribution, its derived
    :class:`ContributionState`, its verdict if it has one, and every
    judgment-attempt event on it.  Assembled by
    :meth:`RecordStore.get_record_entry`.

    Exists so "did the contribution I submitted get judged, and what did the
    scope-manager say?" costs one lookup instead of the whole record.
    ``judgment`` is ``None`` in the ``pending`` and ``judge_failed`` states —
    a verdict is the only thing that carries the judge's notes, and neither
    state has one.
    """

    contribution: Contribution
    state: ContributionState
    judgment: Judgment | None
    judgment_attempts: list[JudgmentAttempt]


@dataclass(frozen=True)
class RecordPage:
    """One page of a scope's record, newest first (issue #130).

    The record is append-only and only ever grows, so a whole-record read is
    unbounded by construction.  A page carries the same four parallel lists a
    whole-record read does — with ``judgments``, ``judgment_attempts``, and
    ``contribution_states`` restricted to the page's own contributions, so a
    page is internally complete and nothing on it refers to a row the caller
    cannot see.

    Paging is **cursor-based**, not offset-based, and that is load-bearing
    rather than stylistic.  Pages descend from the newest contribution, and
    the record grows at that end: under an offset, a contribution appended
    mid-walk shifts every later page down one and the page boundary silently
    repeats a row.  A cursor anchors on the last (oldest) row of the page just
    returned and asks for rows strictly older than it, so a concurrent append
    lands above the walk and cannot disturb it.  The anchor is the composite
    ``(created_at, rowid)`` of that row, addressed by its contribution id —
    ``rowid`` breaks same-second ties, which a bare timestamp cursor would
    straddle.

    ``next_before_id`` is the cursor for the following page: the id of this
    page's last contribution, or ``None`` once the record is exhausted.
    ``total`` counts the scope's whole record, not the page.

    ``contributions`` (and ``contribution_states``, which parallels it) are
    newest-first; ``judgments`` and ``judgment_attempts`` are supporting rows
    joined by contribution id and stay in their own chronological order, which
    is how a failure history reads.
    """

    contributions: list[Contribution]
    judgments: list[Judgment]
    judgment_attempts: list[JudgmentAttempt]
    contribution_states: list[ContributionState]
    limit: int
    total: int
    next_before_id: str | None


@dataclass(frozen=True)
class DeclinedEntry:
    """One declined contribution paired with the judgment that declined it.

    UI-only read (constraint G1): assembled by :meth:`RecordStore.page_declines`
    for the Console's "turned down" proof surface. ``judgment.decision`` is
    always ``"decline"``.
    """

    contribution: Contribution
    judgment: Judgment


@dataclass(frozen=True)
class DeclinePage:
    """One page of a scope's declined contributions, newest first (UI-only read).

    The declined-with-reasons counterpart to :class:`RecordPage`: instead of
    the whole record, only the contributions the scope-manager turned down,
    each carrying the judgment that declined it (and therefore its reason).
    Cursor semantics mirror :class:`RecordPage` exactly — see
    :meth:`RecordStore.page_declines`.

    No engine flow reads this: it exists solely so an operator can see what
    was refused and why.
    """

    declines: list[DeclinedEntry]
    limit: int
    total: int
    next_before_id: str | None


@dataclass(frozen=True)
class OperatorAct:
    """One act on the operator stratum itself (ADR 0008 D1).

    The operator's OWN record: publishing, superseding, or retiring a piece
    of operator memory attached above ``target_scope_id``. Not judged — the
    operator's stratum authority is not delegated, so there is no judgment
    row here, only the act. ``kind``/``content`` are ``None`` only for
    ``act == "retire"`` (retiring removes an item; no new memory enters).
    ``supersedes``/``retires`` reference a prior :class:`OperatorAct` id
    (``op_``-prefixed) — never a contribution id: operator-stratum acts
    never enter a scope's record (ADR 0008 D4).
    """

    id: str
    act: Literal["publish", "supersede", "retire"]
    target_scope_id: str
    kind: Literal["directive", "context"] | None
    content: str | None
    subject: str | None
    supersedes: str | None
    retires: str | None
    created_at: str


@dataclass(frozen=True)
class FleetChangeProposal:
    """One proposed fleet structure change, pending or already resolved.

    ``proposer_position`` is the bound scope id, or ``"operator"`` when the
    operator proposed it directly. ``owner_scope_id`` is the LCA that must
    approve, or ``None`` when only the operator may.
    """

    id: str
    change_type: str
    payload: dict
    proposer_position: str
    owner_scope_id: str | None
    widens_proposer_reach: bool
    changes_proposer_binding: bool
    status: Literal["pending", "applied", "rejected"]
    created_at: str
    resolved_at: str | None
    resolved_by: str | None


@dataclass(frozen=True)
class FleetStructureAct:
    """The operator-act record of one applied fleet structure change.

    Authority, not memory: this row is never judged and never composed into
    a perspective. ``approver_position`` is a bound scope id or
    ``"operator"``. ``owner_scope_id`` is the LCA, or ``None`` when the
    change has no common ancestor. Topology maps each touched scope id to
    ``{"parent": id | None, "references": [id, ...]}``, or to ``None`` when
    that scope is absent (not yet added, or already removed). A ``reparent``
    snapshot also records ``chain`` and ``descendants`` on the moved scope.
    """

    id: str
    proposal_id: str | None
    change_type: str
    proposer_position: str
    approver_position: str
    widens_proposer_reach: bool
    changes_proposer_binding: bool
    owner_scope_id: str | None
    before_topology: dict
    after_topology: dict
    created_at: str
    details: dict | None = None


@dataclass(frozen=True)
class OperatorEvidence:
    """The ENGINE's own raise of a `failed` outcome against an OPERATOR directive
    (ADR 0017 P5, v1.16) — never judged, never an agent act.

    A scope-issued directive's `failed` verdict is raised as an ordinary upward
    contribution (`raised_from`); an operator directive has no scope record to
    raise INTO, so this is the operator-stratum counterpart: shown with the
    directive it concerns in the Console operator view, until the operator
    explicitly marks it seen.
    """

    id: str
    operator_item_id: str
    """The operator directive (an ``operator_acts.id``) this evidence concerns."""
    raised_from: str
    """The outcome contribution (``contributions.id``) that caused the raise."""
    reporter_scope_id: str
    reporter_skill: str | None
    reporter_session_id: str
    reporter_ts: str
    """The reporting agent's own provenance, carried verbatim — never the
    operator's, since the operator did not report this."""
    content: str
    """Verbatim: "following <directive> went wrong" plus the report's own
    observation — never rewritten, never summarised."""
    created_at: str
    seen_at: str | None = None
    """Set ONLY by an explicit operator act (CLI/Console) — never by a read.
    ``None`` means the operator has not yet acknowledged this evidence."""


@dataclass(frozen=True)
class Retirement:
    """A retirement event in a *scope's own* record (ADR 0008 D4 / CONTEXT.md § Retirement).

    Recorded when the operator retires a native directive inside a scope's
    summary WITHOUT a replacement — no new memory enters, so no contribution
    row is fabricated. ``retired_by`` carries operator provenance
    (``"operator"``); the shape is reusable by a future scope-manager
    explicit-retire.
    """

    id: str
    scope_id: str
    directive_id: str
    retired_by: str
    reason: str | None
    created_at: str
    changed_circumstance: str | None = None
    """The changed circumstance the scope-manager stated for a judged retirement (#209),
    in the contribution's own words; ``None`` for an operator retirement or a row that
    predates the column."""
    kind: str | None = None
    """``"currency"`` (a release: right to follow, no longer binds) or ``"correction"`` (a
    retraction: should not have bound); ``None`` for a row written before migration 0026,
    which reads as the neutral label "retired"."""
    notice: str | None = None
    """The notice the retiring authority wrote, verbatim (migration 0026)."""
    actor_session_id: str | None = None
    """The session that made the act; ``"engine"`` for a date lapse."""
    cause: str | None = None
    """``"act"``, ``"date_lapse"`` or ``"condition_judged"`` (migration 0026)."""
    end_condition: str | None = None
    """The directive's end condition as JSON, when one caused this retirement."""
    evidence_contribution_id: str | None = None
    """The ``fulfils`` contribution a confirmed judged condition rests on."""

    @property
    def label(self) -> str:
        """The reader-facing label: "retracted" for a correction, else "retired"."""
        return "retracted" if self.kind == "correction" else "retired"


@dataclass(frozen=True)
class RetirementCandidate:
    """A prompt to ask whether a directive should be retired (migration 0026).

    Opened mechanically, with SQL only. It never retires anything: ``age`` and ``disuse``
    prompt the question and are labelled so in every surface."""

    id: str
    directive_id: str
    scope_id: str
    ground: str
    evidence_ids: str
    opened_at: str
    state: str
    dismissed_until: str | None
    note: str | None


@dataclass(frozen=True)
class CondensationDrop:
    """One accepted context contribution the engine mechanically found condensed
    away by a later amendment to the same scope (ADR 0017 P6 part 1, issue #202).

    Written at the #202 stamping site (:func:`strata.app._write_amendment`),
    alongside — not atomically with, see that function's own docstring — the
    summary write it accompanies. ``state_at_drop`` is derived from the record
    at that moment and never re-derived later, the same "true only when it was
    written" discipline P2's :func:`standing_evidence` uses for its own live
    reads: 'corroborated' (the item has at least one held outcome, any
    reporter), 'correcting' (the item IS the correcting content of a failed
    outcome), 'raised' (an accepted contribution with `raised_from` set — P5;
    the philosopher's ruling is that this is EXAMINED, the order follows the
    item's ground, not its location), or 'unexamined' (none of the above),
    priority in that order.
    """

    id: str
    scope_id: str
    summary_version: int
    contribution_id: str
    state_at_drop: Literal["corroborated", "correcting", "raised", "unexamined"]
    words_before: int
    words_after: int
    budget: int
    created_at: str


#: The ``directive_drops.path`` values (migration 0042, 1.25 B3): the act that removed a directive
#: from a summary, or ``unexplained`` when no act explains it.
DirectiveDropPath = Literal["retire", "supersede", "fulfils", "lapse", "operator", "unexplained"]


@dataclass(frozen=True)
class DirectiveDrop:
    """One directive that left a scope's summary (migration 0042, 1.25 B3, ADR 0021 D3).

    Written by the one summary write point (:meth:`strata.summary_store.SummaryStore.write`,
    through :meth:`RecordStore.directive_drop_sink`) for each directive id present before the write
    and absent after it. ``summary_version`` is the version where the directive is first absent;
    ``path`` and ``cause_id`` come from the act that removed it
    (:func:`strata.directive_drops.drop_path`). Append-only."""

    id: str
    scope_id: str
    directive_id: str
    summary_version: int
    path: DirectiveDropPath
    cause_id: str | None
    created_at: str


@dataclass(frozen=True)
class ClaimCarrierCheck:
    """One published item the owner-judge was asked to classify against a
    just-corrected claim (issue #219 C, ADR 0017 P4 follow-up).

    Written by :func:`strata.publication.check_claim_carriers`, at both
    correction sites (same-scope outcome report, and #221's centralised
    drain-scope sweep for a cross-scope notice) — never for a relay, which
    rides down with its origin face item's own `carries` cascade instead of
    getting its own row. See the migration's own docstring for what each
    `outcome` value means.
    """

    id: str
    change_id: str
    scope_id: str
    corrected_claim_id: str
    item_id: str
    outcome: Literal[
        "carries", "does_not_carry", "unresolved_overflow", "unresolved_unreadable", "kept_by_guard"
    ]
    created_at: str


@dataclass(frozen=True)
class ClaimCorrection:
    """The claim and correcting text of ONE correction wave (restore act design).

    Written once per correction — by :mod:`strata.app`, inside the same
    :func:`strata.locks.scope_lock` the sweep itself runs under, right where
    it already computes these two strings for
    :func:`~strata.publication.propagate_claim_correction` /
    :func:`~strata.publication.check_claim_carriers` — never once per
    withdrawn item: one correction has one claim and one correcting text,
    however many published items (and their relays) it withdraws under the
    same ``change_id``/``claim_id``.

    This is what a ``restore`` act's owner-path judge call is given
    alongside the item itself (contract line 1), and what the Console's
    "Correction withdrawals" view reads for its side-by-side row. Kept
    independent of :class:`ClaimCarrierCheck`, which only ever gets rows for
    #219 C's own judged classification — a verbatim-only correction has none.
    """

    id: str
    change_id: str
    claim_id: str
    scope_id: str
    corrected_claim_content: str
    correcting_content: str
    created_at: str


@dataclass(frozen=True)
class PublicationAct:
    """One act on a scope's publication — its curated outward face (ADR 0007 D1/D2).

    Mirrors :class:`Contribution` but acts on the OUTWARD face, never the
    internal summary. ``act == "publish"`` introduces a new published item
    (``kind``/``content``/``subject``/``anchors`` all populated, ``withdraws``
    ``None``); ``act == "withdraw"`` removes one (those four fields ``None``,
    ``withdraws`` naming the publish act's id being removed). ``anchors`` is
    the list of anchor strings (``directive:<id>`` or ``subject:<text>``,
    ADR 0007 D1) — ``None`` for withdraw. ``trigger`` is ``None`` for an
    agent-proposed or operator-in-person act; for a MECHANICALLY propagated
    withdrawal it carries the id of the event that caused it — for ADR 0007
    D3's directive-removal path, a contribution id or an operator retirement
    id; for ADR 0013 D4b's relay cascade, the ``pub_`` id of the item ONE
    hop upstream whose own withdrawal triggered this one (so a cascade many
    hops deep stays locally traceable from any single act).
    ``proposer`` mirrors :class:`ContributorRef` — this act's provenance.

    ``origin_scope_id`` / ``relay_scope_id`` / ``relay_item_id`` carry
    republication provenance (ADR 0013 D4, migration 0009): when this act
    relays content received in another scope's publication rather than
    originating here, ``origin_scope_id`` is the ULTIMATE origin scope
    (however many hops the content has travelled), and ``relay_scope_id`` /
    ``relay_item_id`` name the IMMEDIATE predecessor — the scope and item id
    this specific copy was republished from ("according to
    ``origin_scope_id``, via ``relay_scope_id``"). All three are ``None``
    together for an item that originated in this act's own ``scope_id``,
    including every act recorded before this migration (ADR 0013 D7 — no
    backfill; a pre-existing item reads as "not a relay", never invented
    history).

    ``act == "restore"`` (migration 0021, the restore act) brings a
    correction-withdrawn item back under its ORIGINAL id and bytes:
    ``restores`` names the item id being restored (the withdraw act's own
    ``withdraws`` target); ``trigger`` is that withdraw act's own id (the
    reversed act, not an upstream item). ``restored_by``/``acknowledged``
    live on the WITHDRAW act instead: ``restored_by`` is the id of the
    ``restore`` act that reversed it, once one has (``None`` until then);
    ``acknowledged`` is set when an operator reviews the withdrawal and
    chooses to keep it (the Console's "keep withdrawn" action) without
    restoring it. Both are on the withdraw act, not :class:`ClaimCarrierCheck`,
    because a verbatim-sweep withdrawal never gets a row there at all — every
    restorable withdrawal IS a withdraw act, so this is the one place both
    methods (verbatim P4, #219 C ``carries``) can record it uniformly.
    """

    id: str
    scope_id: str
    act: Literal["publish", "withdraw", "restore"]
    kind: Literal["directive", "context"] | None
    content: str | None
    subject: str | None
    anchors: list[str] | None
    withdraws: str | None
    trigger: str | None
    proposer: ContributorRef
    created_at: str
    origin_scope_id: str | None = None
    relay_scope_id: str | None = None
    relay_item_id: str | None = None
    restores: str | None = None
    restored_by: str | None = None
    acknowledged: bool = False


@dataclass(frozen=True)
class PublicationJudgment:
    """The scope-manager's verdict on a publish/withdraw act (ADR 0007 D2).

    Exactly one judgment per JUDGED act; a second attempt raises an
    ``IntegrityError`` (UNIQUE constraint on ``act_id``). Mechanical
    propagation withdrawals (:func:`~strata.publication.propagate_directive_removals`)
    get no row here — see the migration's header comment.
    """

    id: str
    act_id: str
    decision: Literal["accept", "decline"]
    judged_by: str
    reasoning: str | None
    created_at: str


@dataclass(frozen=True)
class PublicationJudgmentAttempt:
    """A record of the scope-manager's ``judge_publication()`` *failing* on a publish/withdraw act.

    The publication-side mirror of :class:`JudgmentAttempt` (fix: publication
    judging gets the same reliability treatment contribution judging already
    had). An event, never a verdict — this table has no decision column and
    cannot enter ``publication_judgments``, so a failure can never masquerade
    as an ``accept``/``decline``. Append-only: an act may accumulate several
    attempts.

    ``outcome`` is :data:`JUDGE_FAILED` when this attempt ended the judge run
    (mechanical — no judge or LLM decides this), and ``None`` when nothing
    asserts that it did.
    """

    id: str
    act_id: str
    error_class: str
    message: str | None
    attempted_at: str
    outcome: Literal["judge_failed"] | None = None


@dataclass(frozen=True)
class PublicationActState:
    """One publish/withdraw act's judgment state, derived for read surfaces.

    The publication-side mirror of :class:`ContributionState`, with one
    addition mechanical propagation forces: a MECHANICALLY propagated
    withdrawal (``publication_acts."trigger"`` is not ``None`` — ADR 0007 D3)
    gets no judgment row and is never attempted BY DESIGN, so a bare mirror
    of the contribution derivation would render it ``pending`` forever —
    recreating the exact ambiguity ("awaiting judgment" vs. "will never be
    judged") this fix exists to kill. Such an act reads as ``mechanical``
    instead, checked before anything else.

    - ``judged`` — a verdict exists; ``decision`` carries it.
    - ``mechanical`` — a trigger-carrying act with no verdict: it was never
      going to be judged, so it is not "pending" one.
    - ``judge_failed`` — no verdict, no trigger, and an attempt carries the
      mechanical :data:`JUDGE_FAILED` marker.
    - ``pending`` — no verdict, no trigger, no marker: judgment is in flight,
      has never been attempted, or the act predates this fix and its
      attempts (if any) predate the marker.
    """

    act_id: str
    state: Literal["judged", "mechanical", "judge_failed", "pending"]
    decision: Literal["accept", "decline"] | None
    failed_attempts: int
    error_class: str | None
    error_message: str | None
    failed_at: str | None


@dataclass(frozen=True)
class ChangeEvent:
    """One scope's notice that a composed input of its memory changed (ADR 0014 D5).

    The structured half of the ``subject="manager-refresh"`` contribution the
    engine appends to the affected scope's record: same event, machine-
    readable, so the drain and the perspective's ``input_changes`` section can
    find what is still unprocessed without parsing the notice's prose.

    A pending event is NOT a judge outage (implementation pin 4) — a
    :class:`JudgmentAttempt` records a judge that ran and failed, this records
    an input that changed and a refresh that has not run yet. Every surface
    that counts one reports the two separately.

    ``change_id`` is the wave this event belongs to, not this event's own id:
    every change derived from processing it inherits the same id, which is
    what bounds a wave to one refresh per scope per change (ADR 0014 D4).
    ``processed_at`` is ``None`` until a refresh has processed the event,
    whatever its verdict; the row itself is never deleted.

    ``self_notice`` says what the row IS — a scope's notice of its own
    retraction — and is settled at birth rather than inferred, because an
    operator correction to a scope carries the same ``scope_id ==
    source_scope_id`` and becomes processed the moment its refresh drains.

    ``shown_at`` is the other lifecycle, and only a SELF-notice has one (ADR
    0014 D1 as amended, issue #197): a scope's own retraction owes its own
    readers notice but owes its judge no refresh, so the row is born processed
    and stays composed into ``input_changes`` until a read delivers it. For
    every other event delivery and processing are the same moment, so the
    column is stamped at birth and decides nothing.

    ``claim_id`` (migration 0021): the corrected claim's own id, for
    ``kind in ("claim_corrected", "claim_restored")`` only — ``None`` for
    every other kind, and for any row written before this migration (no
    backfill). The join key a restore act uses to find the claim's own text
    in :class:`ClaimCorrection`, and to identify a withdrawal as restorable
    at all (see :func:`strata.publication.restorable_withdrawal`).
    """

    id: str
    change_id: str
    contribution_id: str
    scope_id: str
    source_scope_id: str | None
    item_id: str
    kind: str
    before: str | None
    after: str | None
    hop: int
    processed_at: str | None
    created_at: str
    self_notice: int = 0
    shown_at: str | None = None
    claim_id: str | None = None
    retirement: Retirement | None = None
    """The retirement this event reports, found through the event itself (its directive id and
    source scope) and attached by :meth:`RecordStore.list_change_events` so a reader's notice
    carries the label and the authority's notice. Not a column. ``None`` for every other event
    and for a retirement written without a kind (an operator correction or a plain judged
    retire), whose notice shape is unchanged."""


@dataclass(frozen=True)
class DirectiveProposalInput:
    """What :meth:`RecordStore.record_judgment` needs to file a directive proposal, atomically
    with its judgment (migration 0032, ADR 0020 D10/D13).

    ``kind`` is ``'wording'`` (the judge's suggested wording for a directive contribution) or
    ``'ratification'`` (the wording the judge would have published for a context contribution).
    The scope is read from the contribution, never given."""

    kind: str
    wording: str
    note: str | None = None


@dataclass(frozen=True)
class DirectiveProposal:
    """A filed wording suggestion or ratification (migration 0032). Applies nothing."""

    id: str
    scope_id: str
    contribution_id: str
    kind: str
    wording: str
    note: str | None
    state: str
    created_at: str
    resolved_at: str | None


@dataclass(frozen=True)
class PendingNoticeInput:
    """A pending notice a judgment produced (migration 0034): the contribution was declined, or an
    admit stored nothing. The row's scope is the CONTRIBUTING scope; it is written in the same
    transaction as the judgment row it describes."""

    kind: Literal["declined", "not_stored"]
    reason: str


@dataclass(frozen=True)
class PendingNotice:
    """A stored pending notice (migration 0034)."""

    id: str
    scope_id: str
    kind: str
    contribution_id: str
    judgment_id: str
    reason: str
    created_at: str
    state: str
    resolved_at: str | None
    resolved_note: str | None


@dataclass(frozen=True)
class ClaimEventInput:
    """What :meth:`RecordStore.record_judgment` needs to write a failed outcome's
    linking event, atomically with its judgment (ADR 0017 P3).

    ``kind`` is ``'claim_corrected'`` or ``'claim_superseded'`` (migration 0017).
    ``contribution_id`` is the OUTCOME (the source); ``item_id`` is ``acted_on`` (the
    target); ``scope_id`` is the outcome's own scope; ``source_scope_id`` is the
    target's scope (a different fact — an item id does not name its holder, exactly as
    :meth:`RecordStore.append_change_event`'s own docstring says). ``before`` is the
    target's content as it stood; ``after`` is the outcome's own content — the report's
    observation that replaces it (ruling line (d): the correcting content is the
    report's own observation, never anything invented).
    """

    change_id: str
    contribution_id: str
    scope_id: str
    source_scope_id: str
    item_id: str
    kind: Literal["claim_corrected", "claim_superseded"]
    before: str | None
    after: str | None


@dataclass(frozen=True)
class RaisedContributionInput:
    """What :meth:`RecordStore.record_judgment_and_raise` needs to raise a `failed`
    directive outcome to its issuing SCOPE, atomically with the outcome's own
    judgment (ADR 0017 P5).

    ``scope_id`` is the ISSUER (never the reporter) — the scope whose own
    contribution the directive was published from. ``contributor`` carries the
    REPORTER's own provenance verbatim (a CEO ruling: this is not a second act by
    the reporter for write-back/session-stats purposes, since ``raised_from`` is
    set — see :func:`strata.app.exclude_raised` and its callers). ``acted_on``
    names the directive itself; ``raised_from`` names the outcome contribution
    that caused this raise.
    """

    scope_id: str
    content: str
    subject: str | None
    contributor: ContributorRef
    acted_on: str
    raised_from: str


@dataclass(frozen=True)
class OperatorEvidenceInput:
    """What :meth:`RecordStore.record_judgment_and_raise` needs to raise a `failed`
    outcome against an OPERATOR directive, atomically with the outcome's own
    judgment (ADR 0017 P5)."""

    operator_item_id: str
    raised_from: str
    reporter: ContributorRef
    content: str


# ---------------------------------------------------------------------------
# RecordStore
# ---------------------------------------------------------------------------


class RecordStore:
    """Thin context-manager wrapper around a SQLite connection for the record store.

    Opens the connection on construction; the caller is responsible for calling
    ``.close()`` (or using the ``with`` statement).

    All writes enforce referential integrity via ``PRAGMA foreign_keys = ON``.

    Example::

        with RecordStore("./strata.db") as rs:
            c = rs.append_contribution(scope_id="g_arch", ...)
    """

    @property
    def db_path(self) -> str:
        """The database file this store was opened on (read-only)."""
        return self._db_path

    def __init__(self, db_path: str) -> None:
        self._db_path = str(Path(db_path).expanduser())
        # check_same_thread=False: FastAPI runs a sync generator dependency
        # and the endpoint body in separate threadpool threads, so the
        # connection created in get_record_store may legally be used from a
        # different thread within the same request. Each RecordStore is
        # request-scoped and never used from two threads at once, which is
        # the condition that makes this safe (SQLite serialized mode).
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        # journal_mode=WAL is NOT set here: it is persistent in the database
        # file and is applied once by run_migrations (issue #39 — re-issuing
        # it per connection needs exclusive access and raised "database is
        # locked" under concurrent requests). busy_timeout makes residual
        # write contention wait instead of failing immediately.
        self._conn.execute("PRAGMA busy_timeout = 5000")
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.commit()

    # ------------------------------------------------------------------
    # Context-manager protocol
    # ------------------------------------------------------------------

    def __enter__(self) -> RecordStore:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._conn.close()

    # ------------------------------------------------------------------
    # Contributions (the record)
    # ------------------------------------------------------------------

    def append_contribution(
        self,
        *,
        scope_id: str,
        content: str,
        proposed_classification: Literal["directive", "context"],
        subject: str | None,
        supersedes: str | None,
        contributor: ContributorRef,
        acted_on: str | None = None,
        acted_on_operator_item: str | None = None,
        raised_from: str | None = None,
        adopted_from: str | None = None,
        ends: str | None = None,
        fulfils: str | None = None,
        received_via: str | None = None,
    ) -> Contribution:
        """Append a contribution to the scope's immutable record and return it.

        This is the raw record append — classification stored here is the
        *proposed* one; the scope-manager's final verdict is recorded
        separately via :meth:`record_judgment`.

        The caller is responsible for validating that *scope_id* exists and
        is active (via the in-memory :class:`~strata.fleet_config.FleetConfig`)
        before calling this method.

        Args:
            scope_id:                The target scope (unvalidated string; no FK).
            content:                 The full text of the contribution.
            proposed_classification: Contributor's hint: ``'directive'`` or
                                     ``'context'``.
            subject:                 Optional short subject line.
            supersedes:              Optional ID of a prior contribution this
                                     one supersedes.
            contributor:             Provenance — the contributing agent's
                                     ``(scope, skill, session, timestamp)``.
            acted_on:                Optional ID of a prior contribution this one
                                     reports acting on (ADR 0017 P1). Callers
                                     validate mutual exclusivity with *supersedes*
                                     and every other `acted_on` rule before calling
                                     this (:func:`validate_acted_on`) — this layer
                                     only persists what it is given.
            acted_on_operator_item:  Optional id of an operator directive this one
                                     reports acting on (ADR 0017 P5) — mutually
                                     exclusive with *acted_on*, enforced by the
                                     schema's own CHECK (migration 0018) as well as
                                     the app boundary.
            raised_from:             ADR 0017 P5 — set only by the ENGINE, never an
                                     agent, when this contribution is itself the
                                     upward raise of a `failed` directive outcome.
            adopted_from:            Optional id of the held proposal this one
                                     adopts (migration 0022). Callers validate it
                                     first (:func:`validate_adopted_from`) — this
                                     layer only persists what it is given.
            ends, fulfils:           Optional end condition (JSON) for the directive
                                     this contribution creates, and the id of a
                                     judged-condition directive it is evidence for
                                     (migration 0026); validated by the caller.

        Returns:
            The newly appended :class:`Contribution`.

        Raises:
            sqlite3.IntegrityError: If *supersedes* or *acted_on* references a
                non-existent contribution, or both *acted_on* and
                *acted_on_operator_item* are set.
        """
        contribution_id = self._insert_contribution(
            scope_id=scope_id,
            content=content,
            proposed_classification=proposed_classification,
            subject=subject,
            supersedes=supersedes,
            contributor=contributor,
            acted_on=acted_on,
            acted_on_operator_item=acted_on_operator_item,
            raised_from=raised_from,
            adopted_from=adopted_from,
            ends=ends,
            fulfils=fulfils,
            received_via=received_via,
        )
        self._conn.commit()
        return self._fetch_contribution(contribution_id)

    def _with_ids(self, contribution: Contribution) -> Contribution:
        """*contribution* with ``supersedes`` as ``"a,b"`` when it names several (1.25 B4)."""
        if contribution.supersedes is None:
            return contribution
        rows = self._conn.execute(
            "SELECT superseded_id FROM contribution_supersedes WHERE contribution_id = ? "
            "ORDER BY position",
            (contribution.id,),
        ).fetchall()
        if not rows:
            return contribution
        return replace(contribution, supersedes=",".join(r[0] for r in rows))

    def _insert_contribution(
        self,
        *,
        scope_id: str,
        content: str,
        proposed_classification: Literal["directive", "context"],
        subject: str | None,
        supersedes: str | None,
        contributor: ContributorRef,
        acted_on: str | None = None,
        acted_on_operator_item: str | None = None,
        raised_from: str | None = None,
        adopted_from: str | None = None,
        ends: str | None = None,
        fulfils: str | None = None,
        received_via: str | None = None,
    ) -> str:
        """INSERT one contribution row and return its id. Does NOT commit.

        Split out of :meth:`append_contribution` so a caller that must write
        this row together with another one — :meth:`append_change_notice`,
        where the notice and its event row are two halves of one event (ADR
        0014 D5) — can put both inside a single transaction.
        """
        several = supersedes_ids(supersedes)
        if len(several) > 1:
            missing = [
                one
                for one in several
                if self._conn.execute("SELECT 1 FROM contributions WHERE id = ?", (one,)).fetchone()
                is None
            ]
            if missing:
                raise sqlite3.IntegrityError(f"supersedes not found: {', '.join(missing)}")
            supersedes = several[0]
        else:
            several = []
        contribution_id = _new_contribution_id()
        # Labels sit on one line (spec 03a): every writer of a contribution goes through here.
        subject = collapse(subject)
        skill = collapse(contributor.skill)
        session_id = collapse(contributor.session_id) or ""
        self._conn.execute(
            """
            INSERT INTO contributions (
                id, scope_id, content, proposed_classification,
                subject, supersedes,
                contributor_scope_id, contributor_skill,
                contributor_session_id, contributor_ts,
                acted_on, acted_on_operator_item, raised_from, adopted_from, ends, fulfils,
                received_via
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                contribution_id,
                scope_id,
                content,
                proposed_classification,
                subject,
                supersedes,
                contributor.scope_id,
                skill,
                session_id,
                contributor.ts,
                acted_on,
                acted_on_operator_item,
                raised_from,
                adopted_from,
                ends,
                fulfils,
                received_via,
            ),
        )
        self._conn.executemany(
            "INSERT INTO contribution_supersedes (contribution_id, superseded_id, position) "
            "VALUES (?, ?, ?)",
            [(contribution_id, one, n) for n, one in enumerate(several)],
        )
        return contribution_id

    def list_contributions(
        self,
        *,
        scope_id: str,
        limit: int | None = None,
    ) -> list[Contribution]:
        """Return contributions for *scope_id* ordered by ``created_at`` ascending.

        Args:
            scope_id: Filter to this scope's record.
            limit:    Maximum number of rows to return (``None`` = all).
                      When set, the *newest* ``limit`` rows are returned —
                      a recency window — still ordered oldest-first.

        Returns:
            Ordered (oldest-first) list of :class:`Contribution` objects.
        """
        base = """
            SELECT id, scope_id, content, proposed_classification,
                   subject, supersedes, acted_on, acted_on_operator_item, raised_from,
                   adopted_from,
                   ends, fulfils, received_via,
                   contributor_scope_id, contributor_skill,
                   contributor_session_id, contributor_ts,
                   created_at
            FROM contributions
            WHERE scope_id = ?
        """
        params: list[object] = [scope_id]
        if limit is not None:
            # The *newest* N rows (a "recent contributions" window for the
            # scope-manager), still presented oldest-first. ORDER ASC + LIMIT
            # would return the oldest N — the manager would judge against a
            # permanently stale window. rowid breaks same-second ties.
            sql = base + " ORDER BY created_at DESC, rowid DESC LIMIT ?"
            params.append(limit)
            rows = self._conn.execute(sql, params).fetchall()
            rows = list(reversed(rows))
        else:
            sql = base + " ORDER BY created_at ASC, rowid ASC"
            rows = self._conn.execute(sql, params).fetchall()
        return [self._with_ids(_contribution_from_row(row)) for row in rows]

    def first_contribution_at(self, scope_id: str) -> str | None:
        """When *scope_id* was sent its oldest contribution, or ``None`` when it has none."""
        row = self._conn.execute(
            "SELECT created_at FROM contributions WHERE scope_id = ? "
            "ORDER BY created_at, rowid LIMIT 1",
            (scope_id,),
        ).fetchone()
        return None if row is None else str(row[0])

    def list_accepted_context_contributions(self, *, scope_id: str) -> list[Contribution]:
        """Return *scope_id*'s contributions judged ``accept_as_context``, oldest first.

        The record half of the condensation signal (issue #202): these are
        exactly the contributions the scope-manager admitted INTO the context,
        so any one of them whose text no longer appears there was condensed
        away rather than never accepted. Composition does that comparison —
        this read only says which contributions to compare (see
        :func:`strata.perspective.compose_perspective`).

        ``accept_as_directive`` rows are excluded: a directive keeps its own
        identity in the summary and is never digested into the context prose,
        so its absence would mean retirement, not condensation. Declines are
        excluded because nothing was ever admitted.

        Reads only; the record is untouched.
        """
        rows = self._conn.execute(
            """
            SELECT c.id, c.scope_id, c.content, c.proposed_classification,
                   c.subject, c.supersedes, c.acted_on, c.acted_on_operator_item, c.raised_from,
                   c.adopted_from,
                   c.ends, c.fulfils, c.received_via,
                   c.contributor_scope_id, c.contributor_skill,
                   c.contributor_session_id, c.contributor_ts,
                   c.created_at
            FROM contributions c
            JOIN judgments j ON j.contribution_id = c.id
            WHERE c.scope_id = ? AND (
              (j.decision = 'accept_as_context'
               AND (j.disposition IS NULL OR j.disposition = 'approved'))
              OR (j.disposition = 'rejected' AND j.weaker_than IS NOT NULL))
            ORDER BY c.created_at ASC, c.rowid ASC
            """,
            (scope_id,),
        ).fetchall()
        return [self._with_ids(_contribution_from_row(row)) for row in rows]

    def list_acting_on(self, contribution_id: str) -> list[Contribution]:
        """The contributions that report acting on *contribution_id*, oldest first."""
        rows = self._conn.execute(
            "SELECT id FROM contributions WHERE acted_on = ? ORDER BY created_at, rowid",
            (contribution_id,),
        ).fetchall()
        return [self._fetch_contribution(row["id"]) for row in rows]

    def get_contribution(self, contribution_id: str) -> Contribution | None:
        """Return the contribution with *contribution_id*, or ``None`` if absent.

        Unlike :meth:`_fetch_contribution` (which raises on a missing id
        because it only ever looks up an id it just inserted), this is the
        public lookup used by re-judge (issue #57), where a client-supplied id
        may legitimately not exist and a clean ``None`` beats a ``KeyError``.
        """
        try:
            return self._fetch_contribution(contribution_id)
        except KeyError:
            return None

    def _fetch_contribution(self, contribution_id: str) -> Contribution:
        row = self._conn.execute(
            """
            SELECT id, scope_id, content, proposed_classification,
                   subject, supersedes, acted_on, acted_on_operator_item, raised_from,
                   adopted_from,
                   ends, fulfils, received_via,
                   contributor_scope_id, contributor_skill,
                   contributor_session_id, contributor_ts,
                   created_at
            FROM contributions WHERE id = ?
            """,
            (contribution_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Contribution not found: {contribution_id!r}")
        return self._with_ids(_contribution_from_row(row))

    def get_raised_contribution(self, outcome_contribution_id: str) -> Contribution | None:
        """Return the contribution (at the issuing scope) raised FROM
        *outcome_contribution_id*, or ``None`` if it raised nothing (ADR 0017 P5).

        The reverse of ``raised_from``: the outcome contribution itself carries no
        forward pointer, so a reader deriving "raised to <issuer> as <id>" (the
        plan's own words) needs this lookup rather than a stored field — no new
        column, exactly as approved. At most one contribution is ever raised from
        a given outcome (the engine mints it once, atomically, in
        :meth:`record_judgment_and_raise`); ``None`` also covers an OPERATOR raise,
        which writes an :class:`OperatorEvidence` row instead of a contribution —
        see :meth:`get_raised_operator_evidence`.
        """
        row = self._conn.execute(
            """
            SELECT id, scope_id, content, proposed_classification,
                   subject, supersedes, acted_on, acted_on_operator_item, raised_from,
                   adopted_from,
                   ends, fulfils, received_via,
                   contributor_scope_id, contributor_skill,
                   contributor_session_id, contributor_ts,
                   created_at
            FROM contributions WHERE raised_from = ?
            """,
            (outcome_contribution_id,),
        ).fetchone()
        return self._with_ids(_contribution_from_row(row)) if row is not None else None

    def get_raised_operator_evidence(self, outcome_contribution_id: str) -> OperatorEvidence | None:
        """Return the :class:`OperatorEvidence` row raised FROM
        *outcome_contribution_id*, or ``None`` (ADR 0017 P5). The operator-issuer
        counterpart to :meth:`get_raised_contribution` — an operator raise writes
        no contribution, so the reporter-side "raised to <issuer> as <id>"
        derivation must check both.
        """
        rows = self.list_operator_evidence()
        return next((e for e in rows if e.raised_from == outcome_contribution_id), None)

    def count_raised_by_issuer(self) -> dict[str, int]:
        """Count of engine-raised contributions per ISSUING scope (ADR 0017 P5,
        the CEO stats add): "reported separately as system-raised", never
        counted alongside a session's own write-back — see
        :func:`strata.__main__.cmd_stats_writeback`'s own callers. Excludes
        operator raises (:meth:`count_raised_operator_evidence`), which have no
        scope to group by.
        """
        rows = self._conn.execute(
            "SELECT scope_id, COUNT(*) AS n FROM contributions "
            "WHERE raised_from IS NOT NULL GROUP BY scope_id"
        ).fetchall()
        return {row["scope_id"]: row["n"] for row in rows}

    def count_raised_operator_evidence(self) -> int:
        """Total operator_evidence rows (ADR 0017 P5) — the operator-issuer
        counterpart to :meth:`count_raised_by_issuer`, which counts only
        scope-issuer raises."""
        row = self._conn.execute("SELECT COUNT(*) AS n FROM operator_evidence").fetchone()
        return row["n"]

    # ------------------------------------------------------------------
    # Judgments
    # ------------------------------------------------------------------

    def record_judgment(
        self,
        *,
        contribution_id: str,
        decision: Literal["accept_as_directive", "accept_as_context", "decline"],
        judged_by: str,
        notes: str | None = None,
        claim_event: ClaimEventInput | None = None,
        relations: Sequence[Mapping[str, Any]] = (),
        held_payload: str | None = None,
        directive_proposals: Sequence[DirectiveProposalInput] = (),
        metric_events: Sequence[MetricEvent] = (),
        metrics_retention_days: int = 90,
        pending_notices: Sequence[PendingNoticeInput] = (),
        lapsed: bool = False,
        weaker_than: str | None = None,
    ) -> Judgment:
        """Record the scope-manager's verdict on a contribution.

        *lapsed* records a verdict that nothing is applied from: its note was dismissed while it
        was being judged (#280).

        Only one judgment is allowed per contribution; a second call raises an
        ``IntegrityError`` (UNIQUE constraint on ``contribution_id``).

        Args:
            contribution_id: The contribution being judged.
            decision:        One of ``'accept_as_directive'``,
                             ``'accept_as_context'``, or ``'decline'``.
            judged_by:       Identifier of the scope-manager (agent session or
                             system component) issuing the judgment.
            notes:           Optional free-text rationale.
            claim_event:     ADR 0017 P3. When given, a ``claim_corrected`` or
                             ``claim_superseded`` change-event row is written in
                             the SAME transaction as the judgment — a failed
                             outcome's disposition and its record fact are one
                             atomic write, never a judgment with no event or an
                             event with no judgment. Stamped ``processed_at`` at
                             birth (:meth:`append_change_event`'s ``processed``
                             flag): P3 has nothing left to drain it for — P4
                             defines the correction notice.

        Returns:
            The newly recorded :class:`Judgment`.

        Raises:
            sqlite3.IntegrityError: If *contribution_id* does not exist (FK)
                or already has a judgment (UNIQUE); or, with *claim_event*, if
                its own referenced contribution/item does not exist. Nothing
                is written — the transaction rolls back, so a judgment never
                survives without its event, or the reverse.

        *relations* are the relation re-ask outcomes that fed this verdict (see
        :meth:`record_relation_calls`); they are written in the same transaction.

        *weaker_than* is the inherited rule a note was found weaker than, when it is stored as
        context for that reason (#321).

        *held_payload* (ADR 0018) is the judge's whole answer as JSON, given only when the
        review level HOLDS this judgment: the verdict is stored verbatim with disposition
        ``held`` and the payload beside it, in the same transaction.

        *directive_proposals* (migration 0032) are the wording suggestions or ratifications this
        verdict produced; they are written in the same transaction, so a judgment never survives
        without its proposal or the reverse.

        *metric_events* (migration 0033) are the metrics rows the judgment produced; they ride in
        the same transaction but a failing metrics write is rolled back on its own savepoint and
        logged once: it never fails the judgment.

        *pending_notices* (migration 0034) are the declined / not-stored notices this verdict
        produced for the CONTRIBUTING scope's pending list; they are written in the same
        transaction, so a judgment never survives without its notice or the reverse.
        """
        judgment_id = _new_judgment_id()
        with self._conn:  # one transaction: the judgment, and the event if given
            self._conn.execute(
                """
                INSERT INTO judgments (id, contribution_id, decision, judged_by, notes,
                                       disposition, weaker_than)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    judgment_id,
                    contribution_id,
                    decision,
                    judged_by,
                    notes,
                    "lapsed" if lapsed else "held" if held_payload is not None else None,
                    weaker_than,
                ),
            )
            if held_payload is not None:
                self._conn.execute(
                    "INSERT INTO held_judgments (contribution_id, payload_json) VALUES (?, ?)",
                    (contribution_id, held_payload),
                )
            self._insert_relation_calls(relations, contribution_id=contribution_id)
            self._insert_directive_proposals(directive_proposals, contribution_id=contribution_id)
            self._insert_pending_notices(
                pending_notices, contribution_id=contribution_id, judgment_id=judgment_id
            )
            if claim_event is not None:
                self._insert_change_event(
                    change_id=claim_event.change_id,
                    contribution_id=claim_event.contribution_id,
                    scope_id=claim_event.scope_id,
                    source_scope_id=claim_event.source_scope_id,
                    item_id=claim_event.item_id,
                    kind=claim_event.kind,
                    before=claim_event.before,
                    after=claim_event.after,
                    hop=0,
                    processed=True,
                )
            if metric_events:
                self._insert_metric_events(metric_events, retention_days=metrics_retention_days)
        return self._fetch_judgment(judgment_id)

    # ------------------------------------------------------------------
    # Metrics (migration 0033, ADR 0020 D15/D16) and the own-directive size alerts (D4)
    # ------------------------------------------------------------------

    def _insert_metric_events(self, events: Sequence[MetricEvent], *, retention_days: int) -> None:
        """Insert *events* and, at most hourly, purge old rows, inside the caller's transaction.
        Best-effort: any failure is rolled back to its own savepoint and logged once."""
        try:
            self._conn.execute("SAVEPOINT metrics_write")
            try:
                self._conn.executemany(
                    "INSERT INTO metrics_events (kind, scope_id, session_id, value, detail) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [(e.kind, e.scope_id, e.session_id, e.value, e.detail_json()) for e in events],
                )
                self._purge_metrics(retention_days)
                self._conn.execute("RELEASE metrics_write")
            except Exception:
                self._conn.execute("ROLLBACK TO metrics_write")
                self._conn.execute("RELEASE metrics_write")
                raise
        except Exception as exc:  # noqa: BLE001 — metrics never fail the work they ride on
            log_failure_once("a metrics write", exc)

    def _purge_metrics(self, retention_days: int) -> None:
        """Delete rows older than *retention_days* (0 keeps everything), at most once an hour."""
        if retention_days <= 0:
            return
        recent = self._conn.execute(
            "SELECT 1 FROM metrics_purge_state "
            "WHERE id = 1 AND last_purge_at > datetime('now', '-1 hour')"
        ).fetchone()
        if recent is not None:
            return
        self._conn.execute(
            "DELETE FROM metrics_events WHERE at < datetime('now', ?)",
            (f"-{int(retention_days)} days",),
        )
        self._conn.execute(
            "INSERT INTO metrics_purge_state (id, last_purge_at) VALUES (1, datetime('now')) "
            "ON CONFLICT(id) DO UPDATE SET last_purge_at = excluded.last_purge_at"
        )

    def record_metric_events(
        self,
        events: Sequence[MetricEvent],
        *,
        retention_days: int = 90,
        busy_timeout_ms: int | None = None,
    ) -> bool:
        """Write *events* in a transaction of their own, best-effort. Returns whether they were
        written. Never raises: a locked or missing metrics table is logged once and the caller
        carries on. *busy_timeout_ms* shortens the wait for a lock (a read must never be slowed)."""
        if not events:
            return True
        try:
            if busy_timeout_ms is not None:
                self._conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
            try:
                with self._conn:
                    self._conn.executemany(
                        "INSERT INTO metrics_events (kind, scope_id, session_id, value, detail) "
                        "VALUES (?, ?, ?, ?, ?)",
                        [
                            (e.kind, e.scope_id, e.session_id, e.value, e.detail_json())
                            for e in events
                        ],
                    )
                    self._purge_metrics(retention_days)
                return True
            finally:
                if busy_timeout_ms is not None:
                    self._conn.execute("PRAGMA busy_timeout = 5000")
        except Exception as exc:  # noqa: BLE001
            log_failure_once("a metrics write", exc)
            return False

    def list_metric_totals(
        self, *, since_days: int | None = None, scope_id: str | None = None
    ) -> list[tuple[str, int, float]]:
        """``(kind, rows, summed value)`` per kind, over the last *since_days* (all if None)."""
        where, params = [], []
        if since_days is not None:
            where.append("at >= datetime('now', ?)")
            params.append(f"-{int(since_days)} days")
        if scope_id is not None:
            where.append("scope_id = ?")
            params.append(scope_id)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        rows = self._conn.execute(
            f"SELECT kind, COUNT(*), COALESCE(SUM(value), 0) FROM metrics_events {clause} "
            f"GROUP BY kind ORDER BY kind",
            params,
        ).fetchall()
        return [(r[0], r[1], r[2]) for r in rows]

    def list_metric_events(
        self,
        *,
        kind: str | None = None,
        kinds: Sequence[str] | None = None,
        scope_id: str | None = None,
        descending: bool = False,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """The raw rows, oldest first unless *descending* (tests, the 2b derivations and
        `strata stats memory --json`). *kind* / *kinds* / *scope_id* filter; *limit* caps."""
        where, params = [], []
        if kind is not None:
            where.append("kind = ?")
            params.append(kind)
        if kinds:
            where.append(f"kind IN ({', '.join('?' for _ in kinds)})")
            params.extend(kinds)
        if scope_id is not None:
            where.append("scope_id = ?")
            params.append(scope_id)
        clause = f"WHERE {' AND '.join(where)} " if where else ""
        tail = f"ORDER BY id {'DESC' if descending else 'ASC'}"
        if limit is not None:
            tail += f" LIMIT {int(limit)}"
        rows = self._conn.execute(
            "SELECT id, kind, scope_id, session_id, value, detail, at FROM metrics_events "
            + clause
            + tail,
            params,
        ).fetchall()
        return [
            {**dict(r), "detail": json.loads(r["detail"]) if r["detail"] else None} for r in rows
        ]

    def note_directive_size(
        self,
        scope_id: str,
        *,
        words: int,
        oldest_ids: Sequence[str],
        warn: int,
        alert: int,
    ) -> list[str]:
        """Record the scope's own-directive size and write ONE event per UPWARD crossing of a
        level (kind ``directive_size_warn`` / ``directive_size_alert``); going back below resets
        silently. Returns the kinds written. Best-effort and never raises. *oldest_ids* are the
        ids listed in an alert (the caller picks how many)."""
        written: list[str] = []
        try:
            # The state is read under the write lock: two processes that both read it first would
            # each record the same crossing (#283).
            with self._own_or_nested_transaction():
                for level, limit, kind in (
                    ("warn", warn, "directive_size_warn"),
                    ("alert", alert, "directive_size_alert"),
                ):
                    above = words > limit
                    row = self._conn.execute(
                        "SELECT above FROM directive_size_state WHERE scope_id = ? AND level = ?",
                        (scope_id, level),
                    ).fetchone()
                    was = bool(row[0]) if row is not None else False
                    if above == was and row is not None:
                        continue
                    self._conn.execute(
                        "INSERT INTO directive_size_state (scope_id, level, above) "
                        "VALUES (?, ?, ?) ON CONFLICT(scope_id, level) DO UPDATE SET "
                        "above = excluded.above, changed_at = datetime('now')",
                        (scope_id, level, int(above)),
                    )
                    if above and not was:
                        detail = {"words": words, level: limit}
                        if level == "alert":
                            detail["oldest"] = list(oldest_ids)
                        self._conn.execute(
                            "INSERT INTO metrics_events (kind, scope_id, value, detail) "
                            "VALUES (?, ?, ?, ?)",
                            (kind, scope_id, float(words), json.dumps(detail, sort_keys=True)),
                        )
                        written.append(kind)
        except Exception as exc:  # noqa: BLE001 — an alert never fails the write it follows
            log_failure_once("a size-alert write", exc)
        return written

    def list_open_size_alerts(self) -> list[dict[str, Any]]:
        """Scopes currently above a level: ``scope_id``, ``level``, the latest crossing's words,
        and for ``alert`` the oldest ids listed. Read by `strata stats memory`."""
        out = []
        for r in self._conn.execute(
            "SELECT scope_id, level, changed_at FROM directive_size_state WHERE above = 1 "
            "ORDER BY scope_id, level"
        ).fetchall():
            kind = "directive_size_alert" if r["level"] == "alert" else "directive_size_warn"
            ev = self._conn.execute(
                "SELECT value, detail FROM metrics_events WHERE kind = ? AND scope_id = ? "
                "ORDER BY id DESC LIMIT 1",
                (kind, r["scope_id"]),
            ).fetchone()
            detail = json.loads(ev["detail"]) if ev is not None and ev["detail"] else {}
            out.append(
                {
                    "scope_id": r["scope_id"],
                    "level": r["level"],
                    "since": r["changed_at"],
                    "words": detail.get("words"),
                    "oldest": detail.get("oldest", []),
                }
            )
        return out

    def _insert_directive_proposals(
        self, proposals: Sequence[DirectiveProposalInput], *, contribution_id: str
    ) -> None:
        """Insert *proposals* for *contribution_id* inside the caller's transaction."""
        for proposal in proposals:
            self._conn.execute(
                "INSERT INTO directive_proposals (id, scope_id, contribution_id, kind, wording, "
                "note) SELECT ?, scope_id, id, ?, ?, ? FROM contributions WHERE id = ?",
                (
                    _new_directive_proposal_id(),
                    proposal.kind,
                    proposal.wording,
                    proposal.note,
                    contribution_id,
                ),
            )

    # ------------------------------------------------------------------
    # The pending list (migration 0034, ADR 0020 D2/D11/D17)
    # ------------------------------------------------------------------

    def _insert_pending_notices(
        self,
        notices: Sequence[PendingNoticeInput],
        *,
        contribution_id: str,
        judgment_id: str,
    ) -> None:
        """Insert *notices* for *contribution_id*'s CONTRIBUTOR scope (D11), inside the caller's
        transaction."""
        if not notices:
            return
        row = self._conn.execute(
            "SELECT contributor_scope_id FROM contributions WHERE id = ?", (contribution_id,)
        ).fetchone()
        if row is None:
            return  # the judgment insert already raised for an unknown contribution
        for notice in notices:
            self._conn.execute(
                "INSERT INTO pending_notices (id, scope_id, kind, contribution_id, judgment_id, "
                "reason) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    _new_pending_notice_id(),
                    row["contributor_scope_id"],
                    notice.kind,
                    contribution_id,
                    judgment_id,
                    notice.reason,
                ),
            )

    _NOTICE_COLUMNS = (
        "id, scope_id, kind, contribution_id, judgment_id, reason, created_at, state, "
        "resolved_at, resolved_note"
    )

    def list_pending_notices(
        self, *, scope_id: str, states: Sequence[str] = ("open",)
    ) -> list[PendingNotice]:
        """*scope_id*'s notices in *states*, newest first."""
        marks = ", ".join("?" for _ in states)
        rows = self._conn.execute(
            f"SELECT {self._NOTICE_COLUMNS} FROM pending_notices "
            f"WHERE scope_id = ? AND state IN ({marks}) ORDER BY created_at DESC, rowid DESC",
            (scope_id, *states),
        ).fetchall()
        return [PendingNotice(**dict(row)) for row in rows]

    def get_pending_notice(self, notice_id: str) -> PendingNotice | None:
        row = self._conn.execute(
            f"SELECT {self._NOTICE_COLUMNS} FROM pending_notices WHERE id = ?", (notice_id,)
        ).fetchone()
        return None if row is None else PendingNotice(**dict(row))

    def resolve_pending_notice(
        self, notice_id: str, *, state: str, note: str | None = None
    ) -> bool:
        """Move an OPEN notice to *state* (``dismissed`` | ``resubmitted`` | ``acted``).
        Returns whether a row changed: a notice is resolved once."""
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE pending_notices SET state = ?, resolved_at = datetime('now'), "
                "resolved_note = ? WHERE id = ? AND state = 'open'",
                (state, note, notice_id),
            )
        return cursor.rowcount == 1

    def close_resubmitted_notice(self, notice_id: str, *, note: str | None = None) -> bool:
        """Move a ``resubmitted`` notice to ``acted``: its new contribution was admitted."""
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE pending_notices SET state = 'acted', resolved_at = datetime('now'), "
                "resolved_note = COALESCE(?, resolved_note) "
                "WHERE id = ? AND state = 'resubmitted'",
                (note, notice_id),
            )
        return cursor.rowcount == 1

    def close_pending_notices_for_contribution(
        self, contribution_id: str, *, state: str = "acted", note: str | None = None
    ) -> int:
        """Close every OPEN notice of *contribution_id* (a re-judged admit closes its own)."""
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE pending_notices SET state = ?, resolved_at = datetime('now'), "
                "resolved_note = ? WHERE contribution_id = ? AND state = 'open'",
                (state, note, contribution_id),
            )
        return cursor.rowcount

    def set_directive_proposal_state(self, proposal_id: str, *, state: str) -> bool:
        """Move an OPEN wording/ratification proposal to ``dismissed`` or ``adopted``."""
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE directive_proposals SET state = ?, resolved_at = datetime('now') "
                "WHERE id = ? AND state = 'open'",
                (state, proposal_id),
            )
        return cursor.rowcount == 1

    def get_directive_proposal(self, proposal_id: str) -> DirectiveProposal | None:
        row = self._conn.execute(
            "SELECT id, scope_id, contribution_id, kind, wording, note, state, created_at, "
            "resolved_at FROM directive_proposals WHERE id = ?",
            (proposal_id,),
        ).fetchone()
        return None if row is None else DirectiveProposal(**dict(row))

    def record_pending_shown(
        self, *, scope_id: str, item_ids: Sequence[str], session_id: str
    ) -> None:
        """Note that *session_id* was shown *item_ids* (the first ``shown_at`` is kept)."""
        if not item_ids:
            return
        with self._conn:
            self._conn.executemany(
                "INSERT OR IGNORE INTO pending_shown (item_id, session_id, scope_id) "
                "VALUES (?, ?, ?)",
                [(item_id, session_id, scope_id) for item_id in item_ids],
            )

    def pending_shown_info(self, item_ids: Sequence[str]) -> dict[str, tuple[str, int]]:
        """``{item_id: (first shown_at, distinct sessions shown)}`` for the items ever shown."""
        if not item_ids:
            return {}
        marks = ", ".join("?" for _ in item_ids)
        rows = self._conn.execute(
            f"SELECT item_id, MIN(shown_at) AS first_at, COUNT(DISTINCT session_id) AS sessions "
            f"FROM pending_shown WHERE item_id IN ({marks}) GROUP BY item_id",
            tuple(item_ids),
        ).fetchall()
        return {row["item_id"]: (row["first_at"], row["sessions"]) for row in rows}

    def escalate_pending(self, *, item_id: str, scope_id: str, kind: str, reason: str) -> bool:
        """Mark *item_id* escalated. Returns True only the first time (one row per item)."""
        with self._conn:
            cursor = self._conn.execute(
                "INSERT OR IGNORE INTO pending_escalations (item_id, scope_id, kind, reason) "
                "VALUES (?, ?, ?, ?)",
                (item_id, scope_id, kind, reason),
            )
        return cursor.rowcount == 1

    def list_pending_escalations(self, *, scope_id: str | None = None) -> list[dict[str, str]]:
        """Escalated items, oldest first: ``item_id, scope_id, kind, reason, escalated_at``."""
        where, params = ("WHERE scope_id = ?", (scope_id,)) if scope_id else ("", ())
        rows = self._conn.execute(
            f"SELECT item_id, scope_id, kind, reason, escalated_at FROM pending_escalations "
            f"{where} ORDER BY escalated_at ASC, rowid ASC",
            params,
        ).fetchall()
        return [dict(row) for row in rows]

    def list_directive_proposals(
        self,
        *,
        scope_id: str,
        states: Sequence[str] = ("open", "adopted", "dismissed"),
        kind: str | None = None,
    ) -> list[DirectiveProposal]:
        """Wording suggestions and ratifications filed for *scope_id*, oldest first.

        Read by tests in 1.24 slice 1c; the listing surface is a later slice's."""
        marks = ", ".join("?" for _ in states)
        where = f"scope_id = ? AND state IN ({marks})"
        params: list[str] = [scope_id, *states]
        if kind is not None:
            where += " AND kind = ?"
            params.append(kind)
        rows = self._conn.execute(
            f"SELECT id, scope_id, contribution_id, kind, wording, note, state, created_at, "
            f"resolved_at FROM directive_proposals WHERE {where} "
            f"ORDER BY created_at ASC, rowid ASC",
            params,
        ).fetchall()
        return [DirectiveProposal(**dict(row)) for row in rows]

    # -- human review (ADR 0018, #126) ---------------------------------------------------------

    def get_held_payload(self, contribution_id: str) -> str | None:
        """The judge's whole answer for a held judgment (JSON), or ``None``."""
        row = self._conn.execute(
            "SELECT payload_json FROM held_judgments WHERE contribution_id = ?",
            (contribution_id,),
        ).fetchone()
        return None if row is None else str(row["payload_json"])

    def set_judgment_disposition(self, contribution_id: str, disposition: str) -> None:
        """Move a held judgment to ``approved`` / ``rejected`` / ``lapsed`` / ``kept_context``.
        Only the disposition
        changes; the verdict is never touched. Raises ``KeyError`` when the contribution has no
        HELD judgment (an item is disposed of once)."""
        weaker_than = None
        if disposition == "kept_context":  # stored as migration 0054 says
            payload = json.loads(self.get_held_payload(contribution_id) or "{}")
            weaker_than = payload["judgment"]["weaker_than"]["rule_id"]
            disposition = "rejected"
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE judgments SET disposition = ?, weaker_than = COALESCE(?, weaker_than) "
                "WHERE contribution_id = ? AND disposition = 'held'",
                (disposition, weaker_than, contribution_id),
            )
        if cursor.rowcount != 1:
            raise KeyError(f"{contribution_id} has no held judgment.")

    def list_held_judgments(self, *, scope_id: str | None = None) -> list[HeldJudgment]:
        """Judgments held for the operator, oldest first."""
        where = "AND c.scope_id = ?" if scope_id is not None else ""
        params: tuple[str, ...] = (scope_id,) if scope_id is not None else ()
        rows = self._conn.execute(
            f"""
            SELECT c.id AS contribution_id, c.scope_id AS scope_id, j.decision AS decision,
                   j.created_at AS held_at
            FROM judgments j JOIN contributions c ON c.id = j.contribution_id
            WHERE j.disposition = 'held' {where}
            ORDER BY j.created_at ASC, j.rowid ASC
            """,
            params,
        ).fetchall()
        return [HeldJudgment(**dict(row)) for row in rows]

    def append_held_condense(
        self,
        *,
        scope_id: str,
        contribution_ids: Sequence[str],
        new_context: str,
        lineage: Sequence[object],
        dropped_note_ids: Sequence[str],
        old_words: int,
        new_words: int,
        summary_version: int,
        reason: str,
    ) -> HeldCondense:
        """Keep a held condense for the operator. Changes nothing else."""
        item_id = _new_held_condense_id()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO held_condenses
                    (id, scope_id, contribution_ids, new_context, lineage_json, dropped_json,
                     old_words, new_words, summary_version, reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id,
                    scope_id,
                    json.dumps(list(contribution_ids)),
                    new_context,
                    json.dumps(list(lineage)),
                    json.dumps(list(dropped_note_ids)),
                    old_words,
                    new_words,
                    summary_version,
                    reason,
                ),
            )
        held = self.get_held_condense(item_id)
        assert held is not None
        return held

    @staticmethod
    def _held_condense(row: sqlite3.Row) -> HeldCondense:
        data = dict(row)
        return HeldCondense(
            id=data["id"],
            scope_id=data["scope_id"],
            contribution_ids=json.loads(data["contribution_ids"]),
            new_context=data["new_context"],
            lineage=json.loads(data["lineage_json"]),
            dropped_note_ids=json.loads(data["dropped_json"]),
            old_words=data["old_words"],
            new_words=data["new_words"],
            summary_version=data["summary_version"],
            reason=data["reason"],
            created_at=data["created_at"],
            disposition=data["disposition"],
            resolved_at=data["resolved_at"],
            resolved_note=data["resolved_note"],
        )

    def get_held_condense(self, item_id: str) -> HeldCondense | None:
        row = self._conn.execute("SELECT * FROM held_condenses WHERE id = ?", (item_id,)).fetchone()
        return None if row is None else self._held_condense(row)

    def list_held_condenses(
        self, *, scope_id: str | None = None, disposition: str | None = None
    ) -> list[HeldCondense]:
        clauses, params = [], []
        if scope_id is not None:
            clauses.append("scope_id = ?")
            params.append(scope_id)
        if disposition is not None:
            clauses.append("disposition = ?")
            params.append(disposition)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM held_condenses {where} ORDER BY created_at ASC, rowid ASC", params
        ).fetchall()
        return [self._held_condense(r) for r in rows]

    def set_held_condense_disposition(
        self, item_id: str, disposition: str, *, note: str | None = None
    ) -> bool:
        """Move a HELD condense to ``approved`` / ``retried`` / ``lapsed`` (disposed of once).
        Returns whether a held row changed."""
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE held_condenses SET disposition = ?, resolved_at = datetime('now'), "
                "resolved_note = ? WHERE id = ? AND disposition = 'held'",
                (disposition, note, item_id),
            )
        return cursor.rowcount == 1

    def lapse_held_condenses(
        self, scope_id: str, *, contribution_ids: Sequence[str] | None = None, note: str
    ) -> int:
        """Lapse the scope's held condenses: all of them, or those for any of *contribution_ids*."""
        lapsed = 0
        for held in self.list_held_condenses(scope_id=scope_id, disposition="held"):
            if contribution_ids is not None and not set(contribution_ids) & set(
                held.contribution_ids
            ):
                continue
            lapsed += int(self.set_held_condense_disposition(held.id, "lapsed", note=note))
        return lapsed

    def record_summary_snapshot(
        self, scope_id: str, version: int, rendered: str, *, keep: int
    ) -> None:
        """1.25 A2: keep the rendered summary of *version*, and only the newest *keep* per scope."""
        with self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO summary_snapshots (scope_id, version, rendered) "
                "VALUES (?, ?, ?)",
                (scope_id, version, rendered),
            )
            self._conn.execute(
                "DELETE FROM summary_snapshots WHERE scope_id = ? AND version NOT IN "
                "(SELECT version FROM summary_snapshots WHERE scope_id = ? "
                "ORDER BY version DESC LIMIT ?)",
                (scope_id, scope_id, max(1, keep)),
            )

    def get_summary_snapshot(self, scope_id: str, version: int) -> str | None:
        row = self._conn.execute(
            "SELECT rendered FROM summary_snapshots WHERE scope_id = ? AND version = ?",
            (scope_id, version),
        ).fetchone()
        return None if row is None else row[0]

    def oldest_summary_snapshot(self, scope_id: str) -> int | None:
        row = self._conn.execute(
            "SELECT MIN(version) FROM summary_snapshots WHERE scope_id = ?", (scope_id,)
        ).fetchone()
        return None if row is None else row[0]

    @staticmethod
    def db_snapshot_sink(db_path: str, config_path: Path | None = None):  # noqa: ANN205
        """A sink that opens its own short-lived connection to *db_path* (for a SummaryStore built
        where no record store is at hand, like a per-request Console dependency)."""

        def sink(scope_id: str, version: int, rendered: str) -> None:
            with RecordStore(db_path) as store:
                store.snapshot_sink(config_path)(scope_id, version, rendered)

        return sink

    def apply_context_plan(self, scope_id: str, version: int, plan: Sequence[Mapping]) -> None:
        """1.25 B2: give the rows of *version* the ids and sources a verdict's ops decided. A
        replaced line keeps its old id, and so does a line the file's trim changed. An id is
        taken from the plan only if this scope already had it; a row the plan does not name (an
        engine-added line) stays."""
        rows = self.context_lines_at(scope_id, version)
        had = {
            r[0]
            for r in self._conn.execute(
                "SELECT line_id FROM context_lines WHERE scope_id = ?", (scope_id,)
            )
        }
        free: dict[str, list[ContextLine]] = {}
        # rows that are new at this version first: they are what the ops wrote
        for row in sorted(rows, key=lambda r: r.since_version != version):
            free.setdefault(row.text, []).append(row)
        with self._own_or_nested_transaction():
            for line in sorted(plan, key=lambda x: not x["changed"]):
                if not free.get(line["text"]):
                    continue
                row = free[line["text"]].pop(0)
                line_id = line["line_id"] if line["line_id"] in had else row.line_id
                self._conn.execute(
                    "UPDATE context_lines SET line_id = ?, rests_on = ? WHERE scope_id = ? "
                    "AND version = ? AND position = ?",
                    (line_id, json.dumps(line["rests_on"]), scope_id, version, row.position),
                )

    def _insert_line_drop(
        self,
        scope_id: str,
        version: int,
        line: ContextLine,
        dropped_ids: Sequence[str],
    ) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO context_line_drops (id, scope_id, line_id, text, rests_on, "
            "dropped_ids, version, removed_by, ref, reason, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'rewrite', NULL, NULL, ?)",
            (
                f"ld_{secrets.token_hex(8)}",
                scope_id,
                line.line_id,
                line.text,
                json.dumps(line.rests_on),
                json.dumps(list(dropped_ids)),
                version,
                datetime.now(tz=UTC).strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )

    def settle_line_drops(
        self,
        scope_id: str,
        version: int,
        *,
        removed_by: str,
        ref: str | None,
        previous_version: int | None = None,
        reasons: Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """Finish the drop rows of *version* once the verdict's ids and sources are applied: a
        row whose line is still there is a replace (it keeps only the sources the line stopped
        carrying, and goes away if none), and every row learns who removed it and why. Returns
        the rows of the version."""
        current = {line.line_id: line for line in self.context_lines_at(scope_id, version)}
        with self._own_or_nested_transaction():
            # a line that stayed under its own text but stopped carrying a source
            for old in (
                []
                if previous_version is None
                else self.context_lines_at(scope_id, previous_version)
            ):
                line = current.get(old.line_id)
                lost = (
                    []
                    if line is None
                    else [i for i in _known(old.rests_on) if i not in line.rests_on]
                )
                if lost:
                    self._insert_line_drop(scope_id, version, old, lost)
            for row in self.list_context_line_drops(scope_id=scope_id, version=version):
                line = current.get(row["line_id"])
                reason = (reasons or {}).get(row["line_id"]) or row["reason"]
                dropped = row["dropped_ids"]
                if line is not None:
                    dropped = [i for i in dropped if i not in line.rests_on]
                    if not dropped:
                        self._conn.execute(
                            "DELETE FROM context_line_drops WHERE id = ?", (row["id"],)
                        )
                        continue
                    reason = "replaced"
                self._conn.execute(
                    "UPDATE context_line_drops SET removed_by = ?, ref = ?, reason = ?, "
                    "dropped_ids = ? WHERE id = ?",
                    (removed_by, ref, reason, json.dumps(dropped), row["id"]),
                )
        return self.list_context_line_drops(scope_id=scope_id, version=version)

    def list_removed_lines(self, *, scope_id: str | None = None) -> list[dict[str, Any]]:
        """Context-line drop rows of one scope, or of every scope, each naming its scope; oldest
        first."""
        ids = (
            [scope_id]
            if scope_id is not None
            else [
                r[0]
                for r in self._conn.execute(
                    "SELECT DISTINCT scope_id FROM context_line_drops ORDER BY scope_id"
                )
            ]
        )
        return [
            {"scope_id": sid, **row}
            for sid in ids
            for row in self.list_context_line_drops(scope_id=sid)
        ]

    def list_context_line_drops(
        self, *, scope_id: str, version: int | None = None
    ) -> list[dict[str, Any]]:
        """The scope's context-line drop rows, oldest first."""
        sql = (
            "SELECT id, line_id, text, rests_on, dropped_ids, version, removed_by, ref, reason, "
            "created_at FROM context_line_drops WHERE scope_id = ?"
        )
        params: list[Any] = [scope_id]
        if version is not None:
            sql += " AND version = ?"
            params.append(version)
        keys = (
            "id", "line_id", "text", "rests_on", "dropped_ids", "version", "removed_by", "ref",
            "reason", "created_at",
        )  # fmt: skip
        out = []
        for row in self._conn.execute(sql + " ORDER BY version, rowid", params):
            item = dict(zip(keys, row, strict=True))
            item["rests_on"] = json.loads(item["rests_on"])
            item["dropped_ids"] = json.loads(item["dropped_ids"])
            out.append(item)
        return out

    def engine_versions_seen(self) -> list[tuple[str, str]]:
        """``(version, first_seen_at)`` for every engine version that opened this store."""
        rows = self._conn.execute("SELECT version, first_seen_at FROM engine_versions")
        return [(r[0], r[1]) for r in rows]

    def admitted_versions(self, scope_id: str) -> dict[str, int | None]:
        """``{contribution_id: summary version its verdict produced}`` for the scope."""
        return dict(
            self._conn.execute(
                "SELECT j.contribution_id, j.summary_version FROM judgments j "
                "JOIN contributions c ON c.id = j.contribution_id WHERE c.scope_id = ?",
                (scope_id,),
            ).fetchall()
        )

    @contextmanager
    def _own_or_nested_transaction(self) -> Iterator[None]:
        """Our own ``BEGIN IMMEDIATE`` transaction, or a SAVEPOINT inside the caller's open one
        (which stays the caller's to commit)."""
        if not self._conn.in_transaction:
            with self._conn:
                self._conn.execute("BEGIN IMMEDIATE")
                yield
            return
        self._conn.execute("SAVEPOINT context_lines")
        try:
            yield
        except BaseException:
            self._conn.execute("ROLLBACK TO context_lines")
            self._conn.execute("RELEASE context_lines")
            raise
        self._conn.execute("RELEASE context_lines")

    def add_summary_scope_flag(
        self, scope_id: str, version: int, line: ContextLine, scope_ids: Sequence[str]
    ) -> None:
        """#282: keep the open flag of a line that names *scope_ids* without a source."""
        with self._own_or_nested_transaction():
            self._conn.execute(
                "INSERT OR REPLACE INTO summary_scope_flags "
                "(scope_id, version, line_id, line_text, scope_ids) VALUES (?, ?, ?, ?, ?)",
                (scope_id, version, line.line_id, line.text, json.dumps(list(scope_ids))),
            )

    def list_summary_scope_flags(self) -> list[dict]:
        """Every stored scope flag, newest first."""
        rows = self._conn.execute(
            "SELECT scope_id, version, line_id, line_text, scope_ids, flagged_at "
            "FROM summary_scope_flags ORDER BY rowid DESC"
        ).fetchall()
        return [{**dict(r), "scope_ids": json.loads(r["scope_ids"])} for r in rows]

    def context_lines_at(self, scope_id: str, version: int) -> list[ContextLine]:
        rows = self._conn.execute(
            "SELECT position, line_id, text, rests_on, since_version FROM context_lines "
            "WHERE scope_id = ? AND version = ? ORDER BY position",
            (scope_id, version),
        ).fetchall()
        return [ContextLine(r[0], r[1], r[2], json.loads(r[3]), r[4]) for r in rows]

    def current_context_lines(self, scope_id: str) -> list[ContextLine]:
        """The rows of the newest version this store has lines for."""
        (version,) = self._conn.execute(
            "SELECT MAX(version) FROM context_lines WHERE scope_id = ?", (scope_id,)
        ).fetchone()
        return [] if version is None else self.context_lines_at(scope_id, version)

    def _context_rows(
        self,
        scope_id: str,
        version: int,
        context: str,
        texts: Sequence[str],
        have: Sequence[ContextLine],
    ) -> tuple[list[ContextLine], Sequence[ContextLine]]:
        """What the rows of *context* (its lines are *texts*) are at *version*, and the rows they
        were matched against. *have* are the rows stored for that version now. A line that was in
        no earlier row has the empty ``line_id``. Writes nothing."""
        from strata.lineage import context_hash  # noqa: PLC0415 — lineage imports this module

        (previous,) = self._conn.execute(
            "SELECT MAX(version) FROM context_lines WHERE scope_id = ? AND version < ?",
            (scope_id, version),
        ).fetchone()
        # a same-version rewrite (a hand edit) keeps ids from the rows it replaces
        base = have or ([] if previous is None else self.context_lines_at(scope_id, previous))
        pool: dict[str, list[ContextLine]] = {}
        for line in base:
            pool.setdefault(line.text, []).append(line)
        lineage = self.context_lineage_for(scope_id, context_hash(context))
        sources = {entry.line: list(entry.sources) for entry in lineage or []}
        rows: list[ContextLine] = []
        number = 0
        for position, text in enumerate(texts):
            number += bool(text.strip())
            if pool.get(text):
                old = pool[text].pop(0)
                line_id, rests_on, since = old.line_id, old.rests_on, old.since_version
            else:
                line_id, since = "", version
                rests_on = [UNKNOWN_SOURCE] if text.strip() else []
            if rests_on == [UNKNOWN_SOURCE] and number in sources:
                rests_on = sources[number]
            rows.append(ContextLine(position, line_id, text, rests_on, since))
        return rows, base

    def read_context_lines(self, scope_id: str, version: int, context: str) -> list[ContextLine]:
        """The rows :meth:`sync_context_lines` gives *context* at *version*, without writing them:
        a line the store has no row for yet (a store from before 1.25, a hand edit) comes back
        with the empty ``line_id``."""
        texts = context.split("\n") if context else []
        have = self.context_lines_at(scope_id, version)
        if [line.text for line in have] == texts:
            return have
        return self._context_rows(scope_id, version, context, texts, have)[0]

    def sync_context_lines(
        self, scope_id: str, version: int, context: str, *, keep: int | None = None
    ) -> list[ContextLine]:
        """The rows of *context* at summary *version*, written now if missing (the lazy seed, and
        every write). A line with the text of a line of the newest earlier version keeps its id,
        sources and ``since_version`` (matched in order); any other line gets a new id and the
        sources the stored lineage names for this exact text, else ``["unknown"]``. One
        transaction, idempotent: a second call for the same text changes nothing. With *keep*,
        only the newest *keep* versions stay (the current one always does)."""
        texts = context.split("\n") if context else []
        # an emptied context keeps one blank row, so the lines before it are not read as current
        if (
            not texts
            and self._conn.execute(
                "SELECT 1 FROM context_lines WHERE scope_id = ? AND version <= ?",
                (scope_id, version),
            ).fetchone()
        ):
            texts = [""]
        have = self.context_lines_at(scope_id, version)
        if [line.text for line in have] == texts and keep is None:
            return have
        with self._own_or_nested_transaction():
            have = self.context_lines_at(scope_id, version)
            if [line.text for line in have] != texts:
                rows, base = self._context_rows(scope_id, version, context, texts, have)
                self._conn.execute(
                    "DELETE FROM context_lines WHERE scope_id = ? AND version = ?",
                    (scope_id, version),
                )
                for row in rows:
                    self._conn.execute(
                        "INSERT OR IGNORE INTO context_lines (scope_id, version, position, "
                        "line_id, text, rests_on, since_version) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            scope_id,
                            version,
                            row.position,
                            row.line_id or f"l_{secrets.token_hex(8)}",
                            row.text,
                            json.dumps(row.rests_on),
                            row.since_version,
                        ),
                    )
                kept = {line.line_id for line in self.context_lines_at(scope_id, version)}
                for line in base:
                    if line.line_id not in kept and line.text.strip():
                        self._insert_line_drop(scope_id, version, line, _known(line.rests_on))
            if keep is not None:
                self._conn.execute(
                    "DELETE FROM context_lines WHERE scope_id = ? AND (version > ? OR version "
                    "<= ?)",
                    (scope_id, version, version - max(1, keep)),
                )
        return self.context_lines_at(scope_id, version)

    def _apply_lineage_to_lines(
        self, scope_id: str, context_hash_: str, lines: Sequence[tuple[int, Sequence[str]]]
    ) -> None:
        """Give the newest version's rows the sources just validated for exactly their text. The
        validated lineage WINS over whatever sources a row already had (it is the authority for
        the current text); only :meth:`sync_context_lines` keeps a line's known sources."""
        from strata.lineage import context_hash  # noqa: PLC0415

        current = self.current_context_lines(scope_id)
        if not current or context_hash("\n".join(r.text for r in current)) != context_hash_:
            return
        (version,) = self._conn.execute(
            "SELECT MAX(version) FROM context_lines WHERE scope_id = ?", (scope_id,)
        ).fetchone()
        sources = {number: list(ids) for number, ids in lines}
        number = 0
        for row in current:
            if not row.text.strip():
                continue
            number += 1
            if number in sources:
                self._conn.execute(
                    "UPDATE context_lines SET rests_on = ? WHERE scope_id = ? AND version = ? "
                    "AND position = ?",
                    (json.dumps(sources[number]), scope_id, version, row.position),
                )

    def snapshot_sink(self, config_path: Path | None):  # noqa: ANN201
        """The callable a :class:`SummaryStore` hands each write to (see ``attach_snapshots``)."""
        from strata import memory_settings  # noqa: PLC0415
        from strata.summary_store import parse_rendered  # noqa: PLC0415

        def sink(scope_id: str, version: int, rendered: str) -> None:
            path = config_path if config_path is not None else memory_settings.project_config_path()
            keep = memory_settings.read(path, memory_settings.DELTA_HISTORY_VERSIONS)
            self.record_summary_snapshot(scope_id, version, rendered, keep=keep)
            self.sync_context_lines(scope_id, version, parse_rendered(rendered).context, keep=keep)

        return sink

    def append_restore_request(
        self, *, scope_id: str, directive_id: str, reason: str, actor_session_id: str
    ) -> RestoreRequest:
        """Record a session's restore as HELD; a held request for the same directive is reused."""
        with self._conn:
            existing = self._conn.execute(
                "SELECT * FROM restore_requests WHERE scope_id = ? AND directive_id = ? "
                "AND disposition = 'held'",
                (scope_id, directive_id),
            ).fetchone()
            if existing is not None:
                return RestoreRequest(**dict(existing))
            request_id = _new_restore_request_id()
            self._conn.execute(
                "INSERT INTO restore_requests (id, scope_id, directive_id, reason, "
                "actor_session_id) VALUES (?, ?, ?, ?, ?)",
                (request_id, scope_id, directive_id, reason, actor_session_id),
            )
        request = self.get_restore_request(request_id)
        assert request is not None
        return request

    def get_restore_request(self, request_id: str) -> RestoreRequest | None:
        row = self._conn.execute(
            "SELECT * FROM restore_requests WHERE id = ?", (request_id,)
        ).fetchone()
        return None if row is None else RestoreRequest(**dict(row))

    def list_restore_requests(
        self, *, scope_id: str | None = None, disposition: str | None = None
    ) -> list[RestoreRequest]:
        clauses, params = [], []
        if scope_id is not None:
            clauses.append("scope_id = ?")
            params.append(scope_id)
        if disposition is not None:
            clauses.append("disposition = ?")
            params.append(disposition)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM restore_requests {where} ORDER BY requested_at ASC, rowid ASC",  # noqa: S608
            params,
        ).fetchall()
        return [RestoreRequest(**dict(row)) for row in rows]

    def set_restore_request_check(self, request_id: str, check: dict) -> None:
        """Keep what the meaning check said on a held restore request (1.27, #331)."""
        with self._conn:
            self._conn.execute(
                "UPDATE restore_requests SET resolution = ? WHERE id = ?",
                (json.dumps({"meaning_check": check}, sort_keys=True), request_id),
            )

    def set_change_event_after(self, event_id: str, after: str) -> None:
        """Replace a change event's ``after``: a structure pair's judged state (1.27, #331)."""
        with self._conn:
            self._conn.execute("UPDATE change_events SET after = ? WHERE id = ?", (after, event_id))

    def set_restore_request_disposition(
        self, request_id: str, disposition: str, *, resolution: str | None = None
    ) -> None:
        """Move a HELD restore request to ``approved`` / ``rejected`` / ``lapsed`` (once)."""
        current = self.get_restore_request(request_id)
        if current is not None and current.meaning_check is not None:
            # the checked pair stays on the request, with what the operator did about it
            resolution = json.dumps(
                {
                    "meaning_check": current.meaning_check,
                    "operator_reason": resolution,
                    "accepted": disposition == "approved",
                },
                sort_keys=True,
            )
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE restore_requests SET disposition = ?, resolution = ? "
                "WHERE id = ? AND disposition = 'held'",
                (disposition, resolution, request_id),
            )
        if cursor.rowcount != 1:
            raise KeyError(f"{request_id} is not a held restore request.")

    def append_retirement_request(
        self,
        *,
        scope_id: str,
        directive_id: str,
        kind: Literal["currency", "correction"],
        notice: str,
        actor_session_id: str,
    ) -> RetirementRequest:
        """Record a bound session's own retire as a HELD request (level 1). Changes nothing else."""
        request_id = _new_retirement_request_id()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO retirement_requests
                    (id, scope_id, directive_id, kind, notice, actor_session_id)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (request_id, scope_id, directive_id, kind, notice, actor_session_id),
            )
        request = self.get_retirement_request(request_id)
        assert request is not None
        return request

    def get_retirement_request(self, request_id: str) -> RetirementRequest | None:
        row = self._conn.execute(
            "SELECT * FROM retirement_requests WHERE id = ?", (request_id,)
        ).fetchone()
        return None if row is None else RetirementRequest(**dict(row))

    def list_retirement_requests(
        self, *, scope_id: str | None = None, disposition: str | None = None
    ) -> list[RetirementRequest]:
        clauses, params = [], []
        if scope_id is not None:
            clauses.append("scope_id = ?")
            params.append(scope_id)
        if disposition is not None:
            clauses.append("disposition = ?")
            params.append(disposition)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM retirement_requests {where} ORDER BY requested_at ASC, rowid ASC",
            params,
        ).fetchall()
        return [RetirementRequest(**dict(row)) for row in rows]

    def set_request_disposition(
        self, request_id: str, disposition: str, *, reason: str | None = None
    ) -> None:
        """Move a HELD request to ``approved`` / ``rejected`` / ``lapsed`` (disposed of once)."""
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE retirement_requests SET disposition = ?, reason = ? "
                "WHERE id = ? AND disposition = 'held'",
                (disposition, reason, request_id),
            )
        if cursor.rowcount != 1:
            raise KeyError(f"{request_id} is not a held retirement request.")

    def append_review_act(
        self,
        *,
        item_id: str,
        scope_id: str,
        action: Literal["approve", "reject", "lapse", "keep_context"],
        actor: str,
        reason: str | None = None,
        directive_id: str | None = None,
    ) -> ReviewAct:
        act_id = _new_review_act_id()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO review_acts (id, item_id, scope_id, action, actor, reason, directive_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (act_id, item_id, scope_id, action, actor, reason, directive_id),
            )
        row = self._conn.execute("SELECT * FROM review_acts WHERE id = ?", (act_id,)).fetchone()
        return ReviewAct(**dict(row))

    def list_review_acts(self, *, item_id: str | None = None) -> list[ReviewAct]:
        where, params = ("WHERE item_id = ?", (item_id,)) if item_id is not None else ("", ())
        rows = self._conn.execute(
            f"SELECT * FROM review_acts {where} ORDER BY created_at ASC, rowid ASC", params
        ).fetchall()
        return [ReviewAct(**dict(row)) for row in rows]

    def _insert_relation_calls(
        self,
        relations: Sequence[Mapping[str, Any]],
        *,
        contribution_id: str | None = None,
        act_id: str | None = None,
    ) -> None:
        """Write relation rows keyed by exactly one of *contribution_id* / *act_id* (the table
        CHECKs it). Inside the caller's transaction; never commits."""
        for outcome in relations:
            call = outcome.get("call", "context")
            self._conn.execute(
                """
                INSERT OR REPLACE INTO relation_calls
                    (id, contribution_id, act_id, call, answer_kind, inherited_id, origin,
                     occurrence_span, instead_span, requirement_span, verdict, fallback, reason,
                     marker)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _new_relation_call_id(),
                    contribution_id,
                    act_id,
                    call,
                    outcome.get("kind") or outcome.get("relation"),
                    outcome.get("inherited_id"),
                    outcome.get("origin"),
                    outcome.get("occurrence_span"),
                    outcome.get("instead_span"),
                    outcome.get("requirement_span"),
                    outcome["verdict"],
                    1 if outcome.get("fallback") else 0,
                    outcome.get("reason"),
                    outcome.get("marker"),
                ),
            )

    def get_relation_calls(self, contribution_id: str) -> list[dict[str, Any]]:
        """The relation re-ask answers recorded with *contribution_id*'s judgment (oldest
        first; empty when no re-ask fired or the judgment predates the table)."""
        return self._relation_rows("contribution_id", contribution_id)

    def get_publication_relation_calls(self, act_id: str) -> list[dict[str, Any]]:
        """The relation re-ask answers recorded with a publication act's judgment, accepted or
        declined (empty when the #243 check ran no re-ask for it)."""
        return self._relation_rows("act_id", act_id)

    def _relation_rows(self, key: str, value: str) -> list[dict[str, Any]]:
        assert key in ("contribution_id", "act_id")
        rows = self._conn.execute(
            f"""
            SELECT call, answer_kind, inherited_id, origin, occurrence_span, instead_span,
                   requirement_span, verdict, fallback, reason, marker
            FROM relation_calls WHERE {key} = ? ORDER BY rowid
            """,  # noqa: S608 - key is one of two fixed column names
            (value,),
        ).fetchall()
        return [{**dict(r), "fallback": bool(r["fallback"])} for r in rows]

    def record_judgment_and_raise(
        self,
        *,
        contribution_id: str,
        decision: Literal["accept_as_context", "decline"],
        judged_by: str,
        notes: str | None = None,
        raise_contribution: RaisedContributionInput | None = None,
        raise_operator_evidence: OperatorEvidenceInput | None = None,
    ) -> tuple[Judgment, Contribution | None]:
        """Record a directive-target outcome's judgment and, when its disposition is
        `failed` and the issuer differs from the reporter, its engine-minted raise —
        atomically (ADR 0017 P5): never a judgment recorded with no raise that was
        due, or a raise with no judgment underneath it. A DEDICATED method rather
        than new parameters on :meth:`record_judgment` — that one stays exactly as
        every other caller already uses it.

        At most one of *raise_contribution*/*raise_operator_evidence* may be given
        — an outcome raises to exactly one kind of issuer (a scope, or the
        operator). Neither is given for `held`/`decline`, or when issuer == reporter
        (nothing to raise), or for a `failed` outcome the caller has already
        confirmed was not raised (see the bound: never raise a contribution whose
        own `raised_from` is set — checked by the caller, before this is called,
        never re-derived here).

        Returns:
            ``(judgment, raised_contribution)`` — the second element is ``None``
            unless *raise_contribution* was given (never set alongside
            *raise_operator_evidence*, which writes no contribution at all).
        """
        if raise_contribution is not None and raise_operator_evidence is not None:
            raise ValueError(
                "at most one of raise_contribution/raise_operator_evidence may be given"
            )
        judgment_id = _new_judgment_id()
        raised_contribution_id: str | None = None
        with self._conn:  # one transaction: the judgment, and the raise if any
            self._conn.execute(
                """
                INSERT INTO judgments (id, contribution_id, decision, judged_by, notes)
                VALUES (?, ?, ?, ?, ?)
                """,
                (judgment_id, contribution_id, decision, judged_by, notes),
            )
            if raise_contribution is not None:
                raised_contribution_id = self._insert_contribution(
                    scope_id=raise_contribution.scope_id,
                    content=raise_contribution.content,
                    proposed_classification="context",
                    subject=raise_contribution.subject,
                    supersedes=None,
                    contributor=raise_contribution.contributor,
                    acted_on=raise_contribution.acted_on,
                    raised_from=raise_contribution.raised_from,
                )
            if raise_operator_evidence is not None:
                self._insert_operator_evidence(
                    operator_item_id=raise_operator_evidence.operator_item_id,
                    raised_from=raise_operator_evidence.raised_from,
                    reporter=raise_operator_evidence.reporter,
                    content=raise_operator_evidence.content,
                )
        judgment = self._fetch_judgment(judgment_id)
        raised = (
            self._fetch_contribution(raised_contribution_id)
            if raised_contribution_id is not None
            else None
        )
        return judgment, raised

    def stamp_summary_version(self, contribution_ids: Sequence[str], *, version: int) -> None:
        """Record on each judgment row the summary version its amendment wrote.

        Called once per amendment, after the summary write, with every
        contribution the amendment accepted — one id on the single path, the
        batch's accepted members on the batch path (ADR 0011 D3), so a batch's
        rows share one value. Declines are never stamped: they wrote nothing.
        """
        if not contribution_ids:
            return
        placeholders = ", ".join("?" for _ in contribution_ids)
        self._conn.execute(
            f"UPDATE judgments SET summary_version = ? WHERE contribution_id IN ({placeholders})",
            (version, *contribution_ids),
        )
        self._conn.commit()

    def list_judgments(self, *, scope_id: str) -> list[Judgment]:
        """Return all judgments for contributions belonging to *scope_id*.

        Joins ``judgments`` against ``contributions`` to filter by scope.
        Results are ordered by ``judgments.created_at`` ascending.

        Args:
            scope_id: The scope whose contribution judgments to retrieve.

        Returns:
            Ordered list of :class:`Judgment` objects.
        """
        rows = self._conn.execute(
            f"""
            SELECT j.id, j.contribution_id, j.decision, j.judged_by, j.notes, j.created_at,
                   j.summary_version, {_DISPOSITION.format("j.")}
            FROM judgments j
            JOIN contributions c ON j.contribution_id = c.id
            WHERE c.scope_id = ?
            ORDER BY j.created_at ASC
            """,
            (scope_id,),
        ).fetchall()
        return [Judgment(**dict(row)) for row in rows]

    def get_judgment(self, contribution_id: str) -> Judgment | None:
        """Return the judgment for *contribution_id*, or ``None`` if unjudged.

        There is at most one judgment per contribution (UNIQUE constraint), so
        this is the idempotency check re-judge keys off (issue #57): a
        contribution that already carries a verdict is never re-judged.
        """
        row = self._conn.execute(
            f"""
            SELECT id, contribution_id, decision, judged_by, notes, created_at, summary_version,
                   {_DISPOSITION.format("")}
            FROM judgments WHERE contribution_id = ?
            """,
            (contribution_id,),
        ).fetchone()
        if row is None:
            return None
        return Judgment(**dict(row))

    def _fetch_judgment(self, judgment_id: str) -> Judgment:
        row = self._conn.execute(
            f"""
            SELECT id, contribution_id, decision, judged_by, notes, created_at, summary_version,
                   {_DISPOSITION.format("")}
            FROM judgments WHERE id = ?
            """,
            (judgment_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Judgment not found: {judgment_id!r}")
        return Judgment(**dict(row))

    # ------------------------------------------------------------------
    # Judgment attempts (failed-judgment events — issue #57)
    # ------------------------------------------------------------------

    def record_judgment_attempt(
        self,
        *,
        contribution_id: str,
        error_class: str,
        message: str | None = None,
        outcome: Literal["judge_failed"] | None = None,
    ) -> JudgmentAttempt:
        """Record a failed scope-manager judgment as an event on the contribution.

        This is an event, never a verdict (issue #57): the ``judgment_attempts``
        table has no decision column, so a failure can never be mistaken for a
        ``decline``.  Append-only — a contribution may accumulate several
        attempts across re-judge retries.

        Args:
            contribution_id: The contribution whose judgment failed.
            error_class:     The failing exception's class name (e.g.
                             ``'AuthenticationError'``, ``'ValueError'``).
            message:         Optional free-text detail (the exception message).
            outcome:         :data:`JUDGE_FAILED` to mark this attempt as the
                             end of the judge run (issue #118) — mechanical, no
                             judge involved.  ``None`` (the default) records the
                             attempt without claiming the run ended.

        Returns:
            The newly recorded :class:`JudgmentAttempt`.

        Raises:
            sqlite3.IntegrityError: If *contribution_id* does not exist (FK), or
                *outcome* is neither ``None`` nor :data:`JUDGE_FAILED` (CHECK).
        """
        attempt_id = _new_judgment_attempt_id()
        self._conn.execute(
            """
            INSERT INTO judgment_attempts (id, contribution_id, error_class, message, outcome)
            VALUES (?, ?, ?, ?, ?)
            """,
            (attempt_id, contribution_id, error_class, message, outcome),
        )
        self._conn.commit()
        row = self._conn.execute(
            """
            SELECT id, contribution_id, error_class, message, attempted_at, outcome
            FROM judgment_attempts WHERE id = ?
            """,
            (attempt_id,),
        ).fetchone()
        return JudgmentAttempt(**dict(row))

    def list_judgment_attempts(self, *, scope_id: str) -> list[JudgmentAttempt]:
        """Return all judgment-attempt events for contributions in *scope_id*.

        Joins ``judgment_attempts`` against ``contributions`` to filter by
        scope, ordered by ``attempted_at`` ascending — the forensic view of
        which contributions failed judgment and how many times (issue #57).
        """
        rows = self._conn.execute(
            """
            SELECT a.id, a.contribution_id, a.error_class, a.message,
                   a.attempted_at, a.outcome
            FROM judgment_attempts a
            JOIN contributions c ON a.contribution_id = c.id
            WHERE c.scope_id = ?
            ORDER BY a.attempted_at ASC
            """,
            (scope_id,),
        ).fetchall()
        return [JudgmentAttempt(**dict(row)) for row in rows]

    # ------------------------------------------------------------------
    # Contribution states (the derived read surface — issue #118)
    # ------------------------------------------------------------------

    def list_contribution_states(self, *, scope_id: str) -> list[ContributionState]:
        """Return each contribution's judgment state for *scope_id*, oldest first.

        The library answer to issue #118: hosts rendering a record (the CLI's
        ``strata record``, the Console's record and activity surfaces) need to
        tell "the judge errored on this" apart from "no verdict yet", and
        deriving that from three parallel lists is a join every host would
        otherwise reinvent — and get subtly different.

        Reads only; the record is untouched.  See :class:`ContributionState` for
        what each state means.
        """
        contributions = self.list_contributions(scope_id=scope_id)
        judgments = {j.contribution_id: j for j in self.list_judgments(scope_id=scope_id)}
        attempts_by_contribution: dict[str, list[JudgmentAttempt]] = {}
        for attempt in self.list_judgment_attempts(scope_id=scope_id):
            attempts_by_contribution.setdefault(attempt.contribution_id, []).append(attempt)

        dismissed = self.dismissed_notes([c.id for c in contributions])
        return [
            _derive_contribution_state(
                contribution.id,
                judgments.get(contribution.id),
                attempts_by_contribution.get(contribution.id, []),
                subject=contribution.subject,
                dismissed_reason=dismissed.get(contribution.id),
            )
            for contribution in contributions
        ]

    def page_record(
        self,
        *,
        scope_id: str,
        limit: int = RECORD_PAGE_SIZE,
        before_id: str | None = None,
        only_ids: Collection[str] | None = None,
    ) -> RecordPage:
        """Return one page of *scope_id*'s record, newest first (issue #130).

        The bounded counterpart to the four whole-record reads
        (:meth:`list_contributions`, :meth:`list_judgments`,
        :meth:`list_judgment_attempts`, :meth:`list_contribution_states`),
        which a host otherwise has to call in full and zip itself.  The record
        only ever grows, so on a long-lived scope those reads return the entire
        log every time — the cost this page exists to bound.  The whole record
        stays reachable by paging until ``next_before_id`` is ``None``; nothing
        is hidden, only chunked.

        Retrieval and presentation are both newest-first: the reader of a
        forensic record almost always wants what just happened, and the first
        page with no cursor is exactly that.  (This is where the page differs
        from :meth:`list_recent_contributions`, which retrieves newest-first
        but flips to oldest-first because a *digest* renders that way.)

        Ordering is ``created_at DESC, rowid DESC``, and paging walks it by
        cursor rather than by offset — see :class:`RecordPage` for why an
        offset is unsafe at the growing end of an append-only log.  The cursor
        resolves *before_id* to that row's ``(created_at, rowid)`` and returns
        rows strictly older than it, so same-second ties are decided by
        ``rowid`` instead of being straddled.

        Args:
            scope_id:  The scope whose record to page.
            limit:     Page size.  Defaults to :data:`RECORD_PAGE_SIZE`;
                       deployments pass ``settings.record_page_size``.
            before_id: Cursor — return contributions strictly older than this
                       one.  ``None`` (the default) starts at the newest.
                       Pass the previous page's ``next_before_id``.
            only_ids:  When given, page only the contributions with these ids (a
                       filtered read, 1.25 A1); ``total`` then counts them, not
                       the whole record.  ``None`` (the default) pages the whole
                       record, as before.

        Returns:
            One :class:`RecordPage`.  A cursor on the record's oldest row is
            not an error: it yields an empty page with ``next_before_id``
            ``None``.

        Raises:
            ValueError: If *limit* is below 1, or *before_id* is not a
                contribution in this scope's record — a stale or foreign
                cursor is told so rather than silently paging from the top.
        """
        if limit < 1:
            raise ValueError(f"limit must be >= 1, got {limit!r}")

        restrict = ""
        restrict_params: list[object] = []
        if only_ids is not None:
            restrict = " AND id IN (SELECT value FROM json_each(?))"
            restrict_params = [json.dumps(sorted(set(only_ids)))]

        total = self._conn.execute(
            "SELECT COUNT(*) FROM contributions WHERE scope_id = ?" + restrict,
            (scope_id, *restrict_params),
        ).fetchone()[0]

        base = (
            """
            SELECT id, scope_id, content, proposed_classification,
                   subject, supersedes, acted_on, acted_on_operator_item, raised_from,
                   adopted_from,
                   ends, fulfils, received_via,
                   contributor_scope_id, contributor_skill,
                   contributor_session_id, contributor_ts,
                   created_at
            FROM contributions
            WHERE scope_id = ?
        """
            + restrict
        )
        params: list[object] = [scope_id, *restrict_params]
        if before_id is not None:
            anchor = self._conn.execute(
                "SELECT created_at, rowid FROM contributions WHERE id = ? AND scope_id = ?",
                (before_id, scope_id),
            ).fetchone()
            if anchor is None:
                raise ValueError(f"before_id is not a contribution in {scope_id!r}: {before_id!r}")
            base += " AND (created_at < ? OR (created_at = ? AND rowid < ?))"
            params.extend([anchor["created_at"], anchor["created_at"], anchor["rowid"]])
        # One row beyond the page: its presence is what distinguishes "more to
        # come" from "exhausted", without a second count against the cursor.
        base += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        params.append(limit + 1)

        rows = self._conn.execute(base, params).fetchall()
        has_more = len(rows) > limit
        contributions = [self._with_ids(_contribution_from_row(row)) for row in rows[:limit]]

        contribution_ids = [c.id for c in contributions]
        judgments = self._judgments_for(contribution_ids)
        judgment_attempts = self._judgment_attempts_for(contribution_ids)
        judgment_by_contribution = {j.contribution_id: j for j in judgments}
        attempts_by_contribution: dict[str, list[JudgmentAttempt]] = {}
        for attempt in judgment_attempts:
            attempts_by_contribution.setdefault(attempt.contribution_id, []).append(attempt)

        dismissed = self.dismissed_notes([c.id for c in contributions])
        return RecordPage(
            contributions=contributions,
            judgments=judgments,
            judgment_attempts=judgment_attempts,
            contribution_states=[
                _derive_contribution_state(
                    c.id,
                    judgment_by_contribution.get(c.id),
                    attempts_by_contribution.get(c.id, []),
                    subject=c.subject,
                    dismissed_reason=dismissed.get(c.id),
                )
                for c in contributions
            ],
            limit=limit,
            total=total,
            next_before_id=contributions[-1].id if has_more else None,
        )

    def page_declines(
        self,
        *,
        scope_id: str,
        limit: int = RECORD_PAGE_SIZE,
        before_id: str | None = None,
    ) -> DeclinePage:
        """Return one page of *scope_id*'s declined contributions, newest first.

        UI-only read: nothing in the contribute/judge engine flow calls this
        (constraint G1) — it exists so the Console's "turned down" proof
        surface can show every refused contribution with the judge's stated
        reason, without a host reconstructing the join itself.

        Cursor semantics are identical to :meth:`page_record`: ordering is
        ``contributions.created_at DESC, contributions.rowid DESC``, and
        *before_id* resolves to that row's ``(created_at, rowid)`` anchor,
        returning rows strictly older than it — see :class:`RecordPage` for
        why an offset would be unsafe here too.

        Args:
            scope_id:  The scope whose declines to page.
            limit:     Page size.  Defaults to :data:`RECORD_PAGE_SIZE`.
            before_id: Cursor — return declines strictly older than this
                       contribution.  ``None`` starts at the newest.

        Returns:
            One :class:`DeclinePage`.

        Raises:
            ValueError: If *limit* is below 1, or *before_id* is not a
                declined contribution in this scope.
        """
        if limit < 1:
            raise ValueError(f"limit must be >= 1, got {limit!r}")

        total = self._conn.execute(
            """
            SELECT COUNT(*)
            FROM contributions c
            JOIN judgments j ON j.contribution_id = c.id
            WHERE c.scope_id = ? AND j.decision = 'decline'
            """,
            (scope_id,),
        ).fetchone()[0]

        base = """
            SELECT c.id, c.scope_id, c.content, c.proposed_classification,
                   c.subject, c.supersedes, c.acted_on, c.acted_on_operator_item, c.raised_from,
                   c.adopted_from,
                   c.ends, c.fulfils, c.received_via,
                   c.contributor_scope_id, c.contributor_skill,
                   c.contributor_session_id, c.contributor_ts,
                   c.created_at,
                   j.id AS judgment_id, j.decision, j.judged_by, j.notes,
                   j.created_at AS judged_at
            FROM contributions c
            JOIN judgments j ON j.contribution_id = c.id
            WHERE c.scope_id = ? AND j.decision = 'decline'
        """
        params: list[object] = [scope_id]
        if before_id is not None:
            anchor = self._conn.execute(
                """
                SELECT c.created_at, c.rowid
                FROM contributions c
                JOIN judgments j ON j.contribution_id = c.id
                WHERE c.id = ? AND c.scope_id = ? AND j.decision = 'decline'
                """,
                (before_id, scope_id),
            ).fetchone()
            if anchor is None:
                raise ValueError(
                    f"before_id is not a declined contribution in {scope_id!r}: {before_id!r}"
                )
            base += " AND (c.created_at < ? OR (c.created_at = ? AND c.rowid < ?))"
            params.extend([anchor["created_at"], anchor["created_at"], anchor["rowid"]])
        base += " ORDER BY c.created_at DESC, c.rowid DESC LIMIT ?"
        params.append(limit + 1)

        rows = self._conn.execute(base, params).fetchall()
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        declines = [_declined_entry_from_row(row) for row in page_rows]

        return DeclinePage(
            declines=declines,
            limit=limit,
            total=total,
            next_before_id=declines[-1].contribution.id if has_more else None,
        )

    def get_record_entry(self, contribution_id: str) -> RecordEntry | None:
        """Return the record's whole entry for *contribution_id*, or ``None`` if absent.

        The by-id read of the record (issue #130): one contribution with its
        state, its verdict, and its judgment-attempt events.  Answers "what
        happened to the contribution I submitted?" without paging the scope's
        record looking for it — the read a contributor makes after a submission
        whose outcome it never saw.

        ``None`` for an unknown id, matching :meth:`get_contribution` and
        :meth:`get_judgment`: a caller-supplied id may legitimately not exist.
        """
        contribution = self.get_contribution(contribution_id)
        if contribution is None:
            return None
        judgment = self.get_judgment(contribution_id)
        judgment_attempts = self._judgment_attempts_for([contribution_id])
        return RecordEntry(
            contribution=contribution,
            state=_derive_contribution_state(
                contribution_id,
                judgment,
                judgment_attempts,
                subject=contribution.subject,
                dismissed_reason=self.dismissed_notes([contribution_id]).get(contribution_id),
            ),
            judgment=judgment,
            judgment_attempts=judgment_attempts,
        )

    def list_outcomes(self, *, acted_on: str) -> list[Contribution]:
        """Return every contribution reporting an outcome for *acted_on*, oldest first.

        ADR 0017 P2: the raw candidates for one item's standing evidence, across every
        scope (an outcome need not share the item's own scope — P1 requires only that
        its reporter could READ the item at write time). Each candidate is filtered and
        classified by :func:`standing_evidence`; this is the unfiltered read.
        """
        rows = self._conn.execute(
            """
            SELECT id, scope_id, content, proposed_classification,
                   subject, supersedes, acted_on, acted_on_operator_item, raised_from,
                   adopted_from,
                   ends, fulfils, received_via,
                   contributor_scope_id, contributor_skill,
                   contributor_session_id, contributor_ts,
                   created_at
            FROM contributions
            WHERE acted_on = ?
            ORDER BY created_at ASC, rowid ASC
            """,
            (acted_on,),
        ).fetchall()
        return [self._with_ids(_contribution_from_row(row)) for row in rows]

    def weaker_note_ids(self, scope_id: str) -> set[str]:
        """The notes of *scope_id* stored as context because they were weaker than an inherited
        rule (#321). Such a note replaced nothing, whatever its ``supersedes`` says."""
        rows = self._conn.execute(
            "SELECT j.contribution_id FROM judgments j JOIN contributions c "
            "ON c.id = j.contribution_id WHERE c.scope_id = ? AND j.weaker_than IS NOT NULL",
            (scope_id,),
        ).fetchall()
        return {row[0] for row in rows}

    def is_superseded(self, contribution_id: str) -> bool:
        """Return whether some ACCEPTED contribution names *contribution_id* as its
        ``supersedes`` — the one existing, general mechanism by which a contribution
        (directive or context) is replaced (ADR 0011; see
        :func:`strata.scope_manager._superseded_claim_contents`'s docstring for the
        context half). A ``supersedes`` reference on a contribution that was itself
        DECLINED never took effect, so it does not count.
        """
        row = self._conn.execute(
            """
            SELECT 1
            FROM contributions c
            JOIN judgments j ON j.contribution_id = c.id
            WHERE (c.supersedes = ? OR EXISTS (SELECT 1 FROM contribution_supersedes x
              WHERE x.contribution_id = c.id AND x.superseded_id = ?)) AND j.decision IN (?, ?)
              AND (j.disposition IS NULL OR j.disposition = 'approved')
              AND j.weaker_than IS NULL  -- a note found weaker replaced nothing
            LIMIT 1
            """,
            (contribution_id, contribution_id, *ACCEPTED_DECISIONS),
        ).fetchone()
        return row is not None

    def claim_event_for(self, contribution_id: str) -> ChangeEvent | None:
        """The ``claim_corrected``/``claim_superseded`` event this contribution minted
        as its source, or ``None`` (ADR 0017 P3). At most one exists per outcome —
        ``record_judgment``'s ``claim_event`` writes it once, atomically with the
        judgment, and a contribution is judged exactly once.
        """
        row = self._conn.execute(
            """
            SELECT id, change_id, contribution_id, scope_id, source_scope_id, item_id, kind,
                   before, after, hop, processed_at, created_at, self_notice, shown_at
            FROM change_events
            WHERE contribution_id = ? AND kind IN ('claim_corrected', 'claim_superseded')
            LIMIT 1
            """,
            (contribution_id,),
        ).fetchone()
        return ChangeEvent(**dict(row)) if row is not None else None

    def _judgments_for(self, contribution_ids: list[str]) -> list[Judgment]:
        """Return the judgments on *contribution_ids*, oldest verdict first."""
        if not contribution_ids:
            return []
        placeholders = ", ".join("?" for _ in contribution_ids)
        rows = self._conn.execute(
            f"""
            SELECT id, contribution_id, decision, judged_by, notes, created_at, summary_version,
                   {_DISPOSITION.format("")}
            FROM judgments
            WHERE contribution_id IN ({placeholders})
            ORDER BY created_at ASC, rowid ASC
            """,
            contribution_ids,
        ).fetchall()
        return [Judgment(**dict(row)) for row in rows]

    def _judgment_attempts_for(self, contribution_ids: list[str]) -> list[JudgmentAttempt]:
        """Return the judgment-attempt events on *contribution_ids*, oldest first."""
        if not contribution_ids:
            return []
        placeholders = ", ".join("?" for _ in contribution_ids)
        rows = self._conn.execute(
            f"""
            SELECT id, contribution_id, error_class, message, attempted_at, outcome
            FROM judgment_attempts
            WHERE contribution_id IN ({placeholders})
            ORDER BY attempted_at ASC, rowid ASC
            """,
            contribution_ids,
        ).fetchall()
        return [JudgmentAttempt(**dict(row)) for row in rows]

    def record_attention_act(
        self,
        *,
        action: str,
        kind: str,
        scope_id: str | None,
        ids: Sequence[str],
        actor: str,
        reason: str | None,
    ) -> None:
        """One act from the Needs-you list (#290)."""
        with self._conn:
            self._conn.execute(
                "INSERT INTO attention_acts (action, kind, scope_id, ids_json, actor, reason, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, datetime('now'))",
                (action, kind, scope_id, json.dumps(list(ids)), actor, reason),
            )

    def list_attention_acts(self, item_id: str | None = None) -> list[dict]:
        """The acts from the Needs-you list, oldest first: all, or those that concern *item_id*."""
        rows = self._conn.execute("SELECT * FROM attention_acts ORDER BY id").fetchall()
        found = []
        for row in rows:
            ids = json.loads(row["ids_json"])
            if item_id is None or item_id in ids:
                found.append(
                    {
                        **{k: row[k] for k in ("action", "kind", "scope_id", "actor", "reason")},
                        "ids": ids,
                        "at": row["created_at"],
                    }
                )
        return found

    def dismissed_notes(self, contribution_ids: Collection[str]) -> dict[str, str]:
        """``{id: reason}`` of those of *contribution_ids* that were dismissed unjudged (#280)."""
        wanted = set(contribution_ids)
        rows = self._conn.execute("SELECT contribution_id, reason FROM note_dismissals")
        return {r["contribution_id"]: r["reason"] for r in rows if r["contribution_id"] in wanted}

    def list_note_dismissals(self) -> list[dict[str, Any]]:
        """Every note closed unjudged (#280): its id, why, by whom (``None`` for the operator)
        and when."""
        rows = self._conn.execute(
            "SELECT contribution_id, reason, dismissed_by_scope, dismissed_at FROM note_dismissals"
        )
        return [dict(row) for row in rows]

    def recorded_scope_ids(self) -> list[str]:
        """The scopes that were ever sent something, also those no longer in the fleet."""
        rows = self._conn.execute("SELECT DISTINCT scope_id FROM contributions ORDER BY scope_id")
        return [row[0] for row in rows]

    def dismiss_note(
        self,
        contribution_id: str,
        reason: str,
        *,
        by_scope: str | None,
        by_session: str | None,
    ) -> bool:
        """Close an unjudged note. ``False`` when it has a verdict or is already dismissed."""
        with self._conn:
            done = self._conn.execute(
                "INSERT OR IGNORE INTO note_dismissals "
                "SELECT ?, ?, ?, ?, datetime('now') "
                "WHERE NOT EXISTS (SELECT 1 FROM judgments WHERE contribution_id = ?)",
                (contribution_id, reason, by_scope, by_session, contribution_id),
            ).rowcount
        return done == 1

    def list_recent_contributions(
        self,
        *,
        scope_id: str,
        limit: int,
    ) -> list[RecentContribution]:
        """Return the newest *limit* contributions of *scope_id* with their state.

        The windowed read ADR 0011 D2's recency digest needs: no existing read
        carries a contribution's judgment notes and its state together.
        :meth:`list_contributions` has the window but no verdict;
        :meth:`list_contribution_states` has the state but neither the notes nor
        a window — it joins the scope's WHOLE record, which is the cost this
        window exists to avoid.

        Retrieval is newest-first (the same ``ORDER BY ... DESC LIMIT``
        recency window :meth:`list_contributions` uses, for the same reason:
        ascending order plus a limit would pin the manager to a permanently
        stale slice), and the result is returned **oldest-first** — the order
        the digest renders in.

        Args:
            scope_id: The scope whose record to window.
            limit:    How many of the newest contributions to return.

        Returns:
            Oldest-first list of :class:`RecentContribution` rows.
        """
        rows = self._conn.execute(
            f"""
            SELECT c.id, c.scope_id, c.content, c.proposed_classification,
                   c.subject, c.supersedes, c.acted_on, c.acted_on_operator_item, c.raised_from,
                   c.adopted_from,
                   c.ends, c.fulfils, c.received_via,
                   c.contributor_scope_id, c.contributor_skill,
                   c.contributor_session_id, c.contributor_ts,
                   c.created_at,
                   j.decision AS decision, j.notes AS judgment_notes,
                   {_DISPOSITION.format("j.")},
                   (SELECT COUNT(*) FROM judgment_attempts a
                     WHERE a.contribution_id = c.id AND a.outcome = ?) AS failed_marks
            FROM contributions c
            LEFT JOIN judgments j ON j.contribution_id = c.id
            WHERE c.scope_id = ? AND NOT EXISTS
                  (SELECT 1 FROM note_dismissals d WHERE d.contribution_id = c.id)
            ORDER BY c.created_at DESC, c.rowid DESC
            LIMIT ?
            """,
            (JUDGE_FAILED, scope_id, limit),
        ).fetchall()
        return [
            replace(recent, contribution=self._with_ids(recent.contribution))
            for recent in (_recent_contribution_from_row(row) for row in reversed(rows))
        ]

    def get_latest_accepted_contribution(self, *, scope_id: str) -> Contribution | None:
        """Return *scope_id*'s newest accepted contribution, or ``None`` if it has none.

        "Accepted" is the verdict accepting the contribution as a directive or
        as context; a ``decline`` is not one, and neither is an unjudged or
        judge-failed contribution (no verdict at all).  The freshness metric
        (:mod:`strata.session_state`) asks this to date a scope's last update —
        one row, so it must not cost a whole-record read: the record only ever
        grows, and zipping every contribution against every judgment in Python
        to find one row is the cost this query exists to bound.

        Ordering is ``created_at DESC, rowid DESC`` — the record's total order
        (see :meth:`page_record`), so a same-second tie resolves to the row
        appended last rather than to an arbitrary one.

        Args:
            scope_id: The scope whose record to search.

        Returns:
            The newest accepted :class:`Contribution`, or ``None``.
        """
        decisions = tuple(ACCEPTED_DECISIONS)
        placeholders = ", ".join("?" for _ in decisions)
        row = self._conn.execute(
            f"""
            SELECT c.id, c.scope_id, c.content, c.proposed_classification,
                   c.subject, c.supersedes, c.acted_on, c.acted_on_operator_item, c.raised_from,
                   c.adopted_from,
                   c.ends, c.fulfils, c.received_via,
                   c.contributor_scope_id, c.contributor_skill,
                   c.contributor_session_id, c.contributor_ts,
                   c.created_at
            FROM contributions c
            JOIN judgments j ON j.contribution_id = c.id
            WHERE c.scope_id = ? AND (
              (j.decision IN ({placeholders})
               AND (j.disposition IS NULL OR j.disposition = 'approved'))
              OR ('accept_as_context' IN ({placeholders})
                  AND j.disposition = 'rejected' AND j.weaker_than IS NOT NULL))
            ORDER BY c.created_at DESC, c.rowid DESC
            LIMIT 1
            """,
            (scope_id, *decisions, *decisions),
        ).fetchone()
        if row is None:
            return None
        return self._with_ids(_contribution_from_row(row))

    # ------------------------------------------------------------------
    # Operator acts (the operator's own record — ADR 0008 D1)
    # ------------------------------------------------------------------

    def append_operator_act(
        self,
        *,
        act: Literal["publish", "supersede", "retire"],
        target_scope_id: str,
        kind: Literal["directive", "context"] | None,
        content: str | None,
        subject: str | None = None,
        supersedes: str | None = None,
        retires: str | None = None,
    ) -> OperatorAct:
        """Append one operator-stratum act to the operator's own record.

        This is the append-only log of everything the operator does ON the
        operator stratum (ADR 0008 D1) — never judged, never mixed into any
        scope's own record. ``kind``/``content`` must both be ``None`` for
        ``act == "retire"`` (no new memory enters on a retire) and both
        non-``None`` otherwise.

        Args:
            act:             ``'publish'``, ``'supersede'``, or ``'retire'``.
            target_scope_id: The attachment scope — the operator layer's
                             reach point, per ADR 0008 D2.
            kind:            ``'directive'`` or ``'context'``; ``None`` only
                             for ``act == 'retire'``.
            content:         Verbatim operator memory text; ``None`` only for
                             ``act == 'retire'``.
            subject:         Optional short subject line.
            supersedes:      For ``act == 'supersede'``: the ``op_`` id of the
                             operator item being replaced.
            retires:         For ``act == 'retire'``: the ``op_`` id of the
                             operator item being removed.

        Returns:
            The newly appended :class:`OperatorAct`.

        Raises:
            sqlite3.IntegrityError: If *supersedes* or *retires* references a
                non-existent operator act.
        """
        act_id = _new_operator_act_id()
        self._conn.execute(
            """
            INSERT INTO operator_acts (
                id, act, target_scope_id, kind, content, subject, supersedes, retires
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (act_id, act, target_scope_id, kind, content, collapse(subject), supersedes, retires),
        )
        self._conn.commit()
        return self._fetch_operator_act(act_id)

    def list_operator_acts(self, *, target_scope_id: str | None = None) -> list[OperatorAct]:
        """Return operator acts ordered by ``created_at`` ascending.

        Args:
            target_scope_id: When given, filter to acts attached at this
                scope only. ``None`` returns the operator's entire record
                (ADR 0008 D5 — the operator reads everything).
        """
        if target_scope_id is not None:
            rows = self._conn.execute(
                """
                SELECT id, act, target_scope_id, kind, content, subject,
                       supersedes, retires, created_at
                FROM operator_acts
                WHERE target_scope_id = ?
                ORDER BY created_at ASC, rowid ASC
                """,
                (target_scope_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT id, act, target_scope_id, kind, content, subject,
                       supersedes, retires, created_at
                FROM operator_acts
                ORDER BY created_at ASC, rowid ASC
                """
            ).fetchall()
        return [OperatorAct(**dict(row)) for row in rows]

    def _fetch_operator_act(self, act_id: str) -> OperatorAct:
        row = self._conn.execute(
            """
            SELECT id, act, target_scope_id, kind, content, subject,
                   supersedes, retires, created_at
            FROM operator_acts WHERE id = ?
            """,
            (act_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Operator act not found: {act_id!r}")
        return OperatorAct(**dict(row))

    def get_operator_act(self, act_id: str) -> OperatorAct | None:
        """Return the operator act *act_id*, or ``None`` if it doesn't exist.

        Public read (ADR 0017 P5) — unlike :meth:`_fetch_operator_act`, which only
        ever looks up an id it just inserted, this is used at the write boundary
        (:func:`strata.app.validate_acted_on`) for an id an AGENT supplied, which may
        legitimately not exist.
        """
        row = self._conn.execute(
            """
            SELECT id, act, target_scope_id, kind, content, subject,
                   supersedes, retires, created_at
            FROM operator_acts WHERE id = ?
            """,
            (act_id,),
        ).fetchone()
        return OperatorAct(**dict(row)) if row is not None else None

    def is_operator_act_live(self, act_id: str) -> bool:
        """Is *act_id* still the CURRENT operator item — never superseded or retired,
        and not itself a ``retire`` act (ADR 0017 P5)?

        A pure record check, no file I/O: nothing else's ``supersedes``/``retires``
        names *act_id*. Mirrors :meth:`is_superseded`'s own shape for contributions —
        an outcome may only report acting on the item that currently stands, exactly
        as :func:`strata.app.validate_acted_on` already requires for a contribution
        target (an accepted, not-since-superseded judgment).
        """
        row = self._conn.execute("SELECT act FROM operator_acts WHERE id = ?", (act_id,)).fetchone()
        if row is None or row["act"] == "retire":
            return False
        superseded_or_retired = self._conn.execute(
            "SELECT 1 FROM operator_acts WHERE supersedes = ? OR retires = ? LIMIT 1",
            (act_id, act_id),
        ).fetchone()
        return superseded_or_retired is None

    # ------------------------------------------------------------------
    # Fleet structure acts (#247) — authority acts, not operator memory.
    # Written beside append_operator_act; never a live directive.
    # ------------------------------------------------------------------

    def insert_fleet_change_proposal(
        self,
        *,
        change_type: str,
        payload: dict,
        proposer_position: str,
        owner_scope_id: str | None,
        widens_proposer_reach: bool,
        changes_proposer_binding: bool,
        status: Literal["pending", "applied", "rejected"] = "pending",
    ) -> FleetChangeProposal:
        """Insert one fleet-change proposal and commit."""
        proposal_id = _new_fleet_proposal_id()
        self._conn.execute(
            """
            INSERT INTO fleet_change_proposals (
                id, change_type, payload, proposer_position, owner_scope_id,
                widens_proposer_reach, changes_proposer_binding, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                proposal_id,
                change_type,
                json.dumps(payload, sort_keys=True),
                proposer_position,
                owner_scope_id,
                int(widens_proposer_reach),
                int(changes_proposer_binding),
                status,
            ),
        )
        self._conn.commit()
        return self.get_fleet_change_proposal(proposal_id)

    def get_fleet_change_proposal(self, proposal_id: str) -> FleetChangeProposal:
        """Return the proposal *proposal_id*.

        Raises:
            KeyError: No such proposal.
        """
        row = self._conn.execute(
            """
            SELECT id, change_type, payload, proposer_position, owner_scope_id,
                   widens_proposer_reach, changes_proposer_binding, status,
                   created_at, resolved_at, resolved_by
            FROM fleet_change_proposals WHERE id = ?
            """,
            (proposal_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Fleet change proposal not found: {proposal_id!r}")
        return _fleet_proposal_from_row(row)

    def list_fleet_change_proposals(
        self, *, status: Literal["pending", "applied", "rejected"] | None = "pending"
    ) -> list[FleetChangeProposal]:
        """Return proposals ordered by ``created_at`` ascending."""
        if status is None:
            rows = self._conn.execute(
                """
                SELECT id, change_type, payload, proposer_position, owner_scope_id,
                       widens_proposer_reach, changes_proposer_binding, status,
                       created_at, resolved_at, resolved_by
                FROM fleet_change_proposals
                ORDER BY created_at ASC, rowid ASC
                """
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT id, change_type, payload, proposer_position, owner_scope_id,
                       widens_proposer_reach, changes_proposer_binding, status,
                       created_at, resolved_at, resolved_by
                FROM fleet_change_proposals
                WHERE status = ?
                ORDER BY created_at ASC, rowid ASC
                """,
                (status,),
            ).fetchall()
        return [_fleet_proposal_from_row(row) for row in rows]

    def claim_fleet_change_proposal(self, proposal_id: str, *, resolved_by: str) -> bool:
        """Mark a pending proposal applied. False when it was not pending."""
        cur = self._conn.execute(
            """
            UPDATE fleet_change_proposals
            SET status = 'applied', resolved_by = ?, resolved_at = datetime('now')
            WHERE id = ? AND status = 'pending'
            """,
            (resolved_by, proposal_id),
        )
        self._conn.commit()
        return cur.rowcount == 1

    def reject_fleet_change_proposal(self, proposal_id: str, *, resolved_by: str) -> bool:
        """Mark a pending proposal rejected. False when it was not pending."""
        cur = self._conn.execute(
            """
            UPDATE fleet_change_proposals
            SET status = 'rejected', resolved_by = ?, resolved_at = datetime('now')
            WHERE id = ? AND status = 'pending'
            """,
            (resolved_by, proposal_id),
        )
        self._conn.commit()
        return cur.rowcount == 1

    def reopen_fleet_change_proposal(self, proposal_id: str) -> None:
        """Put a proposal back to pending after an apply failed mid-way."""
        self._conn.execute(
            """
            UPDATE fleet_change_proposals
            SET status = 'pending', resolved_by = NULL, resolved_at = NULL
            WHERE id = ?
            """,
            (proposal_id,),
        )
        self._conn.commit()

    def append_skill_edit(
        self,
        *,
        skill: str,
        action: str,
        reason: str,
        backup_path: str | None,
        before_hash: str | None,
        after_hash: str,
    ) -> None:
        """Record one saved skill file (``skill_edits``, migration 0052)."""
        with self._conn:
            self._conn.execute(
                "INSERT INTO skill_edits (skill, action, reason, backup_path, before_hash, "
                "after_hash) VALUES (?, ?, ?, ?, ?, ?)",
                (skill, action, reason, backup_path, before_hash, after_hash),
            )

    def list_skill_edits(self) -> list[dict[str, Any]]:
        """The saved skill files, oldest first."""
        rows = self._conn.execute("SELECT * FROM skill_edits ORDER BY id").fetchall()
        return [dict(row) for row in rows]

    def append_fleet_structure_act(
        self,
        *,
        change_type: str,
        proposer_position: str,
        approver_position: str,
        widens_proposer_reach: bool,
        changes_proposer_binding: bool,
        owner_scope_id: str | None,
        before_topology: dict,
        after_topology: dict,
        proposal_id: str | None = None,
        details: dict | None = None,
    ) -> FleetStructureAct:
        """Append the one operator-act record for an applied fleet change.

        Not an ``operator_acts`` row: that table is operator memory. This
        record is the structure-act sibling, written by
        :func:`strata.operator.record_fleet_structure_act`. A ``reparent``
        snapshot also carries ``chain`` (ancestors, root-first) and
        ``descendants`` (chain subtree ids) on the moved scope.
        """
        act_id = _new_fleet_structure_act_id()
        self._conn.execute(
            """
            INSERT INTO fleet_structure_acts (
                id, proposal_id, change_type, proposer_position, approver_position,
                widens_proposer_reach, changes_proposer_binding, owner_scope_id,
                before_topology, after_topology, details_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                act_id,
                proposal_id,
                change_type,
                proposer_position,
                approver_position,
                int(widens_proposer_reach),
                int(changes_proposer_binding),
                owner_scope_id,
                json.dumps(before_topology, sort_keys=True),
                json.dumps(after_topology, sort_keys=True),
                None if details is None else json.dumps(details, sort_keys=True),
            ),
        )
        self._conn.commit()
        return self.get_fleet_structure_act(act_id)

    def get_fleet_structure_act(self, act_id: str) -> FleetStructureAct:
        """Return the structure act *act_id*.

        Raises:
            KeyError: No such act.
        """
        row = self._conn.execute(
            """
            SELECT id, proposal_id, change_type, proposer_position, approver_position,
                   widens_proposer_reach, changes_proposer_binding, owner_scope_id,
                   before_topology, after_topology, created_at, details_json
            FROM fleet_structure_acts WHERE id = ?
            """,
            (act_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Fleet structure act not found: {act_id!r}")
        return _fleet_structure_act_from_row(row)

    def list_fleet_structure_acts(self) -> list[FleetStructureAct]:
        """Return structure acts ordered by ``created_at`` ascending."""
        rows = self._conn.execute(
            """
            SELECT id, proposal_id, change_type, proposer_position, approver_position,
                   widens_proposer_reach, changes_proposer_binding, owner_scope_id,
                   before_topology, after_topology, created_at, details_json
            FROM fleet_structure_acts
            ORDER BY created_at ASC, rowid ASC
            """
        ).fetchall()
        return [_fleet_structure_act_from_row(row) for row in rows]

    # ------------------------------------------------------------------
    # Operator evidence (ADR 0017 P5) — the engine's raise of a `failed`
    # outcome against an operator directive. Never judged.
    # ------------------------------------------------------------------

    def append_operator_evidence(
        self,
        *,
        operator_item_id: str,
        raised_from: str,
        reporter: ContributorRef,
        content: str,
    ) -> OperatorEvidence:
        """Append one operator-evidence row and commit (ADR 0017 P5). Not judged,
        not an agent act. For the atomic write alongside the outcome's own
        judgment, see :meth:`record_judgment_and_raise` (which uses
        :meth:`_insert_operator_evidence` directly, inside its own transaction).
        """
        evidence_id = self._insert_operator_evidence(
            operator_item_id=operator_item_id,
            raised_from=raised_from,
            reporter=reporter,
            content=content,
        )
        self._conn.commit()
        return self._fetch_operator_evidence(evidence_id)

    def _insert_operator_evidence(
        self,
        *,
        operator_item_id: str,
        raised_from: str,
        reporter: ContributorRef,
        content: str,
    ) -> str:
        """INSERT one operator-evidence row and return its id. Does NOT commit."""
        evidence_id = _new_operator_evidence_id()
        self._conn.execute(
            """
            INSERT INTO operator_evidence (
                id, operator_item_id, raised_from,
                reporter_scope_id, reporter_skill, reporter_session_id, reporter_ts,
                content
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                evidence_id,
                operator_item_id,
                raised_from,
                reporter.scope_id,
                reporter.skill,
                reporter.session_id,
                reporter.ts,
                content,
            ),
        )
        return evidence_id

    def _fetch_operator_evidence(self, evidence_id: str) -> OperatorEvidence:
        row = self._conn.execute(
            """
            SELECT id, operator_item_id, raised_from,
                   reporter_scope_id, reporter_skill, reporter_session_id, reporter_ts,
                   content, created_at, seen_at
            FROM operator_evidence WHERE id = ?
            """,
            (evidence_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Operator evidence not found: {evidence_id!r}")
        return OperatorEvidence(**dict(row))

    def list_operator_evidence(
        self, *, operator_item_id: str | None = None, unseen_only: bool = False
    ) -> list[OperatorEvidence]:
        """Return operator evidence rows, oldest first (ADR 0017 P5).

        Args:
            operator_item_id: When given, filter to evidence against this one
                directive — the Console operator view shows evidence WITH the
                directive it concerns, not only in a separate list.
            unseen_only: When true, only rows with ``seen_at IS NULL`` —
                ``strata operator evidence``'s default listing.
        """
        clauses: list[str] = []
        params: list[str] = []
        if operator_item_id is not None:
            clauses.append("operator_item_id = ?")
            params.append(operator_item_id)
        if unseen_only:
            clauses.append("seen_at IS NULL")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"""
            SELECT id, operator_item_id, raised_from,
                   reporter_scope_id, reporter_skill, reporter_session_id, reporter_ts,
                   content, created_at, seen_at
            FROM operator_evidence
            {where}
            ORDER BY created_at ASC, rowid ASC
            """,
            params,
        ).fetchall()
        return [OperatorEvidence(**dict(row)) for row in rows]

    def mark_operator_evidence_seen(self, evidence_id: str, *, seen_at: str) -> None:
        """Stamp *evidence_id* seen (ADR 0017 P5) — an explicit operator act
        (CLI/Console) only, never a side effect of reading it.
        """
        self._conn.execute(
            "UPDATE operator_evidence SET seen_at = ? WHERE id = ?", (seen_at, evidence_id)
        )
        self._conn.commit()

    # ------------------------------------------------------------------
    # Retirements (retirement events in a SCOPE's own record — ADR 0008 D4)
    # ------------------------------------------------------------------

    def append_retirement(
        self,
        *,
        scope_id: str,
        directive_id: str,
        retired_by: str,
        reason: str | None = None,
        changed_circumstance: str | None = None,
        kind: str | None = None,
        notice: str | None = None,
        actor_session_id: str | None = None,
        cause: str | None = None,
        end_condition: str | None = None,
        evidence_contribution_id: str | None = None,
        intent_id: str | None = None,
        directive_json: str | None = None,
    ) -> Retirement:
        """Append a retirement event to *scope_id*'s own record.

        Used when a directive is removed from a scope summary WITHOUT a
        replacement (no new memory enters) — no contribution row is
        fabricated (CONTEXT.md § Retirement; ADR 0008 D4).

        Args:
            scope_id:     The scope whose summary the directive is retired
                          from.
            directive_id: The contribution id of the directive being retired.
            retired_by:   Provenance of the retiring authority (``"operator"``
                          for an ADR 0008 correction).
            reason:       Optional free-text rationale.
            changed circumstance:       The changed circumstance a judged retirement was
                          required to state (#209); ``None`` for an operator
                          retirement.

            intent_id:    The amendment intent that writes this row (v1.22 P2). With it the
                          write is idempotent: a second append for the same (scope,
                          directive, intent) returns the existing row and writes nothing.

        Returns:
            The newly appended :class:`Retirement`.
        """
        if intent_id is not None:
            existing = self._conn.execute(
                "SELECT id FROM retirements WHERE scope_id = ? AND directive_id = ? "
                "AND intent_id = ?",
                (scope_id, directive_id, intent_id),
            ).fetchone()
            if existing is not None:
                return self._get_retirement(existing["id"])
        retirement_id = _new_retirement_id()
        self._conn.execute(
            """
            INSERT INTO retirements (
                id, scope_id, directive_id, retired_by, reason, changed_circumstance,
                kind, notice, actor_session_id, cause, end_condition, evidence_contribution_id,
                intent_id, directive_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                retirement_id,
                scope_id,
                directive_id,
                retired_by,
                reason,
                changed_circumstance,
                kind,
                notice,
                actor_session_id,
                cause,
                end_condition,
                evidence_contribution_id,
                intent_id,
                directive_json,
            ),
        )
        self._conn.commit()
        return self._get_retirement(retirement_id)

    def _get_retirement(self, retirement_id: str) -> Retirement:
        row = self._conn.execute(
            """
            SELECT id, scope_id, directive_id, retired_by, reason, created_at,
                       changed_circumstance, kind, notice, actor_session_id, cause,
                       end_condition, evidence_contribution_id
            FROM retirements WHERE id = ?
            """,
            (retirement_id,),
        ).fetchone()
        return Retirement(**dict(row))

    # -- amendment intents (v1.22 P2) -----------------------------------------------------------

    def create_amendment_intent(
        self, *, scope_id: str, expected_version: int, payload_json: str
    ) -> str:
        """Record, BEFORE the summary file is written, what the after-write steps will need."""
        intent_id = _new_amendment_intent_id()
        with self._conn:
            self._conn.execute(
                "INSERT INTO amendment_intents (id, scope_id, expected_version, payload_json) "
                "VALUES (?, ?, ?, ?)",
                (intent_id, scope_id, expected_version, payload_json),
            )
        return intent_id

    def get_amendment_intent(self, intent_id: str) -> AmendmentIntent | None:
        row = self._conn.execute(
            "SELECT * FROM amendment_intents WHERE id = ?", (intent_id,)
        ).fetchone()
        return None if row is None else AmendmentIntent(**dict(row))

    def list_amendment_intents(
        self, *, scope_id: str | None = None, state: str | None = None
    ) -> list[AmendmentIntent]:
        clauses, params = [], []
        if scope_id is not None:
            clauses.append("scope_id = ?")
            params.append(scope_id)
        if state is not None:
            clauses.append("state = ?")
            params.append(state)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM amendment_intents {where} ORDER BY created_at ASC, rowid ASC", params
        ).fetchall()
        return [AmendmentIntent(**dict(row)) for row in rows]

    def mark_amendment_intent(self, intent_id: str, state: str) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE amendment_intents SET state = ?, updated_at = datetime('now') WHERE id = ?",
                (state, intent_id),
            )

    def intent_for_contribution(self, contribution_id: str) -> AmendmentIntent | None:
        """The newest intent whose amendment judged *contribution_id*, or ``None``."""
        row = self._conn.execute(
            """
            SELECT i.* FROM amendment_intents i, json_each(i.payload_json, '$.judged_ids') j
            WHERE j.value = ?
            ORDER BY i.created_at DESC, i.rowid DESC LIMIT 1
            """,
            (contribution_id,),
        ).fetchone()
        return None if row is None else AmendmentIntent(**dict(row))

    def pending_intent_at(self, scope_id: str, expected_version: int) -> AmendmentIntent | None:
        """The newest PENDING amendment intent of *scope_id* that expects *expected_version*:
        the act whose summary write is in progress (written before the file, marked done after)."""
        row = self._conn.execute(
            "SELECT * FROM amendment_intents WHERE scope_id = ? AND expected_version = ? "
            "AND state = 'pending' ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (scope_id, expected_version),
        ).fetchone()
        return None if row is None else AmendmentIntent(**dict(row))

    def operator_removal_of(self, scope_id: str, directive_id: str) -> str | None:
        """The id of the operator's own act that removes *directive_id* from *scope_id*'s summary,
        written before that summary write: its unrestored ``retirements`` row (an operator retire,
        which goes through no amendment intent), else its correcting contribution (an operator
        supersede). ``None`` when the operator made neither."""
        row = self._conn.execute(
            "SELECT id FROM retirements WHERE scope_id = ? AND directive_id = ? "
            "AND retired_by = 'operator' AND intent_id IS NULL AND restored_at IS NULL "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (scope_id, directive_id),
        ).fetchone()
        if row is not None:
            return row["id"]
        row = self._conn.execute(
            "SELECT c.id FROM contributions c JOIN judgments j ON j.contribution_id = c.id "
            "WHERE c.scope_id = ? AND c.supersedes = ? AND j.judged_by = 'operator' "
            "ORDER BY c.created_at DESC, c.rowid DESC LIMIT 1",
            (scope_id, directive_id),
        ).fetchone()
        return None if row is None else row["id"]

    def fulfils_evidence_ids(self, *, directive_id: str, outside_scope_id: str | None) -> list[str]:
        """Ids of ADMITTED contributions in other scopes' records that carry ``fulfils`` for
        *directive_id* (migration 0026) — evidence for a candidate, never a retirement."""
        rows = self._conn.execute(
            """
            SELECT c.id FROM contributions c
            JOIN judgments j ON j.contribution_id = c.id
            WHERE c.fulfils = ? AND (? IS NULL OR c.scope_id != ?)
              AND j.decision != 'decline'
            ORDER BY c.created_at ASC, c.rowid ASC
            """,
            (directive_id, outside_scope_id, outside_scope_id),
        ).fetchall()
        return [row["id"] for row in rows]

    def directive_acted_on_since(self, directive_id: str, *, since: str) -> bool:
        """Whether any contribution reported acting on *directive_id* at or after *since*."""
        row = self._conn.execute(
            "SELECT 1 FROM contributions WHERE (acted_on = ? OR acted_on_operator_item = ?) "
            "AND created_at >= ? LIMIT 1",
            (directive_id, directive_id, since.replace("T", " ")[:19]),
        ).fetchone()
        return row is not None

    def retirement_for_directive(
        self, directive_id: str, *, scope_id: str | None = None
    ) -> Retirement | None:
        """The retirement of *directive_id*, or ``None``. A directive is retired at most once
        and directive ids are unique contribution ids, so one row answers."""
        sql = (
            "SELECT id, scope_id, directive_id, retired_by, reason, created_at, "
            "changed_circumstance, kind, notice, actor_session_id, cause, end_condition, "
            "evidence_contribution_id FROM retirements WHERE directive_id = ?"
        )
        params: list[str] = [directive_id]
        if scope_id is not None:
            sql += " AND scope_id = ?"
            params.append(scope_id)
        row = self._conn.execute(sql + " ORDER BY created_at DESC, rowid DESC", params).fetchone()
        return Retirement(**dict(row)) if row is not None else None

    def notice_delivery_counts(
        self, *, since_days: int | None = None, scope_id: str | None = None
    ) -> dict[str, int]:
        """Counts over a window for the acknowledgement metric: notice rows written
        (``notices``), deliveries recorded, distinct sessions reached, and date lapses."""
        window = (
            ""
            if since_days is None
            else f" AND created_at >= datetime('now', '-{int(since_days)} days')"
        )
        scope = "" if scope_id is None else " AND scope_id = ?"
        params: tuple[str, ...] = () if scope_id is None else (scope_id,)
        kinds = "('directive_retired', 'directive_superseded', 'directive_restored')"
        notices = self._conn.execute(
            f"SELECT COUNT(*) AS n FROM change_events WHERE kind IN {kinds}{window}{scope}", params
        ).fetchone()["n"]
        sub = f"SELECT id FROM change_events WHERE kind IN {kinds}{window}{scope}"
        row = self._conn.execute(
            f"SELECT COUNT(*) AS n, COUNT(DISTINCT session_id) AS s FROM notice_deliveries "
            f"WHERE change_event_id IN ({sub})",
            params,
        ).fetchone()
        lapses = self._conn.execute(
            f"SELECT COUNT(*) AS n FROM retirements WHERE cause = 'date_lapse'{window}{scope}",
            params,
        ).fetchone()["n"]
        return {
            "notices": notices,
            "deliveries": row["n"],
            "sessions_reached": row["s"],
            "lapses": lapses,
        }

    def retirements_citing(self, contribution_id: str) -> list[Retirement]:
        """Retirements whose evidence note is *contribution_id*."""
        rows = self._conn.execute(
            "SELECT id FROM retirements WHERE evidence_contribution_id = ? ORDER BY created_at",
            (contribution_id,),
        ).fetchall()
        return [self._get_retirement(r["id"]) for r in rows]

    def retired_directive_json(self, retirement_id: str) -> str | None:
        """The retired directive as it stood (slice 4), or ``None`` for a row that predates it."""
        row = self._conn.execute(
            "SELECT directive_json FROM retirements WHERE id = ?", (retirement_id,)
        ).fetchone()
        return None if row is None else row["directive_json"]

    def mark_retirement_restored(self, retirement_id: str, *, restored_by: str) -> None:
        """Record that a restore act brought this retirement's directive back."""
        with self._conn:
            self._conn.execute(
                "UPDATE retirements SET restored_at = datetime('now'), restored_by = ? "
                "WHERE id = ?",
                (restored_by, retirement_id),
            )

    def restoration_of(self, retirement_id: str) -> tuple[str, str] | None:
        """``(restored_at, restored_by)`` of a restored retirement, else ``None``."""
        row = self._conn.execute(
            "SELECT restored_at, restored_by FROM retirements WHERE id = ?", (retirement_id,)
        ).fetchone()
        if row is None or row["restored_at"] is None:
            return None
        return row["restored_at"], row["restored_by"]

    # -- acknowledgements (slice 4, ADR 0020 D9) -------------------------------------------------

    def record_notice_delivery(self, change_event_id: str, session_id: str) -> bool:
        """Note that *session_id* was delivered the notice of *change_event_id*. Returns True for
        the first delivery, False for a repeat (the primary key makes it a no-op)."""
        with self._conn:
            cursor = self._conn.execute(
                "INSERT OR IGNORE INTO notice_deliveries (change_event_id, session_id) "
                "VALUES (?, ?)",
                (change_event_id, session_id),
            )
        return cursor.rowcount == 1

    def list_notice_deliveries(
        self, change_event_ids: Sequence[str] | None = None
    ) -> list[dict[str, str]]:
        """Delivery rows ``{change_event_id, session_id, delivered_at}``, oldest first (all of
        them when no ids are given)."""
        sql = "SELECT change_event_id, session_id, delivered_at FROM notice_deliveries"
        params: tuple[str, ...] = ()
        if change_event_ids is not None:
            if not change_event_ids:
                return []
            sql += " WHERE change_event_id IN (" + ", ".join("?" for _ in change_event_ids) + ")"
            params = tuple(change_event_ids)
        rows = self._conn.execute(sql + " ORDER BY delivered_at, rowid", params).fetchall()
        return [dict(r) for r in rows]

    def list_change_events_for_item(
        self, item_id: str, *, kinds: Sequence[str] | None = None
    ) -> list[ChangeEvent]:
        """Every scope's change-event row about *item_id* (optionally of *kinds*), oldest first."""
        sql = (
            "SELECT id, change_id, contribution_id, scope_id, source_scope_id, item_id, kind, "
            "before, after, hop, processed_at, created_at, self_notice, shown_at, claim_id "
            "FROM change_events WHERE item_id = ?"
        )
        params: list[str] = [item_id]
        if kinds:
            sql += " AND kind IN (" + ", ".join("?" for _ in kinds) + ")"
            params.extend(kinds)
        rows = self._conn.execute(sql + " ORDER BY created_at, rowid", params).fetchall()
        return [ChangeEvent(**dict(r)) for r in rows]

    def set_operator_act_forgetting(
        self,
        act_id: str,
        *,
        ends: str | None = None,
        kind: str | None = None,
        notice: str | None = None,
        cause: str | None = None,
        actor_session_id: str | None = None,
    ) -> None:
        """What a forgetting act adds to an operator act (migration 0026): the end condition of
        a publish/supersede, or the kind/notice/cause/actor of a retire."""
        self._conn.execute(
            """
            INSERT OR REPLACE INTO operator_act_forgetting
                (act_id, ends, kind, notice, cause, actor_session_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (act_id, ends, kind, notice, cause, actor_session_id),
        )
        self._conn.commit()

    def get_operator_act_forgetting(self, act_id: str) -> dict | None:
        row = self._conn.execute(
            "SELECT ends, kind, notice, cause, actor_session_id "
            "FROM operator_act_forgetting WHERE act_id = ?",
            (act_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def operator_retirement_for_item(self, item_id: str) -> Retirement | None:
        """The retirement of operator item *item_id*, as a :class:`Retirement`, or ``None``.

        Only a retire act written with a kind (the v1.20 act, a lapse) is returned. An older
        retire act keeps its event shape."""
        row = self._conn.execute(
            """
            SELECT a.id, a.target_scope_id, a.retires, a.created_at,
                   f.kind, f.notice, f.cause, f.actor_session_id
            FROM operator_acts a
            JOIN operator_act_forgetting f ON f.act_id = a.id
            WHERE a.act = 'retire' AND a.retires = ? AND f.kind IS NOT NULL
            ORDER BY a.created_at DESC, a.rowid DESC
            """,
            (item_id,),
        ).fetchone()
        if row is None:
            return None
        return Retirement(
            id=row["id"],
            scope_id=row["target_scope_id"],
            directive_id=row["retires"],
            retired_by="operator",
            reason=row["notice"],
            created_at=row["created_at"],
            kind=row["kind"],
            notice=row["notice"],
            actor_session_id=row["actor_session_id"],
            cause=row["cause"],
        )

    def store_context_lineage(
        self,
        scope_id: str,
        context_hash: str,
        lines: Sequence[tuple[int, Sequence[str]]],
        summary_version: int | None,
    ) -> None:
        """Store the lineage of the context text *context_hash* names (migration 0026),
        replacing any earlier rows for that exact text."""
        self._conn.execute(
            "DELETE FROM context_lineage WHERE scope_id = ? AND context_hash = ?",
            (scope_id, context_hash),
        )
        self._conn.executemany(
            "INSERT INTO context_lineage "
            "(scope_id, context_hash, line_no, contribution_ids, summary_version) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (scope_id, context_hash, n, json.dumps(list(ids)), summary_version)
                for n, ids in lines
            ],
        )
        self._apply_lineage_to_lines(scope_id, context_hash, lines)
        self._conn.commit()

    def context_lineage_for(self, scope_id: str, context_hash: str):  # noqa: ANN201
        """The stored lineage of exactly that context text, as a list of
        :class:`strata.lineage.LineageEntry`, or ``None`` when none is stored."""
        from strata.lineage import LineageEntry  # noqa: PLC0415

        rows = self._conn.execute(
            "SELECT line_no, contribution_ids FROM context_lineage "
            "WHERE scope_id = ? AND context_hash = ? ORDER BY line_no",
            (scope_id, context_hash),
        ).fetchall()
        if not rows:
            return None
        return [LineageEntry(r["line_no"], tuple(json.loads(r["contribution_ids"]))) for r in rows]

    def context_lineage_versions_naming(self, scope_id: str, contribution_id: str) -> list[int]:
        """The summary versions of *scope_id*'s stored context lineage (migration 0026) in
        which some line names *contribution_id*, ascending. Rows stored without a version are
        left out. A read for the 1.25 note status: a drop row older than one of these does not
        say when the note left."""
        rows = self._conn.execute(
            "SELECT DISTINCT l.summary_version FROM context_lineage l "
            "WHERE l.scope_id = ? AND l.summary_version IS NOT NULL "
            "AND EXISTS (SELECT 1 FROM json_each(l.contribution_ids) j WHERE j.value = ?) "
            "ORDER BY l.summary_version",
            (scope_id, contribution_id),
        ).fetchall()
        return [row[0] for row in rows]

    def append_condensation_order_check(
        self,
        *,
        scope_id: str,
        summary_version: int | None,
        measured: int,
        reason: str | None,
        dropped_n: int,
        kept_n: int,
        unattributed_n: int,
        inversions_n: int,
        detail: str,
    ) -> str:
        check_id = f"coc_{secrets.token_hex(8)}"
        self._conn.execute(
            """
            INSERT INTO condensation_order_checks
                (id, scope_id, summary_version, measured, reason, dropped_n, kept_n,
                 unattributed_n, inversions_n, detail)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                check_id,
                scope_id,
                summary_version,
                measured,
                reason,
                dropped_n,
                kept_n,
                unattributed_n,
                inversions_n,
                detail,
            ),
        )
        self._conn.commit()
        return check_id

    def condensation_order_metrics(self, *, scope_id: str | None = None) -> dict:
        """Coverage and inversions over every context-changing write: ``writes`` (all),
        ``measured``, ``unmeasured`` by reason, ``inversions`` (measured writes only) and
        ``coverage`` (measured / writes, ``None`` with no writes). "Unmeasured" is never
        folded into "no inversion"."""
        where, params = ("WHERE scope_id = ?", (scope_id,)) if scope_id else ("", ())
        rows = self._conn.execute(
            f"SELECT measured, reason, inversions_n FROM condensation_order_checks {where}",
            params,
        ).fetchall()
        reasons: dict[str, int] = {}
        for r in rows:
            if not r["measured"]:
                reasons[r["reason"] or "unknown"] = reasons.get(r["reason"] or "unknown", 0) + 1
        measured = sum(1 for r in rows if r["measured"])
        return {
            "writes": len(rows),
            "measured": measured,
            "unmeasured": len(rows) - measured,
            "unmeasured_by_reason": reasons,
            "inversions": sum(r["inversions_n"] for r in rows if r["measured"]),
            "measured_with_inversion": sum(1 for r in rows if r["measured"] and r["inversions_n"]),
            "coverage": (measured / len(rows)) if rows else None,
        }

    def is_context_superseded(self, contribution_id: str) -> bool:
        """Whether an admitted contribution names *contribution_id* as what it supersedes."""
        row = self._conn.execute(
            """
            SELECT 1 FROM contributions c JOIN judgments j ON j.contribution_id = c.id
            WHERE (c.supersedes = ? OR EXISTS (SELECT 1 FROM contribution_supersedes x
              WHERE x.contribution_id = c.id AND x.superseded_id = ?))
              AND j.decision != 'decline' LIMIT 1
            """,
            (contribution_id, contribution_id),
        ).fetchone()
        return row is not None

    def get_retirement(self, retirement_id: str) -> Retirement | None:
        """One retirement event by id, or ``None``."""
        row = self._conn.execute(
            """
            SELECT id, scope_id, directive_id, retired_by, reason, created_at,
                   changed_circumstance, kind, notice, actor_session_id, cause,
                   end_condition, evidence_contribution_id
            FROM retirements WHERE id = ?
            """,
            (retirement_id,),
        ).fetchone()
        return Retirement(**dict(row)) if row is not None else None

    def open_retirement_candidate(
        self,
        *,
        directive_id: str,
        scope_id: str,
        ground: str,
        evidence_ids: Sequence[str] = (),
        note: str | None = None,
    ) -> RetirementCandidate | None:
        """Open a candidate unless one is already open for (directive, ground).

        Returns the new row, or ``None`` when an open one exists (a recompute never
        duplicates). A candidate never changes the directive. *note* is the judge's stated
        reason for a ``judge_proposal`` (ADR 0020 D1); the SQL grounds leave it empty."""
        candidate_id = _new_candidate_id()
        cur = self._conn.execute(
            """
            INSERT OR IGNORE INTO retirement_candidates
                (id, directive_id, scope_id, ground, evidence_ids, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (candidate_id, directive_id, scope_id, ground, json.dumps(list(evidence_ids)), note),
        )
        self._conn.commit()
        return self.get_retirement_candidate(candidate_id) if cur.rowcount else None

    def list_all_retirement_candidates(
        self, *, states: Sequence[str] = ("open",)
    ) -> list[RetirementCandidate]:
        marks = ", ".join("?" for _ in states)
        rows = self._conn.execute(
            f"SELECT id, directive_id, scope_id, ground, evidence_ids, opened_at, state, "
            f"dismissed_until, note FROM retirement_candidates WHERE state IN ({marks}) "
            f"ORDER BY opened_at ASC, rowid ASC",
            tuple(states),
        ).fetchall()
        return [RetirementCandidate(**dict(row)) for row in rows]

    def get_retirement_candidate(self, candidate_id: str) -> RetirementCandidate | None:
        row = self._conn.execute(
            "SELECT id, directive_id, scope_id, ground, evidence_ids, opened_at, state, "
            "dismissed_until, note FROM retirement_candidates WHERE id = ?",
            (candidate_id,),
        ).fetchone()
        return RetirementCandidate(**dict(row)) if row is not None else None

    def list_retirement_candidates(
        self, *, scope_id: str, states: Sequence[str] = ("open",)
    ) -> list[RetirementCandidate]:
        marks = ", ".join("?" for _ in states)
        rows = self._conn.execute(
            f"SELECT id, directive_id, scope_id, ground, evidence_ids, opened_at, state, "
            f"dismissed_until, note FROM retirement_candidates "
            f"WHERE scope_id = ? AND state IN ({marks}) ORDER BY opened_at ASC, rowid ASC",
            (scope_id, *states),
        ).fetchall()
        return [RetirementCandidate(**dict(row)) for row in rows]

    def close_retirement_candidates(self, *, scope_id: str, directive_id: str) -> None:
        """Mark the open candidates on a directive that has just left memory as acted on."""
        for candidate in self.list_retirement_candidates(scope_id=scope_id):
            if candidate.directive_id == directive_id:
                self.set_retirement_candidate_state(candidate.id, state="acted")

    def set_retirement_candidate_state(
        self,
        candidate_id: str,
        *,
        state: str,
        dismissed_until: str | None = None,
        note: str | None = None,
    ) -> None:
        """Move a candidate to ``dismissed`` or ``acted``. Never touches a directive."""
        row = self._conn.execute(
            "SELECT scope_id, ground, state FROM retirement_candidates WHERE id = ?",
            (candidate_id,),
        ).fetchone()
        self._conn.execute(
            "UPDATE retirement_candidates SET state = ?, dismissed_until = ?, note = ? "
            "WHERE id = ?",
            (state, dismissed_until, note, candidate_id),
        )
        self._conn.commit()
        if row is not None and row["ground"] == "judge_proposal" and row["state"] == "open":
            # D17 (slice 3): a judge's retire proposal on the pending list was handled.
            self.record_metric_events(
                [
                    MetricEvent(
                        kind="pending_handled",
                        scope_id=row["scope_id"],
                        value=1,
                        detail={
                            "item_id": candidate_id,
                            "item_kind": "retire_proposal",
                            "how": state,
                        },
                    )
                ]
            )

    def list_retirements(self, *, scope_id: str | None = None) -> list[Retirement]:
        """Return retirement events ordered by ``created_at`` ascending.

        Args:
            scope_id: When given, filter to retirements from this scope's
                record only. ``None`` returns every retirement event
                (ADR 0008 D5 — the operator reads everything).
        """
        if scope_id is not None:
            rows = self._conn.execute(
                """
                SELECT id, scope_id, directive_id, retired_by, reason, created_at,
                       changed_circumstance, kind, notice, actor_session_id, cause,
                       end_condition, evidence_contribution_id
                FROM retirements
                WHERE scope_id = ?
                ORDER BY created_at ASC, rowid ASC
                """,
                (scope_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT id, scope_id, directive_id, retired_by, reason, created_at,
                       changed_circumstance, kind, notice, actor_session_id, cause,
                       end_condition, evidence_contribution_id
                FROM retirements
                ORDER BY created_at ASC, rowid ASC
                """
            ).fetchall()
        return [Retirement(**dict(row)) for row in rows]

    def append_condensation_drops(
        self,
        *,
        scope_id: str,
        summary_version: int,
        budget: int,
        drops: Sequence[
            tuple[str, Literal["corroborated", "correcting", "raised", "unexamined"], int, int]
        ],
    ) -> list[CondensationDrop]:
        """Append one row per dropped item from ONE amendment's condensation (ADR
        0017 P6 part 1, issue #202).

        *drops* is ``[(contribution_id, state_at_drop, words_before, words_after), ...]``
        — every field the caller already derived; this call is a pure mechanical
        write, deriving nothing. A no-op (returns ``[]``) when *drops* is empty, so
        every amendment can call this unconditionally without a guard of its own.

        Not atomic with the summary write that accompanies it (the summary is a
        file, this is a DB row) — see :func:`strata.app._write_amendment`'s own
        docstring for what a failure here does. All rows in one call DO share one
        SQLite transaction with each other, so a batch's several drops from the
        SAME amendment land together or not at all.
        """
        if not drops:
            return []
        rows_out: list[CondensationDrop] = []
        with self._conn:
            for contribution_id, state_at_drop, words_before, words_after in drops:
                drop_id = _new_condensation_drop_id()
                self._conn.execute(
                    """
                    INSERT INTO condensation_drops (
                        id, scope_id, summary_version, contribution_id, state_at_drop,
                        words_before, words_after, budget
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        drop_id,
                        scope_id,
                        summary_version,
                        contribution_id,
                        state_at_drop,
                        words_before,
                        words_after,
                        budget,
                    ),
                )
                row = self._conn.execute(
                    """
                    SELECT id, scope_id, summary_version, contribution_id, state_at_drop,
                           words_before, words_after, budget, created_at
                    FROM condensation_drops WHERE id = ?
                    """,
                    (drop_id,),
                ).fetchone()
                rows_out.append(CondensationDrop(**dict(row)))
        return rows_out

    def list_condensation_drops(
        self, *, scope_id: str | None = None, contribution_id: str | None = None
    ) -> list[CondensationDrop]:
        """Return condensation-drop rows ordered by ``created_at`` ascending (ADR
        0017 P6 part 1).

        Args:
            scope_id: When given, filter to this scope's own drops.
            contribution_id: When given, filter to drops naming this one
                contribution (a record-entry read: "was THIS item condensed
                away, and when, and in what state").
        """
        clauses: list[str] = []
        params: list[str] = []
        if scope_id is not None:
            clauses.append("scope_id = ?")
            params.append(scope_id)
        if contribution_id is not None:
            clauses.append("contribution_id = ?")
            params.append(contribution_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"""
            SELECT id, scope_id, summary_version, contribution_id, state_at_drop,
                   words_before, words_after, budget, created_at
            FROM condensation_drops
            {where}
            ORDER BY created_at ASC, rowid ASC
            """,
            params,
        ).fetchall()
        return [CondensationDrop(**dict(row)) for row in rows]

    def append_directive_drops(
        self,
        *,
        scope_id: str,
        summary_version: int,
        drops: Sequence[tuple[str, DirectiveDropPath, str | None]],
    ) -> list[DirectiveDrop]:
        """Append one row per directive that left *scope_id*'s summary at *summary_version*
        (migration 0042, 1.25 B3).

        *drops* is ``[(directive_id, path, cause_id), ...]``, already derived by the caller
        (:func:`strata.directive_drops.record_drops`); this call derives nothing. A no-op when
        *drops* is empty. The rows of one call share one SQLite transaction."""
        if not drops:
            return []
        ids: list[str] = []
        with self._conn:
            for directive_id, path, cause_id in drops:
                drop_id = _new_directive_drop_id()
                self._conn.execute(
                    "INSERT INTO directive_drops "
                    "(id, scope_id, directive_id, summary_version, path, cause_id) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (drop_id, scope_id, directive_id, summary_version, path, cause_id),
                )
                ids.append(drop_id)
        marks = ", ".join("?" for _ in ids)
        rows = self._conn.execute(
            f"SELECT * FROM directive_drops WHERE id IN ({marks}) ORDER BY rowid",  # noqa: S608
            ids,
        ).fetchall()
        return [DirectiveDrop(**dict(row)) for row in rows]

    def list_directive_drops(
        self,
        *,
        scope_id: str | None = None,
        directive_id: str | None = None,
        path: DirectiveDropPath | None = None,
    ) -> list[DirectiveDrop]:
        """Directive-drop rows, oldest first (migration 0042), filtered by any of *scope_id*,
        *directive_id* and *path*."""
        clauses: list[str] = []
        params: list[str] = []
        filters = (("scope_id", scope_id), ("directive_id", directive_id), ("path", path))
        for column, value in filters:
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM directive_drops {where} ORDER BY created_at ASC, rowid ASC",  # noqa: S608
            params,
        ).fetchall()
        return [DirectiveDrop(**dict(row)) for row in rows]

    def directive_drop_sink(self):  # noqa: ANN201
        """The callable a :class:`SummaryStore` hands each write's dropped directive ids to (see
        ``attach_directive_drops``): it writes their ``directive_drops`` rows."""

        def sink(scope_id: str, version: int, dropped_ids: Sequence[str]) -> None:
            from strata.directive_drops import record_drops  # noqa: PLC0415

            record_drops(self, scope_id, version, dropped_ids)

        return sink

    @staticmethod
    def db_directive_drop_sink(db_path: str):  # noqa: ANN205
        """:meth:`directive_drop_sink` on its own short-lived connection to *db_path* (for a
        SummaryStore built where no record store is at hand, like a per-request Console
        dependency)."""

        def sink(scope_id: str, version: int, dropped_ids: Sequence[str]) -> None:
            with RecordStore(db_path) as store:
                store.directive_drop_sink()(scope_id, version, dropped_ids)

        return sink

    def append_claim_carrier_checks(
        self,
        *,
        change_id: str,
        scope_id: str,
        corrected_claim_id: str,
        checks: Sequence[
            tuple[
                str,
                Literal[
                    "carries",
                    "does_not_carry",
                    "unresolved_overflow",
                    "unresolved_unreadable",
                    "kept_by_guard",
                ],
            ]
        ],
    ) -> list[ClaimCarrierCheck]:
        """Append one row per candidate from ONE claim-carrier check (issue #219 C).

        *checks* is ``[(item_id, outcome), ...]`` — every field the caller already
        derived (ranking, the judge call's own decisions, or the overflow/unreadable
        fallback); this call is a pure mechanical write, deriving nothing. A no-op
        (returns ``[]``) when *checks* is empty, mirroring
        :meth:`append_condensation_drops`.

        All rows in one call share one SQLite transaction, so one correction's
        several rows land together or not at all.
        """
        if not checks:
            return []
        rows_out: list[ClaimCarrierCheck] = []
        with self._conn:
            for item_id, outcome in checks:
                check_id = _new_claim_carrier_check_id()
                self._conn.execute(
                    """
                    INSERT INTO claim_carrier_checks (
                        id, change_id, scope_id, corrected_claim_id, item_id, outcome
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (check_id, change_id, scope_id, corrected_claim_id, item_id, outcome),
                )
                row = self._conn.execute(
                    """
                    SELECT id, change_id, scope_id, corrected_claim_id, item_id, outcome,
                           created_at
                    FROM claim_carrier_checks WHERE id = ?
                    """,
                    (check_id,),
                ).fetchone()
                rows_out.append(ClaimCarrierCheck(**dict(row)))
        return rows_out

    def list_claim_carrier_checks(
        self, *, scope_id: str | None = None, corrected_claim_id: str | None = None
    ) -> list[ClaimCarrierCheck]:
        """Return claim-carrier-check rows ordered by ``created_at`` ascending
        (issue #219 C).

        Args:
            scope_id: When given, filter to this scope's own checks.
            corrected_claim_id: When given, filter to checks against this one
                corrected claim.
        """
        clauses: list[str] = []
        params: list[str] = []
        if scope_id is not None:
            clauses.append("scope_id = ?")
            params.append(scope_id)
        if corrected_claim_id is not None:
            clauses.append("corrected_claim_id = ?")
            params.append(corrected_claim_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"""
            SELECT id, change_id, scope_id, corrected_claim_id, item_id, outcome, created_at
            FROM claim_carrier_checks
            {where}
            ORDER BY created_at ASC, rowid ASC
            """,
            params,
        ).fetchall()
        return [ClaimCarrierCheck(**dict(row)) for row in rows]

    def record_claim_correction(
        self,
        *,
        change_id: str,
        claim_id: str,
        scope_id: str,
        corrected_claim_content: str,
        correcting_content: str,
    ) -> ClaimCorrection:
        """Record ONE correction wave's claim text and correcting text (restore act design).

        Called once per correction — by :mod:`strata.app`, inside the same
        :func:`strata.locks.scope_lock` the sweep itself runs under — never
        once per withdrawn item (see :class:`ClaimCorrection`'s own
        docstring for why). ``(change_id, claim_id)`` is not unique-enforced:
        a caller that calls this twice for the same wave is a caller bug, not
        a constraint this table polices, mirroring
        :meth:`append_claim_carrier_checks`'s own stance.
        """
        row_id = _new_claim_correction_id()
        self._conn.execute(
            """
            INSERT INTO claim_corrections (
                id, change_id, claim_id, scope_id, corrected_claim_content, correcting_content
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (row_id, change_id, claim_id, scope_id, corrected_claim_content, correcting_content),
        )
        self._conn.commit()
        row = self._conn.execute(
            """
            SELECT id, change_id, claim_id, scope_id, corrected_claim_content,
                   correcting_content, created_at
            FROM claim_corrections WHERE id = ?
            """,
            (row_id,),
        ).fetchone()
        return ClaimCorrection(**dict(row))

    def get_claim_correction(self, *, claim_id: str, change_id: str) -> ClaimCorrection | None:
        """Return the ``(claim_id, change_id)`` correction's claim/correcting text, or ``None``."""
        row = self._conn.execute(
            """
            SELECT id, change_id, claim_id, scope_id, corrected_claim_content,
                   correcting_content, created_at
            FROM claim_corrections WHERE claim_id = ? AND change_id = ?
            ORDER BY created_at ASC, rowid ASC LIMIT 1
            """,
            (claim_id, change_id),
        ).fetchone()
        return ClaimCorrection(**dict(row)) if row is not None else None

    def list_change_events_by_change_id(
        self, *, change_id: str, item_id: str | None = None, kind: str | None = None
    ) -> list[ChangeEvent]:
        """Return every scope's change-event row sharing *change_id*, across the fleet.

        Unlike :meth:`list_change_events` (one scope's own events), this
        reads ACROSS scopes — what a restore act needs to find exactly the
        (reader scope, item) pairs that received a given correction's
        ``claim_corrected`` notice, read from the original events rather than
        recomputed from today's topology (restore act design, point 8).
        """
        clauses = ["change_id = ?"]
        params: list[str] = [change_id]
        if item_id is not None:
            clauses.append("item_id = ?")
            params.append(item_id)
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        rows = self._conn.execute(
            f"""
            SELECT id, change_id, contribution_id, scope_id, source_scope_id, item_id, kind,
                   before, after, hop, processed_at, created_at, self_notice, shown_at, claim_id
            FROM change_events
            WHERE {" AND ".join(clauses)}
            ORDER BY created_at ASC, rowid ASC
            """,
            params,
        ).fetchall()
        return [ChangeEvent(**dict(row)) for row in rows]

    def list_events_by_act(self, *, act_id: str, kinds: Sequence[str]) -> list[ChangeEvent]:
        """Return the change-event rows of *kinds* whose JSON ``after`` names *act_id*.

        ADR 0014 D8: a structure event stores ``{"act_id": ...}`` as its
        ``after``. The match is on that structured key alone, never on the
        text of a notice or a publication.
        """
        if not kinds:
            return []
        marks = ", ".join("?" for _ in kinds)
        rows = self._conn.execute(
            f"""
            SELECT id, change_id, contribution_id, scope_id, source_scope_id, item_id, kind,
                   before, after, hop, processed_at, created_at, self_notice, shown_at, claim_id
            FROM change_events
            WHERE kind IN ({marks})
              AND CASE WHEN json_valid(after) THEN json_extract(after, '$.act_id') END = ?
            ORDER BY created_at ASC, rowid ASC
            """,
            [*kinds, act_id],
        ).fetchall()
        return [ChangeEvent(**dict(row)) for row in rows]

    # ------------------------------------------------------------------
    # Publication acts + judgments (ADR 0007 D1/D2) — the publication
    # channel's own record, distinct from a scope's contribution record.
    # ------------------------------------------------------------------

    def append_publication_act(
        self,
        *,
        scope_id: str,
        act: Literal["publish", "withdraw", "restore"],
        kind: Literal["directive", "context"] | None,
        content: str | None,
        subject: str | None,
        anchors: list[str] | None,
        withdraws: str | None,
        trigger: str | None,
        proposer: ContributorRef,
        origin_scope_id: str | None = None,
        relay_scope_id: str | None = None,
        relay_item_id: str | None = None,
        restores: str | None = None,
    ) -> PublicationAct:
        """Append a publish, withdraw, or restore act to *scope_id*'s publication record.

        This is the raw record append — the caller judges (or, for
        mechanical propagation, mechanically decides) separately and records
        the verdict via :meth:`record_publication_judgment` (agent-proposed
        and judged-propagation acts only; mechanical propagation appends no
        judgment row — see the migration's header comment).

        Args:
            scope_id:  The publishing scope.
            act:       ``'publish'`` or ``'withdraw'``.
            kind:      ``'directive'`` or ``'context'``; ``None`` for withdraw.
            content:   Verbatim outward wording; ``None`` for withdraw.
            subject:   Optional short label; ``None`` for withdraw.
            anchors:   The anchor strings supporting this item (ADR 0007 D1);
                       ``None`` for withdraw. Stored as a JSON array.
            withdraws: For ``act == 'withdraw'``: the ``pub_`` id of the
                       published item being removed. ``None`` for publish.
            trigger:   For a mechanically propagated withdrawal: the id of
                       the triggering event — a contribution or operator
                       retirement id (ADR 0007 D3's directive-removal path),
                       or the upstream item id one hop up a relay cascade
                       (ADR 0013 D4b). ``None`` otherwise.
            proposer:  Provenance — mirrors :class:`ContributorRef`.
            origin_scope_id: ADR 0013 D4 — the ULTIMATE origin scope when
                       this act relays content received in another scope's
                       publication. ``None`` for an item that originates in
                       *scope_id* itself.
            relay_scope_id: ADR 0013 D4 — the immediate predecessor scope
                       this copy was republished from. ``None`` unless
                       *origin_scope_id* is also set.
            relay_item_id: ADR 0013 D4 — the ``pub_`` id, in
                       *relay_scope_id*'s publication, of the item this copy
                       relays. ``None`` unless *origin_scope_id* is also set.
            restores:  For ``act == 'restore'`` (migration 0021): the ``pub_``
                       id of the item being brought back — the withdraw act's
                       own ``withdraws`` target. ``None`` otherwise.

        Returns:
            The newly appended :class:`PublicationAct`.

        Raises:
            sqlite3.IntegrityError: If *withdraws*/*restores* references a
                non-existent publication act.
        """
        act_id = _new_publication_act_id()
        anchors_json = json.dumps(anchors) if anchors is not None else None
        self._conn.execute(
            """
            INSERT INTO publication_acts (
                id, scope_id, act, kind, content, subject, anchors, withdraws, "trigger",
                proposer_scope_id, proposer_skill, proposer_session_id, proposer_ts,
                origin_scope_id, relay_scope_id, relay_item_id, restores
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                act_id,
                scope_id,
                act,
                kind,
                content,
                collapse(subject),
                anchors_json,
                withdraws,
                trigger,
                proposer.scope_id,
                collapse(proposer.skill),
                collapse(proposer.session_id) or "",
                proposer.ts,
                origin_scope_id,
                relay_scope_id,
                relay_item_id,
                restores,
            ),
        )
        self._conn.commit()
        return self._fetch_publication_act(act_id)

    def list_publication_acts(self, *, scope_id: str) -> list[PublicationAct]:
        """Return publication acts for *scope_id* ordered by ``created_at`` ascending."""
        rows = self._conn.execute(
            """
            SELECT id, scope_id, act, kind, content, subject, anchors, withdraws,
                   "trigger", proposer_scope_id, proposer_skill, proposer_session_id,
                   proposer_ts, created_at, origin_scope_id, relay_scope_id, relay_item_id,
                   restores, restored_by, acknowledged
            FROM publication_acts
            WHERE scope_id = ?
            ORDER BY created_at ASC, rowid ASC
            """,
            (scope_id,),
        ).fetchall()
        return [_publication_act_from_row(row) for row in rows]

    def get_publication_act(self, act_id: str) -> PublicationAct | None:
        """Return the publication act with *act_id*, or ``None`` if absent."""
        try:
            return self._fetch_publication_act(act_id)
        except KeyError:
            return None

    def _fetch_publication_act(self, act_id: str) -> PublicationAct:
        row = self._conn.execute(
            """
            SELECT id, scope_id, act, kind, content, subject, anchors, withdraws,
                   "trigger", proposer_scope_id, proposer_skill, proposer_session_id,
                   proposer_ts, created_at, origin_scope_id, relay_scope_id, relay_item_id,
                   restores, restored_by, acknowledged
            FROM publication_acts WHERE id = ?
            """,
            (act_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Publication act not found: {act_id!r}")
        return _publication_act_from_row(row)

    def find_publication_acts_by_trigger(self, trigger_id: str) -> list[PublicationAct]:
        """Return every publication act, in ANY scope, whose ``trigger`` is *trigger_id*.

        Unlike :meth:`list_publication_acts` (one scope's own acts), this
        reads ACROSS scopes — what a restore act's relay cascade needs to
        find every relay withdrawal a given item's own withdrawal caused
        (:func:`~strata.publication._cascade_withdraw_relays` sets ``trigger``
        to the upstream item's own id at every hop), reconstructed from the
        record rather than scanned from today's live publications, which no
        longer hold what was withdrawn.
        """
        rows = self._conn.execute(
            """
            SELECT id, scope_id, act, kind, content, subject, anchors, withdraws,
                   "trigger", proposer_scope_id, proposer_skill, proposer_session_id,
                   proposer_ts, created_at, origin_scope_id, relay_scope_id, relay_item_id,
                   restores, restored_by, acknowledged
            FROM publication_acts
            WHERE "trigger" = ?
            ORDER BY created_at ASC, rowid ASC
            """,
            (trigger_id,),
        ).fetchall()
        return [_publication_act_from_row(row) for row in rows]

    def mark_withdraw_restored(self, *, withdraw_act_id: str, restore_act_id: str) -> None:
        """Stamp *withdraw_act_id* with the id of the ``restore`` act that reversed it.

        Idempotent: an already-restored withdraw act (``restored_by`` already
        set) is left unchanged rather than overwritten — a withdraw act is
        restored at most once; a second restore attempt is a structural error
        the caller checks before getting here, not papered over silently.
        """
        self._conn.execute(
            """
            UPDATE publication_acts
            SET restored_by = ?
            WHERE id = ? AND restored_by IS NULL
            """,
            (restore_act_id, withdraw_act_id),
        )
        self._conn.commit()

    def acknowledge_withdraw(self, withdraw_act_id: str) -> None:
        """Mark *withdraw_act_id* reviewed and kept withdrawn (the Console's
        "keep withdrawn" action) — hides it from the "to review" filter
        without restoring it. Idempotent."""
        self._conn.execute(
            "UPDATE publication_acts SET acknowledged = 1 WHERE id = ?",
            (withdraw_act_id,),
        )
        self._conn.commit()

    def record_publication_judgment(
        self,
        *,
        act_id: str,
        decision: Literal["accept", "decline"],
        judged_by: str,
        reasoning: str | None = None,
        relations: Sequence[Mapping[str, Any]] = (),
    ) -> PublicationJudgment:
        """Record the scope-manager's verdict on a publish/withdraw act.

        Only one judgment is allowed per act; a second call raises an
        ``IntegrityError`` (UNIQUE constraint on ``act_id``). Never called
        for a mechanically propagated withdrawal (ADR 0007 D3) — that act
        carries a ``trigger`` instead and gets no judgment row.

        Args:
            act_id:    The publication act being judged.
            decision:  ``'accept'`` or ``'decline'``.
            judged_by: Identifier of the judging authority (``"scope-manager"``
                       for the normal judged path).
            reasoning: Optional free-text rationale.
            relations: The #243 relation re-ask outcomes that fed this verdict, written in the
                       same transaction (keyed by *act_id*, accepted or declined alike).

        Returns:
            The newly recorded :class:`PublicationJudgment`.

        Raises:
            sqlite3.IntegrityError: If *act_id* does not exist (FK) or
                already has a judgment (UNIQUE).
        """
        judgment_id = _new_publication_judgment_id()
        with self._conn:  # one transaction: the judgment and the relation rows it rests on
            self._conn.execute(
                """
                INSERT INTO publication_judgments (id, act_id, decision, judged_by, reasoning)
                VALUES (?, ?, ?, ?, ?)
                """,
                (judgment_id, act_id, decision, judged_by, reasoning),
            )
            self._insert_relation_calls(relations, act_id=act_id)
        return self._fetch_publication_judgment(judgment_id)

    def get_publication_judgment(self, act_id: str) -> PublicationJudgment | None:
        """Return the judgment for *act_id*, or ``None`` if unjudged (or mechanical)."""
        row = self._conn.execute(
            """
            SELECT id, act_id, decision, judged_by, reasoning, created_at
            FROM publication_judgments WHERE act_id = ?
            """,
            (act_id,),
        ).fetchone()
        if row is None:
            return None
        return PublicationJudgment(**dict(row))

    def list_publication_judgments(self, *, scope_id: str) -> list[PublicationJudgment]:
        """Return all publication judgments for acts belonging to *scope_id*."""
        rows = self._conn.execute(
            """
            SELECT j.id, j.act_id, j.decision, j.judged_by, j.reasoning, j.created_at
            FROM publication_judgments j
            JOIN publication_acts a ON j.act_id = a.id
            WHERE a.scope_id = ?
            ORDER BY j.created_at ASC
            """,
            (scope_id,),
        ).fetchall()
        return [PublicationJudgment(**dict(row)) for row in rows]

    def _fetch_publication_judgment(self, judgment_id: str) -> PublicationJudgment:
        row = self._conn.execute(
            """
            SELECT id, act_id, decision, judged_by, reasoning, created_at
            FROM publication_judgments WHERE id = ?
            """,
            (judgment_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Publication judgment not found: {judgment_id!r}")
        return PublicationJudgment(**dict(row))

    # ------------------------------------------------------------------
    # Publication judgment attempts (failed judge_publication() events —
    # the publication-side mirror of judgment_attempts)
    # ------------------------------------------------------------------

    def record_publication_judgment_attempt(
        self,
        *,
        act_id: str,
        error_class: str,
        message: str | None = None,
        outcome: Literal["judge_failed"] | None = None,
    ) -> PublicationJudgmentAttempt:
        """Record a failed ``judge_publication()`` call as an event on the act.

        This is an event, never a verdict — the ``publication_judgment_attempts``
        table has no decision column, so a failure can never be mistaken for an
        ``accept``/``decline``. Append-only — an act may accumulate several
        attempts.

        Args:
            act_id:       The publication act whose judgment failed.
            error_class:  The failing exception's class name.
            message:      Optional free-text detail (the exception message).
            outcome:      :data:`JUDGE_FAILED` to mark this attempt as the end
                          of the judge run — mechanical, no judge involved.
                          ``None`` (the default) records the attempt without
                          claiming the run ended.

        Returns:
            The newly recorded :class:`PublicationJudgmentAttempt`.

        Raises:
            sqlite3.IntegrityError: If *act_id* does not exist (FK), or
                *outcome* is neither ``None`` nor :data:`JUDGE_FAILED` (CHECK).
        """
        attempt_id = _new_publication_judgment_attempt_id()
        self._conn.execute(
            """
            INSERT INTO publication_judgment_attempts (id, act_id, error_class, message, outcome)
            VALUES (?, ?, ?, ?, ?)
            """,
            (attempt_id, act_id, error_class, message, outcome),
        )
        self._conn.commit()
        row = self._conn.execute(
            """
            SELECT id, act_id, error_class, message, attempted_at, outcome
            FROM publication_judgment_attempts WHERE id = ?
            """,
            (attempt_id,),
        ).fetchone()
        return PublicationJudgmentAttempt(**dict(row))

    def list_publication_judgment_attempts(
        self, *, scope_id: str
    ) -> list[PublicationJudgmentAttempt]:
        """Return all publication judgment-attempt events for acts in *scope_id*.

        Joins ``publication_judgment_attempts`` against ``publication_acts`` to
        filter by scope, ordered by ``attempted_at`` ascending.
        """
        rows = self._conn.execute(
            """
            SELECT a.id, a.act_id, a.error_class, a.message, a.attempted_at, a.outcome
            FROM publication_judgment_attempts a
            JOIN publication_acts p ON a.act_id = p.id
            WHERE p.scope_id = ?
            ORDER BY a.attempted_at ASC, a.rowid ASC
            """,
            (scope_id,),
        ).fetchall()
        return [PublicationJudgmentAttempt(**dict(row)) for row in rows]

    def list_publication_act_states(self, *, scope_id: str) -> list[PublicationActState]:
        """Return each publication act's judgment state for *scope_id*.

        The publication-side mirror of :meth:`list_contribution_states`: hosts
        rendering a publication record need to tell "the judge errored on
        this" and "this was never going to be judged" (a mechanically
        propagated withdrawal) apart from "no verdict yet" — deriving that
        from three parallel reads is a join every host would otherwise
        reinvent. Reads only; the record is untouched.
        """
        acts = self.list_publication_acts(scope_id=scope_id)
        judgments = {j.act_id: j for j in self.list_publication_judgments(scope_id=scope_id)}
        attempts_by_act: dict[str, list[PublicationJudgmentAttempt]] = {}
        for attempt in self.list_publication_judgment_attempts(scope_id=scope_id):
            attempts_by_act.setdefault(attempt.act_id, []).append(attempt)

        return [
            _derive_publication_act_state(
                act.id,
                judgments.get(act.id),
                attempts_by_act.get(act.id, []),
                trigger=act.trigger,
            )
            for act in acts
        ]

    # ------------------------------------------------------------------
    # Change events (ADR 0014 D5) — the reactive re-judgement notice: what
    # changed under a scope's memory, and whether a refresh has processed it.
    # ------------------------------------------------------------------

    def append_change_event(
        self,
        *,
        change_id: str,
        contribution_id: str,
        scope_id: str,
        item_id: str,
        kind: str,
        source_scope_id: str | None = None,
        before: str | None = None,
        after: str | None = None,
        hop: int = 0,
        claim_id: str | None = None,
    ) -> ChangeEvent:
        """Append the structured half of an input-change notice (ADR 0014 D5).

        The notice itself is *contribution_id* — a ``subject="manager-refresh"``
        contribution already appended to *scope_id*'s record, which is what
        makes the notice permanent, auditable and readable by the judge. This
        row is the same event in machine-readable form.

        Args:
            change_id:       The independent input change this event belongs
                             to. Every change derived from processing it
                             inherits this id (ADR 0014 D4) — it is what
                             bounds a wave, so it is passed in by the writer
                             that minted it, never generated here.
            contribution_id: The ``manager-refresh`` contribution carrying
                             this event's payload.
            scope_id:        The affected scope — the one that must refresh.
            source_scope_id: The scope the changed item came FROM. A
                             different fact from *scope_id* and not derivable
                             from it — an item id does not name its holder —
                             and what the perspective's ``input_changes``
                             section renders as "because X changed". ``None``
                             only for a caller that genuinely has no source.
            item_id:         The input item that changed.
            kind:            What happened to it.
            before/after:    The item's previous and current state. Either may
                             be ``None``: an addition has no before, a
                             withdrawal no after.
            hop:             Derived hops from the originating change, for ADR
                             0014 D4's backstop budget.
            claim_id:        The corrected claim's own id (migration 0021),
                             for ``kind in ("claim_corrected", "claim_restored")``
                             only — ``None`` for every other kind.

        Returns:
            The newly appended :class:`ChangeEvent`, unprocessed.

        Raises:
            sqlite3.IntegrityError: If *contribution_id* does not exist (FK) —
                an event whose notice nobody can read is not a notice.
        """
        event_id = self._insert_change_event(
            change_id=change_id,
            contribution_id=contribution_id,
            scope_id=scope_id,
            source_scope_id=source_scope_id,
            item_id=item_id,
            kind=kind,
            before=before,
            after=after,
            hop=hop,
            claim_id=claim_id,
        )
        self._conn.commit()
        return self._fetch_change_event(event_id)

    def _insert_change_event(
        self,
        *,
        change_id: str,
        contribution_id: str,
        scope_id: str,
        source_scope_id: str | None,
        item_id: str,
        kind: str,
        before: str | None,
        after: str | None,
        hop: int,
        processed: bool = False,
        awaiting_show: bool = False,
        claim_id: str | None = None,
    ) -> str:
        """INSERT one change-event row and return its id. Does NOT commit.

        *processed* stamps ``processed_at`` at birth, for an event that must
        be recorded but must never be drained (ADR 0014 D4: the scope has
        already refreshed for this change id, or the hop budget is spent).

        *awaiting_show* marks the row a self-notice and leaves ``shown_at``
        NULL — the one event that is a notice to READERS rather than a refresh
        trigger — a scope's own
        retraction (ADR 0014 D1 as amended, issue #197). Every other row is
        stamped shown at birth: its delivery is the read that drains it, so a
        second lifecycle would only be state nothing consults.
        """
        event_id = _new_change_event_id()
        self._conn.execute(
            """
            INSERT INTO change_events
            (id, change_id, contribution_id, scope_id, source_scope_id, item_id, kind,
             before, after, hop, processed_at, self_notice, shown_at, claim_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    CASE WHEN ? THEN datetime('now') ELSE NULL END,
                    ?,
                    CASE WHEN ? THEN NULL ELSE datetime('now') END,
                    ?)
            """,
            (
                event_id,
                change_id,
                contribution_id,
                scope_id,
                source_scope_id,
                item_id,
                kind,
                before,
                after,
                hop,
                # Same stamp shape mark_change_event_processed writes, so a
                # born-processed event is indistinguishable from a drained one
                # — except for `shown_at`, which is what tells the two apart:
                # a self-notice still owes its readers a delivery (#197).
                processed,
                awaiting_show,
                awaiting_show,
                claim_id,
            ),
        )
        return event_id

    def append_change_notice(
        self,
        *,
        scope_id: str,
        content: str,
        contributor: ContributorRef,
        change_id: str,
        source_scope_id: str | None,
        item_id: str,
        kind: str,
        before: str | None = None,
        after: str | None = None,
        hop: int = 0,
        processed: bool = False,
        awaiting_show: bool = False,
        claim_id: str | None = None,
    ) -> tuple[Contribution, ChangeEvent]:
        """Append a change notice — both halves of one event — atomically.

        ADR 0014 D5 makes the notice of an input change ONE thing with two
        shapes: a ``subject="manager-refresh"`` contribution in the affected
        scope's record (permanent, auditable, and the judge's input on the
        refresh) and the :class:`ChangeEvent` row that is the same event
        machine-readable. Writing them as two separate appends allowed a
        half-written notice: a contribution nothing would ever judge, because
        the drain finds work through ``change_events``, or an event whose
        notice nobody can read. Both INSERTs go in one transaction here, so a
        reader finds both or neither.

        Args:
            scope_id:        The affected scope — the notice lands in ITS
                             record and the event names it as needing the
                             refresh.
            content:         The rendered change payload (mechanical — no LLM
                             writes it, matching ADR 0013 D4b).
            contributor:     Provenance for the notice contribution.
            change_id:       The wave this event belongs to (ADR 0014 D4).
            source_scope_id: The scope the changed item came FROM.
            item_id:         The input item that changed.
            kind:            What happened to it (the vocabulary migration
                             0011 constrains).
            before/after:    The item's previous and current state.
            hop:             Derived hops from the originating change.
            processed:       Stamp the event processed at birth — recorded,
                             never drained (ADR 0014 D4).
            awaiting_show:   Mark the row a self-notice, ``shown_at`` NULL — a
                             notice to the scope's
                             own readers, composed until a read delivers it
                             (ADR 0014 D1 as amended, issue #197).

        Returns:
            ``(contribution, event)``, the two halves of the notice written.

        Raises:
            sqlite3.Error: Nothing is written — the transaction rolls back,
                so the notice never survives without its event.
        """
        with self._conn:  # one transaction: both rows, or neither
            contribution_id = self._insert_contribution(
                scope_id=scope_id,
                content=content,
                proposed_classification="context",
                subject="manager-refresh",
                supersedes=None,
                contributor=contributor,
            )
            event_id = self._insert_change_event(
                change_id=change_id,
                contribution_id=contribution_id,
                scope_id=scope_id,
                source_scope_id=source_scope_id,
                item_id=item_id,
                kind=kind,
                before=before,
                after=after,
                hop=hop,
                processed=processed,
                awaiting_show=awaiting_show,
                claim_id=claim_id,
            )
        return self._fetch_contribution(contribution_id), self._fetch_change_event(event_id)

    def list_change_events(
        self, *, scope_id: str, unprocessed_only: bool = False
    ) -> list[ChangeEvent]:
        """Return *scope_id*'s change events, oldest first.

        Args:
            scope_id:         The affected scope whose events to read.
            unprocessed_only: When True, return only events no refresh has
                              processed yet — what the drain consumes and what
                              the perspective's ``input_changes`` section
                              carries (ADR 0014 D5/D6). The default returns
                              every event, processed ones included: the record
                              keeps them forever.
        """
        sql = """
            SELECT id, change_id, contribution_id, scope_id, source_scope_id, item_id, kind,
                   before, after, hop, processed_at, created_at, self_notice, shown_at, claim_id
            FROM change_events
            WHERE scope_id = ?
        """
        if unprocessed_only:
            sql += " AND processed_at IS NULL"
        sql += " ORDER BY created_at ASC, rowid ASC"
        rows = self._conn.execute(sql, (scope_id,)).fetchall()
        return [self._with_retirement(ChangeEvent(**dict(row))) for row in rows]

    def _with_retirement(self, event: ChangeEvent) -> ChangeEvent:
        """*event* with the retirement it reports attached, found by its directive id.

        Only a retirement written with a kind (the v1.20 act, a date lapse or a confirmed
        condition) is attached; every other event keeps its shape."""
        if event.kind == "operator_directive_changed":
            if event.after is not None:  # a publish or supersede, not the item leaving
                return event
            retirement = self.operator_retirement_for_item(event.item_id)
            return event if retirement is None else replace(event, retirement=retirement)
        if event.kind not in ("directive_retired", "directive_superseded"):
            return event
        retirement = self.retirement_for_directive(event.item_id, scope_id=event.source_scope_id)
        if retirement is None or retirement.kind is None:
            return event
        return replace(event, retirement=retirement)

    def mark_change_event_processed(self, event_id: str) -> None:
        """Mark *event_id* consumed by a refresh, whatever the verdict (ADR 0014 D5).

        Idempotent: an event already carrying a ``processed_at`` keeps the
        stamp it has, so a re-drained queue never rewrites when a scope was
        actually brought up to date. Unknown ids are a no-op — the drain owns
        the ids it marks, and a missing row is nothing to correct.
        """
        self._conn.execute(
            """
            UPDATE change_events
            SET processed_at = datetime('now')
            WHERE id = ? AND processed_at IS NULL
            """,
            (event_id,),
        )
        self._conn.commit()

    def mark_self_notices_shown(self, *, scope_id: str, contribution_ids: Sequence[str]) -> None:
        """Discharge *scope_id*'s own-retraction notices that a read just delivered.

        The consumption rule for an event that owes a reader rather than a
        refresh (ADR 0014 D1 as amended, issue #197): it is composed into
        ``input_changes`` while ``shown_at`` is NULL, and the read that carried
        it stamps it. One read, one showing — the notice is discharged by being
        delivered, not by being repeated.

        Scoped to the notices actually composed (*contribution_ids*, off the
        perspective the caller is about to return) rather than "everything
        unshown for this scope", so an event written between the composition
        and this call is not marked delivered by a read that never carried it.

        Only a SELF-notice is touched — ``self_notice = 1``, the fact settled
        at the row's birth, never inferred from its other columns. Unknown ids
        are a no-op. Idempotent.
        """
        if not contribution_ids:
            return
        placeholders = ", ".join("?" for _ in contribution_ids)
        self._conn.execute(
            f"""
            UPDATE change_events
            SET shown_at = datetime('now')
            WHERE scope_id = ? AND self_notice = 1 AND shown_at IS NULL
              AND contribution_id IN ({placeholders})
            """,  # noqa: S608 — placeholders only, never interpolated values
            (scope_id, *contribution_ids),
        )
        self._conn.commit()

    def _fetch_change_event(self, event_id: str) -> ChangeEvent:
        row = self._conn.execute(
            """
            SELECT id, change_id, contribution_id, scope_id, source_scope_id, item_id, kind,
                   before, after, hop, processed_at, created_at, self_notice, shown_at, claim_id
            FROM change_events WHERE id = ?
            """,
            (event_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Change event not found: {event_id!r}")
        return ChangeEvent(**dict(row))


# ---------------------------------------------------------------------------
# Row → model helpers
# ---------------------------------------------------------------------------


ENGINE_NOTE_SUBJECT = "change-emission-failed"
"""Subject of a row the engine writes when a change notice could not be delivered.

One string, read only through :func:`is_engine_note`. The writer in
:mod:`strata.change_events` uses this constant; no other site compares it.
"""


def is_engine_note(subject: str | None) -> bool:
    """True when *subject* marks an engine note, not a contribution to judge.

    A ``change-emission-failed`` row records that a notice could not be
    written. It has no verdict by design. Readers of derived contribution
    state use this predicate so the row renders as ``note`` and stays out of
    pending counts. The judge digest does not: its recency window still
    reports the row as ``pending``.
    """
    return collapse(subject) == ENGINE_NOTE_SUBJECT  # both sides on one line (spec 03a)


MANAGER_REFRESH_SUBJECT = "manager-refresh"


def is_refresh_notice(subject: str | None) -> bool:
    """True for a ``manager-refresh`` row: never judged on its own (ADR 0014)."""
    return collapse(subject) == MANAGER_REFRESH_SUBJECT


def judge_queue(
    conn: sqlite3.Connection,
    scope_id: str | None = None,
    *,
    scope_ids: Collection[str] | None = None,
) -> list[sqlite3.Row]:
    """THE answer to "is this contribution waiting for a judge?" (1.24.1): contributions with no
    judgment, not dismissed (#280), whose subject is neither an engine note nor ``manager-refresh``,
    oldest first.

    A refresh row waits in the refresh queue (ADR 0014 pin 4: not a judge outage) or, once
    processed, never gets a verdict by design. *scope_ids*, when given, keeps only the scopes
    that are in fleet.yaml (a caller that could not load the fleet passes ``None``: no filter).
    Each row has ``id``, ``scope_id``, ``created_at``, ``subject`` and ``error_class`` (the last
    attempt's class, or ``None``)."""
    where = "AND c.scope_id = ?" if scope_id else ""
    rows = conn.execute(
        "SELECT c.id, c.scope_id, c.created_at, c.subject, "
        "(SELECT a.error_class FROM judgment_attempts a WHERE a.contribution_id = c.id "
        " ORDER BY a.attempted_at DESC, a.rowid DESC LIMIT 1) AS error_class "
        "FROM contributions c WHERE NOT EXISTS "
        "(SELECT 1 FROM judgments j WHERE j.contribution_id = c.id) AND NOT EXISTS "
        f"(SELECT 1 FROM note_dismissals d WHERE d.contribution_id = c.id) {where} "
        "ORDER BY c.created_at, c.rowid",
        (scope_id,) if scope_id else (),
    ).fetchall()
    return [
        r
        for r in rows
        if not is_engine_note(r["subject"])
        and not is_refresh_notice(r["subject"])
        and (scope_ids is None or r["scope_id"] in scope_ids)
    ]


def engine_note_rejudge_message(contribution_id: str) -> str:
    """The refusal ``strata_rejudge`` raises for an engine note."""
    return (
        f"Contribution {contribution_id} is an engine note (change emission failed), "
        "not a judgment waiting to be taken. strata_rejudge does not judge engine notes."
    )


def _derive_contribution_state(
    contribution_id: str,
    judgment: Judgment | None,
    attempts: list[JudgmentAttempt],
    *,
    subject: str | None = None,
    dismissed_reason: str | None = None,
) -> ContributionState:
    """Derive one contribution's :class:`ContributionState` from its verdict and attempts.

    The single derivation behind every state-carrying read
    (:meth:`RecordStore.list_contribution_states`,
    :meth:`RecordStore.page_record`, :meth:`RecordStore.get_record_entry`), so
    a whole-record read, a page, and a by-id lookup can never disagree about
    what a contribution's state is.
    """
    # A verdict always wins: a contribution that failed twice and was then
    # re-judged successfully is judged, not judge_failed.
    # a dismissal stands over a verdict nothing was applied from (#280)
    if judgment is not None and dismissed_reason is not None and judgment.disposition == "lapsed":
        state: Literal["judged", "judge_failed", "pending", "note", "held", "dismissed"] = (
            "dismissed"
        )
    elif judgment is not None:
        state = "held" if judgment.disposition == "held" else "judged"
    elif is_engine_note(subject):
        state = "note"
    elif dismissed_reason is not None:
        state = "dismissed"
    elif any(a.outcome == JUDGE_FAILED for a in attempts):
        state = "judge_failed"
    else:
        state = "pending"
    last_failure = next(
        (a for a in reversed(attempts) if a.outcome == JUDGE_FAILED),
        None,
    )
    return ContributionState(
        contribution_id=contribution_id,
        state=state,
        decision=judgment.decision if judgment is not None else None,
        failed_attempts=len(attempts),
        error_class=last_failure.error_class if last_failure is not None else None,
        error_message=last_failure.message if last_failure is not None else None,
        failed_at=last_failure.attempted_at if last_failure is not None else None,
        accepted=(
            judgment is not None and standing(judgment.decision, judgment.disposition) is not None
        ),
        disposition=judgment.disposition if judgment is not None else None,
        dismissed_reason=(
            dismissed_reason if judgment is None or judgment.disposition == "lapsed" else None
        ),
    )


def _derive_publication_act_state(
    act_id: str,
    judgment: PublicationJudgment | None,
    attempts: list[PublicationJudgmentAttempt],
    *,
    trigger: str | None,
) -> PublicationActState:
    """Derive one publication act's :class:`PublicationActState`.

    The publication-side mirror of :func:`_derive_contribution_state`, with
    ``trigger`` checked ahead of everything else: a mechanically propagated
    withdrawal (ADR 0007 D3) gets no judgment row and is never attempted BY
    DESIGN, so it must never fall through to ``pending`` — see
    :class:`PublicationActState`.
    """
    if judgment is not None:
        state: Literal["judged", "mechanical", "judge_failed", "pending"] = "judged"
    elif trigger is not None:
        state = "mechanical"
    elif any(a.outcome == JUDGE_FAILED for a in attempts):
        state = "judge_failed"
    else:
        state = "pending"
    last_failure = next(
        (a for a in reversed(attempts) if a.outcome == JUDGE_FAILED),
        None,
    )
    return PublicationActState(
        act_id=act_id,
        state=state,
        decision=judgment.decision if judgment is not None else None,
        failed_attempts=len(attempts),
        error_class=last_failure.error_class if last_failure is not None else None,
        error_message=last_failure.message if last_failure is not None else None,
        failed_at=last_failure.attempted_at if last_failure is not None else None,
    )


@dataclass(frozen=True)
class StandingEvidence:
    """One outcome's evidence toward a memory item's standing (ADR 0017 P1/P2).

    Returned by :func:`standing_evidence` — a LIST of these, never a number. Standing is
    a property of an item, DERIVED from the record every time it is asked for; nothing
    here is stored anywhere (see tests/test_p2_no_migration.py). Deliberately NOT
    computed: any score, count, weight or rank — that reduction is ratification's own
    judgment, reading this evidence directly (ADR 0017 P7), never made here.
    """

    contribution_id: str
    """The outcome contribution's own id — the record's provenance trail starts here."""
    reporter_scope_id: str
    reporter_skill: str | None
    reporter_session_id: str
    reported_at: str
    """The outcome's ``created_at`` — the record's own total order (created_at, rowid)
    is what "preceding" in :attr:`target_replaced`'s docstring refers to."""
    independent_of_source: bool
    """``True`` when the reporter's scope differs from the item's own source scope. A
    scope's own outcome on its own claim still counts in full toward THAT item's
    standing (Concept 8 — independence is a property of the evidence, not of who first
    said the words) — this flag is what ratification (P7) reads to tell the two apart;
    it is never used here to weight or exclude anything."""
    target_replaced: bool
    """``True`` when the ITEM ACTED ON (not this outcome) was later superseded by some
    other accepted contribution. The outcome still appears — it is history, not
    invalidated by what came after — merely marked as preceding the item's replacement."""
    reporter_entitlement_current: bool
    """``True`` unless the reporter's scope can no longer read the item's scope UNDER
    THE FLEET CONFIG AS IT STANDS NOW. P1 checked entitlement once, at write time; the
    record is never rewritten when fleet.yaml changes later, so this is a live check
    against the *current* fleet — re-checked, never assumed, and marking rather than
    silently dropping the evidence when it no longer holds (CEO add)."""
    replaced_kind: Literal["claim_corrected", "claim_superseded"] | None = None
    """ADR 0017 P3/P4: set when THIS outcome's own disposition was failed_corrected or
    failed_superseded **and** the holding scope's CURRENT summary no longer carries the
    target's content verbatim — i.e. the correction actually took, not merely that the
    judge said so (P4: the P3 row alone over-reported "replaced" in the cross-scope
    case, and same-scope whenever #199's backstop had nothing to see). ``None`` means
    either this outcome held, or its correction is still pending
    (:attr:`correction_pending_kind`). Distinct from :attr:`target_replaced`, which
    asks whether the TARGET was replaced by ANYTHING (any accepted contribution's
    ``supersedes``) — an outcome can hold (``replaced_kind is None``) even while its
    target was later replaced by a different, later act (``target_replaced=True``)."""
    correction_pending_kind: Literal["claim_corrected", "claim_superseded"] | None = None
    """ADR 0017 P4: set when this outcome minted a claim_corrected/claim_superseded
    event but the holding scope's CURRENT summary still carries the target's content
    verbatim — a correction reported, the owner not yet acted on it. Never counted as
    :attr:`replaced_kind` until the owner's own summary drops the claim. Derived live,
    the same verbatim substring test #202's condensation signal uses
    (:func:`strata.perspective._context_contributions_absent`, mirrored here to avoid
    a `perspective` -> `record_store` import cycle) — so it shares that test's
    over-approximation: a PARAPHRASE the owner wrote before any correction reads as
    "absent" too, which would read as :attr:`replaced_kind` here even though the owner
    never acted on THIS correction. Not solved; the same direction #202 already
    accepted (over-disclosure, never under)."""


#: How one outcome contribution counts toward its target's standing (ADR 0017 P2/P3/P4).
_READING_EXCLUDED = "excluded"
_READING_HELD = "held"
_READING_REPLACED = "replaced"
_READING_CORRECTION_PENDING = "correction_pending"


def _claim_content_absent(holding_summary_context: str | None, content: str) -> bool:
    """Is *content* no longer present verbatim in *holding_summary_context* (ADR 0017 P4)?

    Mirrors :func:`strata.perspective._context_contributions_absent`'s exact
    normalisation and substring test — duplicated rather than imported, since
    ``perspective`` imports this module and importing back would cycle. Same
    over-approximation, same direction (#202): a PARAPHRASE reads as absent too, so
    this can say "gone" when the owner only paraphrased it before ever seeing this
    correction. Never the reverse — it never says "gone" when the exact bytes are
    still there.
    """
    if holding_summary_context is None:
        return True
    haystack = " ".join(holding_summary_context.split())
    needle = " ".join(content.split())
    return not needle or needle not in haystack


def _outcome_reading(
    judgment: Judgment | None,
    *,
    outcome_itself_superseded: bool,
    claim_event_kind: str | None,
    claim_content_absent: bool,
) -> str:
    """Classify one outcome contribution as excluded, held, replaced, or
    correction_pending (ADR 0017 P3/P4).

    THE RULE (philosopher/CEO ruling, option c', 2026-09-24 — "Ruling on failed
    outcomes (final: option c')"): for an accepted contribution carrying ``acted_on``,
    look for a change event linking IT to its target — a ``claim_corrected`` event, or
    a ``claim_superseded`` event, whose SOURCE is this contribution and whose TARGET is
    ``acted_on`` (:meth:`RecordStore.claim_event_for`, written atomically with the
    judgment by :meth:`RecordStore.record_judgment`'s ``claim_event``).

    - No such event (*claim_event_kind* is ``None``) → ``held`` (corroboration).
    - Such an event exists AND the target's content is gone from the holding scope's
      CURRENT summary (*claim_content_absent*) → ``replaced``; its KIND is read off
      the event by the caller (:func:`standing_evidence`), never re-derived here.
    - Such an event exists but the content is STILL THERE (P4: the cross-scope case,
      where the judge that produced the disposition cannot touch the holding scope at
      all; or same-scope when #199's backstop had nothing in its window to catch) →
      ``correction_pending`` — a correction was reported, the owner has not acted on
      it yet. Never counted as ``replaced`` by assertion.
    - Declined (or pending, or judge-failed — no accepting judgment at all) →
      ``excluded``.

    P1's ``acted_on``+``supersedes`` exclusivity stands: a contribution cannot name its
    own replacement itself. The judge (P3) reads the outcome's content as a
    corroboration, a correction, or a supersession, and the ENGINE (P3's
    ``run_contribution`` wiring) mints the linking event when the disposition is
    failed_corrected/failed_superseded — never a directive target (D6).

    Separately (rule 3, settled before the c/c' debate and unaffected by it): an
    outcome that was ITSELF later superseded or withdrawn drops out entirely —
    *outcome_itself_superseded* — a retracted report is not evidence of anything,
    whether it read as held or replaced.
    """
    if judgment is None or not verdict_admits(judgment.decision):
        return _READING_EXCLUDED
    if outcome_itself_superseded:
        return _READING_EXCLUDED
    if claim_event_kind is None:
        return _READING_HELD
    return _READING_REPLACED if claim_content_absent else _READING_CORRECTION_PENDING


#: #212 (ADR 0016 D3): the two marks a recorded judgment carries when its item is hearsay:
#: the judge's own "Hearsay:" label, and the engine's verified-informant note.
_HEARSAY_MARK_RE = re.compile(r"\bHearsay:|interior assertion: [^\n]*?, informant, admitted")


def is_hearsay_judgment(judgment: Judgment | None) -> bool:
    """Whether *judgment* records its item as hearsay (read from the judgment's own notes)."""
    return judgment is not None and bool(_HEARSAY_MARK_RE.search(judgment.notes or ""))


def standing_evidence(
    record_store: RecordStore, fleet: FleetConfig, item_id: str, *, summary_store: SummaryStore
) -> list[StandingEvidence]:
    """Every outcome contribution's evidence toward *item_id*'s standing (ADR 0017 P2).

    WHAT THIS COMPUTES: for the memory item *item_id*, one :class:`StandingEvidence` per
    contribution that reports an outcome of acting on it (``acted_on == item_id``),
    ACCEPTED (:func:`_outcome_reading` != excluded), read fresh from the record on every
    call. Nothing is stored, counted, or cached — see tests/test_p2_no_migration.py.

    WHAT THIS DELIBERATELY DOES NOT COMPUTE: any score, count, weight, or rank; whether
    the evidence, taken together, is enough to call the item generally trusted or to
    ratify it into a directive — that reduction is ratification's own judgment (ADR 0017
    P7), reading this list directly, never made here.

    RULES, each with its own test in tests/test_p2_standing_evidence.py:

    - Declined, pending, and judge-failed outcomes never appear (:func:`_outcome_reading`).
    - Never on a directive (D6): if *item_id*'s own JUDGMENT (not its proposed
      classification — a context proposal can be accepted as a directive) is
      ``accept_as_directive``, or if it has no accepting judgment at all, this returns
      ``[]`` — nothing to have acted on.
    - An outcome whose TARGET was later superseded by some other accepted contribution
      still appears, marked ``target_replaced=True`` — it is history, not invalidated.
    - An outcome that was ITSELF later superseded (:meth:`RecordStore.is_superseded`)
      drops out entirely — a retracted report is not evidence of anything.
    - An outcome from a scope that can no longer read the item under the CURRENT fleet
      config still appears, marked ``reporter_entitlement_current=False`` (CEO add): P1
      checked entitlement once, at write time, and the record is never rewritten.
    - An outcome whose OWN disposition was failed_corrected/failed_superseded (P3) is
      marked ``replaced_kind`` accordingly, read off its own ``claim_event_for`` row —
      but ONLY once the holding scope's CURRENT summary (*summary_store*) no longer
      carries the target's content verbatim (P4): until then it is marked
      ``correction_pending_kind`` instead, never ``replaced_kind`` by assertion. See
      :attr:`StandingEvidence.correction_pending_kind` for the known over-approximation
      (a paraphrase reads as dropped too, same direction as #202).

    THE CLOSURE THIS RELIES ON (P3): "accepted + acted_on + disposition held means
    held" is true only because P3's judge instruction makes an ``acted_on``
    contribution DECLINE whenever it reports anything other than a clean hold or a
    clean failure (an echo, an ambiguous report, a pending one) — see the plan's P3
    section, "the closure". :func:`_outcome_reading` is the one function that reads
    the disposition off the record.
    """
    target = record_store.get_record_entry(item_id)
    if target is None or target.judgment is None:
        return []
    if standing(target.judgment.decision, target.judgment.disposition) != "context" and (
        target.judgment.decision != "accept_as_context"
    ):
        # accept_as_directive: D6, directives have no standing.
        # decline / (no branch reached — judgment is None handled above): nothing was
        # ever admitted, so there is nothing to have acted on.
        return []

    target_replaced = record_store.is_superseded(item_id)
    # ADR 0017 P4: the HOLDING scope's CURRENT summary — read once, outside the loop,
    # since every outcome on this item shares the same target and the same owner.
    holding_summary = summary_store.read(target.contribution.scope_id)
    holding_context = holding_summary.context if holding_summary is not None else None

    evidence: list[StandingEvidence] = []
    for outcome in record_store.list_outcomes(acted_on=item_id):
        judgment = record_store.get_judgment(outcome.id)
        claim_event = record_store.claim_event_for(outcome.id)
        claim_kind = claim_event.kind if claim_event is not None else None
        reading = _outcome_reading(
            judgment,
            outcome_itself_superseded=record_store.is_superseded(outcome.id),
            claim_event_kind=claim_kind,
            claim_content_absent=_claim_content_absent(
                holding_context, target.contribution.content
            ),
        )
        if reading == _READING_EXCLUDED:
            continue
        # #212 (ADR 0016 D3): hearsay counts for nothing toward the item's standing, and
        # never revives: there is no echo (Concept 8).
        if is_hearsay_judgment(judgment):
            continue
        entitled = _currently_entitled(
            fleet, outcome.contributor.scope_id, target.contribution.scope_id
        )
        evidence.append(
            StandingEvidence(
                contribution_id=outcome.id,
                reporter_scope_id=outcome.contributor.scope_id,
                reporter_skill=outcome.contributor.skill,
                reporter_session_id=outcome.contributor.session_id,
                reported_at=outcome.created_at,
                independent_of_source=(
                    outcome.contributor.scope_id != target.contribution.scope_id
                ),
                target_replaced=target_replaced,
                reporter_entitlement_current=entitled,
                replaced_kind=claim_kind if reading == _READING_REPLACED else None,
                correction_pending_kind=(
                    claim_kind if reading == _READING_CORRECTION_PENDING else None
                ),
            )
        )
    return evidence


def _currently_entitled(fleet: FleetConfig, reporter_scope: str, item_scope: str) -> bool:
    """Whether *item_scope* is within *reporter_scope*'s chain-only entitled surface,
    under *fleet* AS IT STANDS NOW.

    The read-time counterpart of the same check :func:`strata.app.validate_acted_on` runs
    once at write time (duplicated here, not imported: that one is write-boundary
    validation that raises; this one is a read-time predicate for a live re-check, and
    the two-line computation — a scope plus its inter-stratum ancestors — is cheap
    enough that citing it is safer than adding a cross-module dependency for it).
    """
    if fleet.get_scope(reporter_scope) is None:
        return False
    ancestors = fleet.inter_stratum_ancestors(reporter_scope)
    return item_scope in {reporter_scope, *(s.id for s in ancestors)}


def _fleet_proposal_from_row(row: sqlite3.Row) -> FleetChangeProposal:
    data = dict(row)
    data["payload"] = json.loads(data["payload"])
    data["widens_proposer_reach"] = bool(data["widens_proposer_reach"])
    data["changes_proposer_binding"] = bool(data["changes_proposer_binding"])
    return FleetChangeProposal(**data)


def _fleet_structure_act_from_row(row: sqlite3.Row) -> FleetStructureAct:
    data = dict(row)
    data["before_topology"] = json.loads(data["before_topology"])
    data["after_topology"] = json.loads(data["after_topology"])
    details = data.pop("details_json", None)
    data["details"] = None if details is None else json.loads(details)
    data["widens_proposer_reach"] = bool(data["widens_proposer_reach"])
    data["changes_proposer_binding"] = bool(data["changes_proposer_binding"])
    return FleetStructureAct(**data)


def _contribution_from_row(row: sqlite3.Row) -> Contribution:
    """Map a ``sqlite3.Row`` from the contributions table to a :class:`Contribution`."""
    d = dict(row)
    contributor = ContributorRef(
        scope_id=d.pop("contributor_scope_id"),
        skill=d.pop("contributor_skill"),
        session_id=d.pop("contributor_session_id"),
        ts=d.pop("contributor_ts"),
    )
    return Contribution(**d, contributor=contributor)


def _declined_entry_from_row(row: sqlite3.Row) -> DeclinedEntry:
    """Map one row of :meth:`RecordStore.page_declines`'s join to a :class:`DeclinedEntry`."""
    d = dict(row)
    judgment = Judgment(
        id=d.pop("judgment_id"),
        contribution_id=d["id"],
        decision=d.pop("decision"),
        judged_by=d.pop("judged_by"),
        notes=d.pop("notes"),
        created_at=d.pop("judged_at"),
    )
    contributor = ContributorRef(
        scope_id=d.pop("contributor_scope_id"),
        skill=d.pop("contributor_skill"),
        session_id=d.pop("contributor_session_id"),
        ts=d.pop("contributor_ts"),
    )
    contribution = Contribution(**d, contributor=contributor)
    return DeclinedEntry(contribution=contribution, judgment=judgment)


def _recent_contribution_from_row(row: sqlite3.Row) -> RecentContribution:
    """Map a row of the recency-window join to a :class:`RecentContribution`.

    The state derivation mirrors :meth:`RecordStore.list_contribution_states`
    exactly — a verdict always wins, a ``judge_failed`` marker comes next, and
    everything else is ``pending`` — so the two surfaces can never disagree
    about what a contribution's state is.
    """
    d = dict(row)
    decision = d.pop("decision")
    judgment_notes = d.pop("judgment_notes")
    disposition = d.pop("disposition")
    failed_marks = d.pop("failed_marks")
    contributor = ContributorRef(
        scope_id=d.pop("contributor_scope_id"),
        skill=d.pop("contributor_skill"),
        session_id=d.pop("contributor_session_id"),
        ts=d.pop("contributor_ts"),
    )
    if decision is not None:
        state: Literal["judged", "judge_failed", "pending"] = "judged"
    elif failed_marks:
        state = "judge_failed"
    else:
        # Engine notes keep their raw state: judge input, app.py ~567, _render_recent_contributions.
        state = "pending"
    return RecentContribution(
        contribution=Contribution(**d, contributor=contributor),
        state=state,
        decision=decision,
        judgment_notes=judgment_notes,
        disposition=disposition,
    )


def _publication_act_from_row(row: sqlite3.Row) -> PublicationAct:
    """Map a ``sqlite3.Row`` from the publication_acts table to a :class:`PublicationAct`."""
    d = dict(row)
    proposer = ContributorRef(
        scope_id=d.pop("proposer_scope_id"),
        skill=d.pop("proposer_skill"),
        session_id=d.pop("proposer_session_id"),
        ts=d.pop("proposer_ts"),
    )
    anchors_json = d.pop("anchors")
    anchors = json.loads(anchors_json) if anchors_json is not None else None
    trigger = d.pop("trigger")
    d["acknowledged"] = bool(d.pop("acknowledged"))
    return PublicationAct(**d, anchors=anchors, trigger=trigger, proposer=proposer)
