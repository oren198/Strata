"""Perspective composition — the importable library primitive (issue #83, primitive A).

Extracted from ``strata.mcp.server`` (plan item S2.1): perspective
composition — layer ordering, relation labelling, and the synthesized-empty-
summary fallback — used to live only inside the ``strata_read_perspective``
MCP tool, which ADR 0001 documents as "not cleanly importable." Consumers
embedding the engine had no choice but to copy the logic by hand. This
module is now the single place composition lives; ``strata.mcp.server``
delegates to :func:`compose_perspective` after its own entitlement checks.

ADR 0013 (publication as the only sharing channel) is the current shipped
composition rule and amends ADR 0006 D3 and ADR 0007 D4 into one rule:
publication travels one edge, directives travel the whole chain. A
perspective assembles (CONTEXT.md § Perspective):

- The requested scope's own **summary** (directives and context — unchanged;
  a scope's own context still feeds its own judgments and its own choice of
  what to publish).
- Every inter-stratum ancestor's **directives** — full fidelity, full walk,
  root-first — never their context (ADR 0013 D1). A directive binds every
  descendant regardless of depth, so hiding one is a correctness hazard, not
  a privacy feature; context is the scope's own working memory and simply
  stops leaving the scope on its own.
- The **publication** of every scope one edge away from the requested scope:
  its immediate chain parent (``relation="parent_publication"``), and every
  scope it itself references via a reference edge
  (``relation="peer_reference"``) — never a grandparent's publication, and
  never a publication reached only through an ancestor's own reference edge
  (ADR 0013 D2/D3: publication travels exactly one edge, uniformly for chain
  and reference; each stratum is a curation checkpoint, not a pass-through).

Every layer carries ``binding`` — ``True`` for self/ancestor (directive)
layers, ``False`` for every publication layer, wherever it came from — the
honest discriminator ADR 0013's Consequences section names; ``relation``
keeps its existing labels for existing layer kinds and adds
``"parent_publication"`` for the one new layer kind this ADR introduces (a
chain edge's publication delivery is not a reference edge, so it does not
share ``peer_reference``'s label — that would misrepresent its provenance).

ADR 0008 (operator stratum mechanism, #91) lands here too, narrowed by ADR
0013 D5/D7: ``compose_perspective`` gains an optional ``operator_reader`` —
a callable, not a store object, so this module stays free of SQLite/record-
store machinery. For each chain scope (ancestors + self) that has at least
one DIRECTIVE-kind operator item, an operator layer — directives only, never
a ``"context"`` key — is inserted IMMEDIATELY ABOVE that scope's own layer
(ADR 0008 D2). A chain scope whose operator memory is entirely legacy
``context``-kind items (stored before ADR 0013, never rewritten — D7) gets
no operator layer at all: that memory stays on disk but stops composing.
Peer and extra-context layers never get an operator layer: operator memory
binds a *chain*, and a peer's chain is not this reader's to compose.

Issue #202 adds a condensation signal to the self layer: ``condensation``
carries the summary's own mechanical ``condensed`` flag plus, when a
``contribution_reader`` is given, the count of accepted-as-context
contributions whose text no longer appears in the composed context. A reader
cannot otherwise distinguish "condensed away" from "never admitted", and both
owe the same disclosure; the signal is derived from the record and the
summary alone — no judge is consulted.

ADR 0014 D5 (reactive re-judgement, #186, Phase D) adds a top-level
``input_changes`` key: the requested scope's own change events still owed to
a reader — verbatim rows, no prose — via an optional ``change_event_reader``:
the unprocessed ones, the ones this read's own drain just consumed
(``just_processed``, issue #203) and the scope's own undelivered retraction
notices (issue #197). Absent a
reader the key is still present, honestly empty, matching how an unpublished
scope's publication layer reads ``{"items": []}`` rather than being left out.

Vocabulary follows CONTEXT.md verbatim: scope, stratum, perspective, scope
summary, directive, context, chain edge, reference edge, peer reference,
publication, operator, change event.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Protocol, TypeVar

from strata import meaning_check
from strata.change_events import after_for_agents, structure_conflicts
from strata.fleet_config import FleetConfig
from strata.summary_store import Directive, ScopeSummary, SummaryStore


class _OperatorItemLike(Protocol):
    """Structural shape ``compose_perspective`` needs from an operator item.

    A lightweight protocol rather than importing :class:`strata.operator.OperatorItem`
    directly — this module composes perspectives from a reader callable, not
    from ``strata.operator`` or any record-store machinery (ADR 0008 D2).
    """

    id: str
    kind: str
    content: str
    subject: str | None
    created_at: str


#: Reads the current operator memory attached at one scope. Returns an empty
#: sequence for a scope with no operator memory. See
#: :func:`strata.operator.read_operator_layer` for the canonical implementation
#: — callers typically pass ``functools.partial(read_operator_layer, summaries_dir=...)``.
OperatorReader = Callable[[str], Sequence[_OperatorItemLike]]


class _PublishedItemLike(Protocol):
    """Structural shape ``compose_perspective`` needs from a published item.

    A lightweight protocol rather than importing
    :class:`strata.publication.PublishedItem` directly — same rationale as
    ``_OperatorItemLike`` above.
    """

    id: str
    kind: str
    content: str
    subject: str | None
    anchors: list[str]
    published_at: str
    origin_scope_id: str | None
    relay_scope_id: str | None
    relay_item_id: str | None


#: Reads the current published items for one scope (ADR 0007 D1/D4). Returns
#: an empty sequence for a scope that has published nothing yet — the
#: honestly empty face. See :func:`strata.publication.read_publication` for
#: the canonical implementation — callers typically pass
#: ``functools.partial(read_publication, summaries_dir=...)``.
PublicationReader = Callable[[str], Sequence[_PublishedItemLike]]


class _ChangeEventLike(Protocol):
    """Structural shape ``compose_perspective`` needs from a change event.

    A lightweight protocol rather than importing
    :class:`strata.record_store.ChangeEvent` directly — same rationale as
    ``_OperatorItemLike``/``_PublishedItemLike`` above: this module composes
    from reader callables, not from ``strata.record_store`` machinery.
    """

    id: str
    change_id: str
    source_scope_id: str | None
    item_id: str
    kind: str
    before: str | None
    after: str | None
    contribution_id: str
    processed_at: str | None
    created_at: str
    self_notice: int
    shown_at: str | None


#: Reads one scope's change events (ADR 0014 D5) — the reactive
#: re-judgement notice, oldest first, UNPROCESSED AND PROCESSED alike:
#: ``compose_perspective`` itself is what filters to unprocessed (never trust
#: the reader to have done it). Called with the scope id being composed.
#: See :func:`strata.record_store.RecordStore.list_change_events` for the
#: canonical implementation — callers typically pass
#: ``functools.partial(record_store.list_change_events, unprocessed_only=False)``
#: or the plain bound method; either is safe against this filter.
ChangeEventReader = Callable[[str], Sequence[_ChangeEventLike]]


class _ContributionLike(Protocol):
    """Structural shape ``compose_perspective`` needs from a contribution.

    The condensation count (issue #202) compares ``content`` against the composed
    context; the context-ids list (ADR 0017 P1b) additionally needs ``id`` — the id an
    agent can pass back as ``acted_on``. A lightweight protocol for the same reason as
    the readers above: this module never imports :mod:`strata.record_store`.
    """

    id: str
    content: str


#: Reads the contributions one scope had accepted INTO its context (issue
#: #202) — judgment decision ``accept_as_context``, in any order. See
#: :meth:`strata.record_store.RecordStore.list_accepted_context_contributions`
#: for the canonical implementation; callers typically pass a small closure
#: over the bound method's keyword-only ``scope_id``.
ContributionReader = Callable[[str], Sequence[_ContributionLike]]


def _normalised(text: str) -> str:
    """Collapse *text*'s whitespace runs to single spaces, for the verbatim test.

    "Verbatim" is judged after this normalisation so that a context which
    merely re-wrapped an admitted paragraph is not reported as having dropped
    it. Nothing else is normalised — case, punctuation and wording must still
    match exactly.
    """
    return " ".join(text.split())


#: ADR 0017 P1b: the label is a deterministic TRUNCATION of the content, never an LLM
#: summary — the same content every time, for the same reason the condensation count is
#: mechanical (issue #202): nothing here may vary call to call or cost a judge call.
_CONTEXT_ITEM_LABEL_MAX_WORDS = 8


def _context_item_label(content: str, *, max_words: int = _CONTEXT_ITEM_LABEL_MAX_WORDS) -> str:
    """The first *max_words* words of *content*, joined by single spaces.

    Truncated content is marked with a trailing ellipsis so a reader can tell a label
    from a short contribution's full content at a glance. Exactly *max_words* words is
    NOT truncated (no accepted contribution is ever exactly at the boundary in a way
    that matters — the cap is on what is SHOWN, not a claim about what the full content
    says).
    """
    words = content.split()
    if len(words) <= max_words:
        return " ".join(words)
    return " ".join(words[:max_words]) + "\u2026"


def _present_context_items(context: str, contributions: Sequence[_ContributionLike]) -> list[dict]:
    """The accepted context contributions still findable, verbatim, in *context* (ADR
    0017 P1b) — each as ``{"id": ..., "label": ...}``, in *contributions*' own order.

    Reuses :func:`_context_contributions_absent`'s exact presence test (issue #202): an
    agent must never be offered an id for material that was condensed away, since acting
    on an id it cannot actually see defeats the reference (P1's own entitlement rule:
    "you can act on what you may read" — here, what you were actually SHOWN). Paraphrase
    still over-counts as absent here too, for the same reason condensation does: a
    substring test cannot tell a paraphrase from a deletion, and omitting the id is the
    safe direction, never fabricating one for text the agent cannot verify appears.
    """
    haystack = _normalised(context)
    items: list[dict] = []
    for contribution in contributions:
        needle = _normalised(contribution.content)
        if needle and needle in haystack:
            items.append(
                {"id": contribution.id, "label": _context_item_label(contribution.content)}
            )
    return items


_ContribT = TypeVar("_ContribT", bound=_ContributionLike)


def present_context_contributions(
    context: str, contributions: Sequence[_ContribT]
) -> list[_ContribT]:
    """The *contributions* still findable, verbatim, in *context* — the objects
    themselves, not just ids/labels (ADR 0017 P6 part 2's own need: the caller
    wants each one's full record, not only what :func:`_present_context_items`
    exposes to a judge). Same substring test as :func:`_present_context_items`;
    the same over-approximation applies in the OTHER direction here — a
    contribution the judge paraphrased into the context reads as absent, not
    present, so a paraphrased-but-kept item is under-selected as "examined"
    rather than over-selected, the safe direction for a naming instruction
    the engine never enforces.
    """
    haystack = _normalised(context)
    return [c for c in contributions if (needle := _normalised(c.content)) and needle in haystack]


def _context_contributions_absent(context: str, contributions: Sequence[_ContributionLike]) -> int:
    """Count *contributions* whose text no longer appears verbatim in *context* (issue #202).

    Mechanical and deliberately over-approximate: a contribution the
    scope-manager admitted and then PARAPHRASED into the context counts as
    absent, because a substring test cannot tell a paraphrase from a
    deletion. Over-counting is the safe direction — the reader is told that
    at most this much may have been condensed away, never that nothing was.
    It also counts material that left for some other reason (a later
    amendment superseding it); the count discloses that the context is not
    the whole of what was accepted, it does not audit why.

    Contributions with empty text are skipped: they assert nothing whose
    absence could be observed.
    """
    haystack = _normalised(context)
    return sum(
        1
        for contribution in contributions
        if (needle := _normalised(contribution.content)) and needle not in haystack
    )


def dropped_context_contribution_ids(
    previous_context: str | None,
    new_context: str,
    contributions: Sequence[_ContributionLike],
) -> list[str]:
    """Ids of *contributions* present verbatim in *previous_context* but absent from
    *new_context* — the #202 condensation signal, per item rather than only counted
    (ADR 0017 P6 part 1).

    Same substring test and same over-approximation as
    :func:`_context_contributions_absent` (a paraphrase reads as dropped too, the
    safe direction): this is deliberately the identical test, applied twice — once
    against the OLD context to find what was there to begin with, once against the
    NEW to find what left. ``previous_context is None`` (no summary on disk yet)
    returns ``[]``: a first write drops nothing, it admits (mirrors
    :func:`~strata.summary_store.derive_condensed`'s own "None is not a
    shortening").
    """
    if previous_context is None:
        return []
    before_haystack = _normalised(previous_context)
    after_haystack = _normalised(new_context)
    dropped: list[str] = []
    for contribution in contributions:
        needle = _normalised(contribution.content)
        if needle and needle in before_haystack and needle not in after_haystack:
            dropped.append(contribution.id)
    return dropped


def change_event_dict(event: _ChangeEventLike) -> dict:
    """Verbatim ``input_changes`` entry for one change event (ADR 0014 D5).

    Public because ``strata_bind`` renders the events ITS drain consumed in
    exactly this shape (issue #203) without composing a perspective: one
    renderer, so the two surfaces cannot drift into two shapes of the same
    notice.

    No prose, no derived fields — the same event the drain will process,
    machine-readable. ``scope_id`` is left out: it is always the requested
    scope (the caller already knows which perspective it asked for).

    ``source_scope_id`` is the scope the changed item came FROM — the
    provenance the reader needs to weigh the change (ADR 0013 D4c: origin is
    information, not permission).
    """
    return {
        "change_id": event.change_id,
        "source_scope_id": event.source_scope_id,
        "item_id": event.item_id,
        "kind": event.kind,
        "before": event.before,
        "after": after_for_agents(event.kind, event.after),
        "created_at": event.created_at,
        "contribution_id": event.contribution_id,
        **_retirement_part(event),
    }


def _retirement_part(event: _ChangeEventLike) -> dict:
    """The ``retirement`` entry of a ``directive_retired`` notice: label ("retired" for a
    release, "retracted" for a correction), the authority's notice, kind and cause. Absent
    for every other event, so their shape is unchanged. One path, two labels: nothing else
    about a release and a retraction differs."""
    retirement = getattr(event, "retirement", None)
    if retirement is None:
        return {}
    from strata.forgetting import retirement_notice  # noqa: PLC0415

    return {"retirement": retirement_notice(retirement)}


def _composes_as_input_change(event: _ChangeEventLike, *, scope_id: str) -> bool:
    """Is *event* still owed to this scope's readers (ADR 0014 D5)?

    Unprocessed means a refresh is still owed and the notice with it. The one
    processed event that still composes is a SELF-notice — the scope's own
    retraction (issue #197), which owes no refresh at all (its own judge wrote
    it) and so is born processed, but owes its readers one delivery: the row
    says it is one, and carries ``shown_at is None`` until a read hands it
    over.
    """
    if event.processed_at is None:
        return True
    return bool(event.self_notice) and event.shown_at is None


def _publication_item_dict(item: _PublishedItemLike) -> dict:
    """Verbatim item dict for a parent_publication/peer_reference layer's payload.

    Carries republication provenance (ADR 0013 D4/D4b/D4c): when *item* is a
    relay (``origin_scope_id`` set), the dict also carries ``origin_scope_id``,
    ``relay_scope_id``, and ``relay_item_id`` — the "according to X, via Y"
    attribution a reader needs to tell a relayed claim from the publishing
    scope's own. A non-relayed item's dict is exactly the original shape, no
    invented keys — the same discipline :func:`_render_publication` in
    :mod:`strata.publication` already follows for the on-disk artifact.
    """
    item_dict = {
        "id": item.id,
        "kind": item.kind,
        "content": item.content,
        "subject": item.subject,
        "anchors": list(item.anchors),
        "published_at": item.published_at,
    }
    if item.origin_scope_id is not None:
        item_dict["origin_scope_id"] = item.origin_scope_id
        item_dict["relay_scope_id"] = item.relay_scope_id
        item_dict["relay_item_id"] = item.relay_item_id
    return item_dict


def _operator_directives(items: Sequence[_OperatorItemLike]) -> list[dict]:
    """Filter *items* to directive-kind items, as verbatim item dicts (ADR 0013 D5).

    A stored legacy ``context``-kind operator item (written before ADR 0013)
    stays on disk exactly as it is — it is never rewritten — but it stops
    composing here: the operator layer is directives only. Filtering at this
    serving boundary, not inside :func:`strata.operator.read_operator_layer`,
    is deliberate — that reader is also the read-modify-write path every
    operator write goes through, and filtering there would silently drop the
    stored item from the file on the next write (migration by stealth, the
    thing ADR 0013 D7 forbids).
    """

    def _item_dict(item: _OperatorItemLike) -> dict:
        entry = {
            "id": item.id,
            "content": item.content,
            "subject": item.subject,
            "created_at": item.created_at,
        }
        # v1.20: an operator item written with an end condition shows it; any other item's
        # dict is exactly as before.
        end = getattr(item, "end_condition", None)
        if end is not None:
            entry["ends"] = end.model_dump(exclude_none=True)
        return entry

    return [_item_dict(i) for i in items if i.kind == "directive"]


def _operator_layer(attachment_scope_id: str, directives: list[dict]) -> dict:
    """Build the operator layer dict for *attachment_scope_id* (ADR 0008 D2, ADR 0013 D5).

    Verbatim: item dicts carry exactly ``id``, ``content``, ``subject``,
    ``created_at`` — no rewriting, no summarisation. Directives only — the
    operator's layer collapsed to directives-only (ADR 0013 D5): there is no
    ``"context"`` key at all, honest about the operator having no non-binding
    channel any more. Never a scope summary shape either (an operator layer
    is never part of any scope's summary — ADR 0008 D2).
    """
    return {
        "scope_id": attachment_scope_id,
        "stratum_id": "operator",
        "relation": "operator",
        "binding": True,
        "operator_memory": {"directives": directives},
    }


def _annotate_conflicts(
    summary: dict,
    events: Sequence[_ChangeEventLike],
    inherited_ids: set[str],
    *,
    operator_view: bool = False,
) -> None:
    """ADR 0014 D8 (a): put ``annotation`` on each own directive with an open conflict.

    Derived at read time, no stored flag. A conflict is open while the own
    directive is in *summary* and the inherited one is still among what binds
    the scope (*inherited_ids*), so retiring or superseding either removes it.
    The conflicts come from ``chain_changed`` events' structured payload only
    (:func:`strata.change_events.structure_conflicts`); no text is parsed.
    """
    own_ids = {d["id"] for d in summary.get("directives", [])}
    lines: dict[str, list[str]] = {}
    check_on = meaning_check.enabled()
    confirmed_only = meaning_check.only_confirmed()
    for event in events:
        for conflict in structure_conflicts(event):
            if conflict["own_id"] in own_ids and conflict["inherited_id"] in inherited_ids:
                line, state = conflict["line"], conflict.get("judged")
                if confirmed_only and state != meaning_check.CONTRADICTS:
                    continue
                if check_on and state == meaning_check.FINE:
                    continue
                if operator_view and check_on and state != meaning_check.CONTRADICTS:
                    line = f"{line} ({meaning_check.NOT_CHECKED})"
                bucket = lines.setdefault(conflict["own_id"], [])
                if line not in bucket:
                    bucket.append(line)
    for directive in summary.get("directives", []):
        if directive["id"] in lines:
            directive["annotation"] = " ".join(lines[directive["id"]])


def label_for_operator(composed: dict, scope_id: str, events: Sequence[_ChangeEventLike]) -> None:
    """Rewrite the annotations of *composed*'s own directives as the operator reads them: a pair
    no judge looked at says so (1.27, #331). An agent's read never gets this, and what the read
    measures and estimates is the agent's, so call it after those."""
    inherited_ids: set[str] = set()
    for layer in composed["layers"]:
        if layer["relation"] == "ancestor":
            inherited_ids.update(d["id"] for d in layer["directives"])
        elif layer["relation"] == "operator":
            inherited_ids.update(d["id"] for d in layer["operator_memory"]["directives"])
    for layer in composed["layers"]:
        if layer["relation"] == "self" and layer["scope_id"] == scope_id:
            _annotate_conflicts(layer["summary"], events, inherited_ids, operator_view=True)


def summary_for_scope(scope_id: str, *, summary_store: SummaryStore) -> dict:
    """Return a scope's summary as a plain dict, synthesizing an empty one if none exists on disk.

    The synthesized summary reports ``version=0``/``exists=False`` so it is
    never mistaken for a real first write (``version=1``, ``exists=True``) —
    see :class:`strata.summary_store.ScopeSummary` (issue #59).
    """
    existing = summary_store.read(scope_id)
    if existing is not None:
        return existing.model_dump()
    empty = ScopeSummary(
        scope_id=scope_id,
        directives=[],
        context="",
        updated_at=datetime.now(tz=UTC).isoformat(),
        version=0,
        exists=False,
    )
    return empty.model_dump()


def ancestor_directives(
    scope_id: str,
    *,
    fleet: FleetConfig,
    summary_store: SummaryStore,
) -> list[tuple[str, list[Directive]]]:
    """Walk *scope_id*'s inter-stratum chain root-first and collect what binds it.

    ADR 0015 D2 — one ancestor walk, two consumers. Composition renders each
    pair as that ancestor's own labelled layer (ADR 0013 D1); the scope's
    judge renders the same pairs as its ANCESTOR DIRECTIVES blocks. One
    function, because the judge's view of what binds the scope IS the agent's
    view: two walks would drift, and until this ADR they had — the judge saw
    the immediate parent's summary while composition walked the whole chain,
    so a grandparent's directive bound the scope on the read side and was
    invisible on the judgment side.

    Directives only, never an ancestor's context (ADR 0013 D1), and the
    requested scope's own directives are not in it: a scope's own summary is
    the other half of what binds it, read directly by both consumers.

    Returns:
        ``(ancestor_scope_id, directives)`` pairs, root-first. An ancestor
        with no summary on disk yet contributes an empty list rather than
        being dropped — the chain's shape is not a function of who has
        written yet.
    """
    return [
        (
            ancestor.id,
            list(summary.directives) if (summary := summary_store.read(ancestor.id)) else [],
        )
        for ancestor in fleet.inter_stratum_ancestors(scope_id)
    ]


def perspective_watermark(
    scope_id: str,
    *,
    fleet: FleetConfig,
    summary_store: SummaryStore,
    operator_reader: OperatorReader | None = None,
    change_event_reader: ChangeEventReader | None = None,
) -> str:
    """A short, deterministic string that changes whenever *scope_id*'s
    composed perspective would read differently (issue #234, read signaling).

    Covers every ADR 0014 input change plus a publication-affecting act, from
    the SAME chain :func:`compose_perspective` composes, root-first:

    - *scope_id*'s own summary ``version`` and each inter-stratum ancestor's
      summary ``version`` — the directives-and-context half of what moved
      (an own-scope write by another session, or any ancestor directive
      change).
    - When *operator_reader* is given: for each chain scope (ancestors +
      self), its CURRENT operator item ids (ADR 0008 D2) — a `publish`,
      `supersede`, or `retire` act always changes this set, since every act
      mints a fresh id (``_new_operator_act_id``) even when it restates prior
      content, and a `retire` empties it. No separate query against
      ``operator_acts`` is needed: this is exactly what ``compose_perspective``
      already loads via the same reader.
    - When *change_event_reader* is given: *scope_id*'s own change-event
      count and newest event id (ADR 0014's reactive re-judgement notices,
      publications and claim events included) — called with ``scope_id``
      only, matching :func:`compose_perspective`'s own call, and reading
      EVERY event (processed or not — a processed event still means the
      scope's input changed since this read).

    Mechanical only (#234 §5): no judge is consulted, nothing here is stored
    as memory, and this never gates or triggers a judgment — it only answers
    "would composing *scope_id*'s perspective again read differently now."

    Returns:
        A string with no stability guarantee across engine versions — compare
        it only against a watermark this same engine version produced
        (:class:`~strata.session_state.ScopeReadReceipt`'s own compatibility
        story already treats an absent/mismatched watermark as "no baseline,"
        never a crash).
    """
    scope = fleet.get_scope(scope_id)
    if scope is None:
        raise ValueError(f"Scope not found: {scope_id!r}")
    chain = [*fleet.inter_stratum_ancestors(scope_id), scope]
    parts: list[str] = []
    for s in chain:
        summary = summary_store.read(s.id)
        parts.append(f"{s.id}:v{summary.version if summary is not None else 0}")
    if operator_reader is not None:
        for s in chain:
            items = operator_reader(s.id)
            marker = ",".join(item.id for item in items) if items else "-"
            parts.append(f"op:{s.id}:{marker}")
    if change_event_reader is not None:
        events = list(change_event_reader(scope_id))
        marker = events[-1].id if events else "-"
        parts.append(f"ce:{scope_id}:{len(events)}:{marker}")
    return "|".join(parts)


def perspective_changed_since(
    watermark: str | None,
    scope_id: str,
    *,
    fleet: FleetConfig,
    summary_store: SummaryStore,
    operator_reader: OperatorReader | None = None,
    change_event_reader: ChangeEventReader | None = None,
) -> bool:
    """True if *scope_id*'s perspective would compose differently now than it
    did when *watermark* was recorded (issue #234).

    Cheap: the same small reads :func:`perspective_watermark` does, never the
    full :func:`compose_perspective`. ``watermark`` is ``None`` for a read
    recorded before #234 (an old state file, or a receipt this engine version
    never stamped) — there is no baseline to compare, so this reports
    ``False`` (not stale) rather than guessing; the NEXT read of this scope
    records a real baseline.
    """
    if watermark is None:
        return False
    return (
        perspective_watermark(
            scope_id,
            fleet=fleet,
            summary_store=summary_store,
            operator_reader=operator_reader,
            change_event_reader=change_event_reader,
        )
        != watermark
    )


def compose_perspective(
    scope_id: str,
    *,
    fleet: FleetConfig,
    summary_store: SummaryStore,
    extra_context_scopes: Sequence[str] = (),
    operator_reader: OperatorReader | None = None,
    publication_reader: PublicationReader | None = None,
    change_event_reader: ChangeEventReader | None = None,
    just_processed: Sequence[_ChangeEventLike] = (),
    contribution_reader: ContributionReader | None = None,
    review_reader: Callable[[str], Sequence[Mapping[str, str]]] | None = None,
) -> dict:
    """Compose *scope_id*'s perspective: own summary, ancestor directives, one-hop publications.

    A perspective assembles (CONTEXT.md § Perspective): the scope's own
    summary; the **directives** (never the context) of every inter-stratum
    ancestor up to the root, full walk, root-first; and the **publications**
    of the scopes exactly one edge away — the immediate chain parent, and
    every scope this scope itself references (never a grandparent's
    publication, and never one reached only through an ancestor's own
    reference edge — ADR 0013 D2/D3). Layers are ordered root-first:
    ancestor directive layers, then the requested scope's own layer, then
    the parent's publication layer (if any), then referenced-scope
    publication layers (sorted by scope id for deterministic ordering).

    Every layer carries ``relation`` (``"self"``, ``"ancestor"``,
    ``"parent_publication"``, or ``"peer_reference"``) and ``binding``
    (``True`` for self/ancestor layers, ``False`` for every publication
    layer, wherever it came from — ADR 0013's honest discriminator).
    Publication layers are non-binding at any stratum distance or edge type:
    a reference edge two strata up is exactly as non-binding as the
    immediate parent's own publication (ADR 0010 D2 extended by ADR 0013
    D2). References-of-references are not traversed, and an ancestor's own
    reference edges are not this scope's to compose — only ``scope_id``'s
    own outgoing reference edges count (one hop, per
    ``FleetConfig.references_from``).

    Publication layer payload (ADR 0013 D2/D3, superseding the ADR 0007 D4
    peer-summary fallback — there is exactly one composition rule now, no
    compatibility path):

    - When *publication_reader* is given, the parent's layer and each
      referenced-scope layer carry ``"publication": {"items": [<item dicts:
      id, kind, content, subject, anchors, published_at>]}`` — that scope's
      CURRENT published items, verbatim, and NO ``"summary"`` key. A source
      that has published nothing gets ``{"items": []}`` — the honestly empty
      face stays visible (composition is provenance-preserving even when
      empty: "you reference this scope; it publishes nothing" is itself
      information). Never the source's internal summary — publishing is a
      judged act distinct from internal acceptance (ADR 0007 D2), and
      composing raw internal memory into a reader who never judged it for
      export is exactly what this ADR ends for every one-hop edge, chain or
      reference alike.
    - When *publication_reader* is ``None``, no ``parent_publication`` or
      ``peer_reference`` layer is composed at all — there is no legacy
      full-summary fallback (ADR 0013 D7: one composition rule, not two
      running side by side).

    If a chain scope has no summary on disk yet, its own/ancestor layer is
    still included with an honestly empty payload so the structure stays
    visible; a self layer's synthesized summary reports ``version=0``/
    ``exists=False`` rather than looking like a real first write (issue #59).

    Args:
        scope_id: The scope for which to build the perspective. Must exist
            in *fleet*.
        fleet: The loaded fleet configuration to compose against.
        summary_store: The store to read scope summaries from.
        extra_context_scopes: Zero or more additional scope ids to compose as
            context-only layers, appended after the peer layers (sorted by
            scope id), each with ``relation: "extra_context"`` and
            ``binding: False``. Additive, library-only surface (issue #83)
            for consumers that need to compose in scopes beyond the chain
            and its referenced peers; the MCP server does not use it — every
            entry must exist in *fleet* or the whole call raises.
        operator_reader: ADR 0008 D2, narrowed by ADR 0013 D5. When given,
            called once per chain scope (ancestors + self) with that scope's
            id; for each chain scope with at least one DIRECTIVE-kind
            operator item, an operator layer — ``{scope_id, stratum_id:
            "operator", relation: "operator", binding: True, operator_memory:
            {directives}}`` with VERBATIM item dicts, no ``"context"`` key —
            is inserted immediately above that chain scope's own layer. A
            scope whose operator memory is entirely legacy ``context``-kind
            items gets no operator layer. Peer and extra-context layers
            never get an operator layer. ``None`` (the default) composes
            zero operator layers.
        publication_reader: ADR 0013 D2/D3. When given, called once for the
            chain parent (if any) and once per scope this scope itself
            references, each producing a ``{"publication": {"items":
            [...]}}`` layer (see above). Does NOT affect
            ``extra_context_scopes`` layers, which always carry a full
            summary regardless — that parameter is a distinct,
            operator-sanctioned hosting surface (issue #83), never a
            publication-carrying edge. ``None`` (the default) composes zero
            publication layers.
        change_event_reader: ADR 0014 D5. When given, called once with
            *scope_id* and expected to return that scope's change events
            (processed or not — this function itself filters to
            ``processed_at is None``, oldest first by ``created_at``, never
            trusting the reader to have filtered). Each becomes a verbatim
            ``input_changes`` entry (see :func:`change_event_dict`) — the
            reactive re-judgement notice, never prose. A processed event
            never appears, however the reader ordered or filtered its
            results — with ONE exception, and it is exception by construction
            rather than by trust: a row the store marks a SELF-notice whose
            ``shown_at`` is still ``None``. That is the
            scope's own retraction (ADR 0014 D1 as amended, issue #197) —
            born processed because its own judge wrote it and no refresh is
            owed, composed until one read delivers it to the scope's readers.
            Stamping it delivered is the CALLER's job; composing writes
            nothing. ``None`` (the default) makes ``input_changes`` an
            honestly empty list, present but empty — the same discipline as
            an unpublished scope's ``{"items": []}``.
        just_processed: ADR 0014 D5, issue #203. The change events the
            caller's drain processed on THIS read, composed alongside the
            unprocessed ones and deduplicated by event id. Without them the
            reader whose read paid for the refresh is the one reader never
            told what changed: the drain marks the events processed and the
            filter above then hides exactly those. Notice is immediate; only
            absorption is deferred.
        contribution_reader: Issue #202, extended by ADR 0017 P1b. When given, called
            ONCE with *scope_id* and expected to return the contributions that scope
            judged ``accept_as_context``; feeds both self-layer disclosures from that
            one call. ``condensation.context_contributions_absent`` is how many no
            longer appear verbatim in the composed context (see
            :func:`_context_contributions_absent` — paraphrase over-counts).
            ``context_items`` is the ids-and-labels list of the ones that DO still
            appear (see :func:`_present_context_items`) — what an agent may pass back
            as ``acted_on``. ``None`` (the default) leaves the count ``None`` — honestly
            "not computed", never a misleading ``0`` — and ``context_items`` ``None``
            too, while ``condensation.condensed`` is present either way, since it comes
            from the summary itself.

    Returns:
        ``{scope_id: <requested>, layers: [{scope_id, stratum_id, relation,
        binding, summary | directives | publication | operator_memory}],
        _layers_count: N, input_changes: [...]}`` ordered root-first:
        ancestor directive layers, self, the parent's publication layer (if
        any), sorted referenced-scope publication layers, then sorted
        extra-context layers. The self layer additionally carries
        ``"condensation": {"condensed": bool, "context_contributions_absent":
        int | None}`` — the issue #202 disclosure that material may have been
        condensed away rather than never admitted; both halves are mechanical
        and over-approximate, and over-counting is COMMON in practice, not
        rare — live condensation is usually a REWORDING of a still-standing
        claim, not a deletion, and a verbatim-substring test cannot tell the
        two apart — and ``"context_items": [{"id": str, "label":
        str}] | None`` (ADR 0017 P1b): the accepted context contributions
        still findable, verbatim, in this layer's own ``context`` text, each
        with a deterministic (never LLM-generated) label truncated to at most
        8 words. ``None`` without a *contribution_reader*, exactly like
        ``context_contributions_absent`` — the same reader backs both, called
        once. These are the ids an agent can pass back as
        ``strata_contribute``'s ``acted_on`` — never an id for material this
        layer no longer shows, reusing #202's own presence test so the two
        disclosures can never disagree about what "still there" means.
        Self/extra-context layers carry ``"summary"``;
        ancestor layers carry ``"directives"`` (a list of directive dicts)
        and never ``"summary"`` or ``"context"``; publication layers carry
        ``"publication"``. When *operator_reader* is given, an operator
        layer (see above) precedes each chain layer that has at least one
        directive-kind operator item. ``input_changes`` is a top-level key,
        not a layer — it is the input-change notices still owed to this
        scope's readers (ADR 0014 D5), oldest first, always present even when
        empty.

    Raises:
        ValueError: If *scope_id*, or any entry of *extra_context_scopes*, is
            not found in *fleet*.
    """
    scope = fleet.get_scope(scope_id)
    if scope is None:
        raise ValueError(f"Scope not found: {scope_id!r}")

    extra_scopes = []
    for extra_id in extra_context_scopes:
        extra_scope = fleet.get_scope(extra_id)
        if extra_scope is None:
            raise ValueError(f"Scope not found: {extra_id!r}")
        extra_scopes.append(extra_scope)

    # Build the ancestor chain (root-first), then append the requested scope.
    ancestors = fleet.inter_stratum_ancestors(scope_id)
    chain = [*ancestors, scope]
    # ADR 0015 D2: the ONE walk, shared with the judge — composition does not
    # re-derive what binds a scope.
    inherited = dict(ancestor_directives(scope_id, fleet=fleet, summary_store=summary_store))

    # ADR 0014 D8: every event the reader holds for this scope, read once —
    # the structure annotation below needs the processed ones too, and the
    # `input_changes` filter further down needs the same list.
    scope_events = list(change_event_reader(scope_id)) if change_event_reader is not None else []
    inherited_ids: set[str] = {d.id for ds in inherited.values() for d in ds}

    layers = []
    for s in chain:
        if operator_reader is not None:
            directives = _operator_directives(operator_reader(s.id))
            inherited_ids.update(d["id"] for d in directives)
            if directives:
                # ADR 0008 D2: the operator layer sits immediately above its
                # attachment scope's own layer — inserted here, before the
                # chain scope's layer itself is appended below. ADR 0013 D5:
                # a scope whose operator memory is entirely legacy
                # context-kind items yields no directives, hence no layer.
                layers.append(_operator_layer(s.id, directives))
        if s.id == scope_id:
            # Self: unaffected by ADR 0013 — full summary, directives and
            # context alike, still feeds this scope's own judgments.
            self_summary = summary_for_scope(s.id, summary_store=summary_store)
            _annotate_conflicts(self_summary, scope_events, inherited_ids)
            # One call, shared by the condensation count and the context-ids list below
            # (ADR 0017 P1b) — both read the same accepted-context contributions.
            accepted_context = None if contribution_reader is None else contribution_reader(s.id)
            review_notes = list(review_reader(s.id)) if review_reader is not None else []
            layers.append(
                {
                    "scope_id": s.id,
                    "stratum_id": s.stratum_id,
                    "summary": self_summary,
                    "relation": "self",
                    "binding": True,
                    # ADR 0018 D6: the contributing scope's own reviewed items, labelled; absent
                    # when there are none, so a scope without review reads exactly as before.
                    **({"review": review_notes} if review_notes else {}),
                    # Issue #202: the condensation signal rides the self layer
                    # only — it describes THIS scope's own context, the one
                    # payload composition still carries in full.
                    "condensation": {
                        "condensed": self_summary["condensed"],
                        "context_contributions_absent": (
                            None
                            if accepted_context is None
                            else _context_contributions_absent(
                                self_summary["context"], accepted_context
                            )
                        ),
                    },
                    # ADR 0017 P1b: the ids an agent can pass back as `acted_on`, each
                    # with a short deterministic label — only for context still
                    # PRESENT (never an id for material condensed away; see #202's own
                    # presence test, reused verbatim by _present_context_items).
                    "context_items": (
                        None
                        if accepted_context is None
                        else _present_context_items(self_summary["context"], accepted_context)
                    ),
                }
            )
        else:
            # Ancestor (ADR 0013 D1): directives only, full fidelity — never
            # this ancestor's context. No "summary" key at all in this shape.
            layers.append(
                {
                    "scope_id": s.id,
                    "stratum_id": s.stratum_id,
                    "directives": [d.model_dump() for d in inherited.get(s.id, [])],
                    "relation": "ancestor",
                    "binding": True,
                }
            )

    # ADR 0013 D2/D3: publication travels exactly one edge, uniformly for
    # chain and reference edges. The chain parent's publication (one hop via
    # the chain edge) composes first, then this scope's OWN references (one
    # hop via a reference edge) — never an ancestor's own reference, and
    # never a grandparent's publication.
    if publication_reader is not None:
        parent = fleet.inter_stratum_parent(scope_id)
        if parent is not None:
            parent_items = publication_reader(parent.id)
            layers.append(
                {
                    "scope_id": parent.id,
                    "stratum_id": parent.stratum_id,
                    "relation": "parent_publication",
                    "binding": False,
                    "publication": {"items": [_publication_item_dict(i) for i in parent_items]},
                }
            )

        for s in fleet.references_from(scope_id):
            items = publication_reader(s.id)
            layers.append(
                {
                    "scope_id": s.id,
                    "stratum_id": s.stratum_id,
                    "relation": "peer_reference",
                    "binding": False,
                    "publication": {"items": [_publication_item_dict(i) for i in items]},
                }
            )

    # Issue #83 addition: library-only extra context scopes, appended last,
    # sorted by scope id. Never used by the MCP server (which only ever
    # composes a caller's own chain plus its referenced peers).
    for s in sorted(extra_scopes, key=lambda scope: scope.id):
        layers.append(
            {
                "scope_id": s.id,
                "stratum_id": s.stratum_id,
                "summary": summary_for_scope(s.id, summary_store=summary_store),
                "relation": "extra_context",
                "binding": False,
            }
        )

    # ADR 0014 D5: input_changes is a top-level key, not a layer — the
    # scope's own unprocessed change events, oldest first, verbatim. Filtered
    # and sorted HERE rather than trusted from the reader (pin: "processed
    # events never appear" must hold even against a reader that forgot to
    # filter or forgot to order).
    input_changes: list[dict] = []
    if change_event_reader is not None or just_processed:
        events = [e for e in scope_events if _composes_as_input_change(e, scope_id=scope_id)]
        # The events this read's own drain consumed (issue #203). Deduplicated
        # by event id, since a caller may hand over both an unfiltered reader
        # and the drain's own list.
        seen = {e.id for e in events}
        events.extend(e for e in just_processed if e.id not in seen)
        events.sort(key=lambda e: e.created_at)
        input_changes = [change_event_dict(e) for e in events]

    return {
        "scope_id": scope_id,
        "layers": layers,
        "_layers_count": len(layers),
        "input_changes": input_changes,
    }


# ---------------------------------------------------------------------------
# 1.25 A2: delta reads
# ---------------------------------------------------------------------------


#: keys the read adds to a directive (ADR 0014 D8's ``annotation``); never part of what is stored
_READ_TIME_KEYS = frozenset({"annotation"})


def _directive_key(directive: Mapping[str, Any]) -> tuple:
    """A directive's stored fields only: read-time annotations are not a change to it."""
    return tuple(sorted((k, repr(v)) for k, v in directive.items() if k not in _READ_TIME_KEYS))


def _stored(directive: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in directive.items() if k not in _READ_TIME_KEYS}


def _line_diff(old: str, new: str) -> tuple[list[str], list[str]]:
    """Context lines added and removed (a multiset difference, so a repeated line counts).

    ADR 0021 D2 gives context lines ids; this rendered-line diff is what that replaces."""
    remaining = list(old.splitlines())
    added: list[str] = []
    for line in new.splitlines():
        if line in remaining:
            remaining.remove(line)
        else:
            added.append(line)
    return added, remaining


def summary_delta(old: Mapping[str, Any], new: Mapping[str, Any]) -> dict[str, Any]:
    """What changed in a scope's summary between two versions: directives by id (added, changed,
    retired) and context by rendered line (added, removed)."""
    old_by_id = {d["id"]: d for d in old.get("directives", [])}
    new_by_id = {d["id"]: d for d in new.get("directives", [])}
    added, removed = _line_diff(old.get("context", ""), new.get("context", ""))
    return {
        "directives_added": [_stored(d) for i, d in new_by_id.items() if i not in old_by_id],
        "directives_changed": [
            _stored(d)
            for i, d in new_by_id.items()
            if i in old_by_id and _directive_key(d) != _directive_key(old_by_id[i])
        ],
        # the CURRENT read-time conflict text of every own directive that has one (ADR 0014 D8),
        # always given in full: "changed" above means a stored change only
        "annotations": {i: d["annotation"] for i, d in new_by_id.items() if d.get("annotation")},
        "directives_retired": [i for i in old_by_id if i not in new_by_id],
        "context_added": added,
        "context_removed": removed,
    }


def delta_view(
    full: dict,
    *,
    scope_id: str,
    since_version: int,
    snapshot: Callable[[str, int], str | None],
) -> dict:
    """The perspective *full* as a delta since the scope's summary version *since_version*.

    Only the requested scope's own (self) layer is reduced to what changed; ancestor and publication
    layers, ``input_changes`` (the pending notices) and every other key stay in full. Anything that
    cannot be answered as a delta (a future or unknown version, a snapshot already pruned) returns
    *full* untouched with ``delta: false`` and the reason."""
    from strata.summary_store import parse_rendered  # noqa: PLC0415

    self_layer = next((lyr for lyr in full["layers"] if lyr["relation"] == "self"), None)
    current = None if self_layer is None else self_layer.get("summary")

    def fallback(reason: str) -> dict:
        return {**full, "delta": False, "delta_reason": reason}

    if current is None or not current.get("exists", True):
        return fallback("this scope has no summary yet")
    version = current["version"]
    if since_version > version:
        return fallback(f"since_version {since_version} is ahead of the current version {version}")
    if since_version < 1:
        return fallback(f"since_version {since_version} is not a summary version")
    if since_version == version:
        base = current
    else:
        rendered = snapshot(scope_id, since_version)
        if rendered is None:
            return fallback(
                f"version {since_version} is unknown or too old: its snapshot is no longer kept"
            )
        base = parse_rendered(rendered).model_dump()
    layers = []
    for layer in full["layers"]:
        if layer is self_layer:
            reduced = {k: v for k, v in layer.items() if k != "summary"}
            reduced["summary_version"] = version
            reduced["summary_delta"] = summary_delta(base, current)
            layers.append(reduced)
        else:
            layers.append(layer)
    return {
        **full,
        "layers": layers,
        "delta": True,
        "delta_layers": ["self"],
        "base_version": since_version,
        "version": version,
    }
