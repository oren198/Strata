"""The operator stratum — ADR 0008 (Operator Stratum Mechanism), issue #91 / #83B.

The **operator** is the human authority that defines the fleet and from
which all scope authority is delegated (CONTEXT.md § Operator). This module
is the library home for everything the operator does, in the **two distinct
capacities** ADR 0008's Context section names:

1. **Writing the operator stratum** — publishing, superseding, or retiring
   *operator* memory attached above some scope. This exercises the
   operator's own stratum authority, which is not delegated, so it is
   **never judged**: :func:`operator_publish`, :func:`operator_supersede_item`,
   and :func:`operator_retire_item` append to the operator's OWN record
   (``operator_acts`` — :class:`~strata.record_store.OperatorAct`) and
   rewrite the operator's working layer file for the attachment scope. This
   memory composes into perspectives verbatim, as its own labelled layer
   (:mod:`strata.perspective`) — never rewritten by any scope-manager — and
   is rendered to judges as a binding input (:mod:`strata.scope_manager`).

2. **Correcting a scope's native memory** — superseding or retiring an item
   *inside* some scope's own summary, in person, exercising **that scope's**
   authority in place of its standing delegate (the scope-manager). This
   genuinely IS a judgment — made by the operator — so
   :func:`operator_supersede` and :func:`operator_retire` append to the
   *target scope's own record* (a contribution + a ``judged_by="operator"``
   judgment for supersede; a ``retirements`` event for retire) and
   mechanically splice the target scope's summary. No LLM call: a human
   ruling is not raw material for paraphrase.

Same human, two capacities, two records — operator-stratum acts never enter
a scope's record, and scope corrections never enter the operator's own
record (ADR 0008 D1/D4).

An in-person correction (capacity 2) that removes a directive from a scope's
summary is also one of the three ADR 0007 D3 mechanical-propagation choke
points: :func:`operator_supersede` and :func:`operator_retire` call
:func:`strata.publication.propagate_directive_removals` after their splice,
under the same lock, so a published item anchored only to the
superseded/retired directive is withdrawn from that scope's publication with
no LLM in the loop — exactly as it would be for an ordinary contribution
judgment's rewrite (:func:`strata.app._judge_and_record`).

This module also provides :func:`operator_memory_binding` (what operator
memory binds a scope, for judge-aware rendering — ADR 0008 D3) and
:func:`operator_health` (the constitutional-not-operational size/churn
signal — ADR 0008 D6).

Vocabulary follows CONTEXT.md verbatim: operator, directive, context,
scope, scope summary, record, contribution, provenance, retirement,
supersession.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal

import yaml

from strata.change_events import emit as emit_change_event
from strata.fleet_config import FleetConfig
from strata.forgetting import validate_ends
from strata.locks import scope_lock
from strata.publication import propagate_directive_removals
from strata.record_store import (
    ENGINE_NOTE_SUBJECT,
    ContributorRef,
    FleetStructureAct,
    OperatorAct,
    RecordStore,
    Retirement,
)
from strata.single_line import collapse
from strata.summary_store import (
    Directive,
    EndCondition,
    ScopeSummary,
    SummaryStore,
    ends_line,
    parse_ends_line,
)

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OperatorItem:
    """One item of operator memory attached to a scope, as read from the working layer.

    Mirrors :class:`~strata.record_store.OperatorAct` but is the item's
    CURRENT state (after any supersession) rather than a single historical
    act — ``id`` is the id of the act that produced this item (a
    ``publish`` or the winning ``supersede``), so it can itself be cited in
    a later ``supersede``/``retire`` call.
    """

    id: str
    kind: Literal["directive", "context"]
    content: str
    subject: str | None
    created_at: str
    end_condition: EndCondition | None = None
    """The end condition the operator wrote into the item when it published it (v1.20), or
    ``None``. Rendered as one ``- ends:`` line only when set."""
    set_by: str | None = None
    """The id of the act that wrote :attr:`end_condition`."""


# ---------------------------------------------------------------------------
# Working layer file — <summaries_dir>/operator/<scope_id>.md
#
# Canonical current operator memory for one attachment scope (ADR 0008 D1).
# Machine-written only, deterministic, human-readable, VERBATIM (no LLM ever
# touches this file). Mirrors summary_store's render/parse/atomic-write
# discipline, simplified: no version/parent_version bookkeeping — operator
# memory has no descendant-staleness concept, only the record's append-only
# history.
# ---------------------------------------------------------------------------

_logger = logging.getLogger(__name__)

_OPERATOR_LAYER_DIRNAME = "operator"
_NONE_YET = "_(none yet)_"

# Matches:  ## [op_abc123] directive
_ITEM_HEADING_RE = re.compile(r"^##\s+\[([^\]]+)\]\s+(directive|context)\s*$")
# Matches:  - subject: value
_SUBJECT_LINE_RE = re.compile(r"^-\s+subject:\s*(.*)")
# Matches:  - created_at: value
_CREATED_AT_LINE_RE = re.compile(r"^-\s+created_at:\s*(.*)")
# Matches:  > blockquote body
_BLOCKQUOTE_RE = re.compile(r"^>\s*(.*)")


def _operator_layer_dir(summaries_dir: str) -> Path:
    return Path(summaries_dir) / _OPERATOR_LAYER_DIRNAME


def _operator_layer_path(summaries_dir: str, scope_id: str) -> Path:
    from strata.safe_paths import contained_path  # noqa: PLC0415

    return contained_path(_operator_layer_dir(summaries_dir), f"{scope_id}.md")


def _render_operator_layer(scope_id: str, items: list[OperatorItem]) -> str:
    """Serialise *items* to the canonical operator working-layer markdown format."""
    lines: list[str] = []

    frontmatter = {"scope_id": scope_id}
    lines.append("---")
    lines.append(yaml.dump(frontmatter, default_flow_style=False).rstrip())
    lines.append("---")
    lines.append("")
    lines.append(f"# Operator memory: {scope_id}")
    lines.append("")

    if not items:
        lines.append(_NONE_YET)
        lines.append("")
    else:
        for item in items:
            lines.append(f"## [{item.id}] {item.kind}")
            subject_value = collapse(item.subject) or ""  # one line (spec 03a)
            lines.append(f"- subject: {subject_value}")
            lines.append(f"- created_at: {item.created_at}")
            ends = ends_line(item.end_condition, item.set_by)
            if ends is not None:
                lines.append(ends)
            lines.append("")
            # Blockquote every line, verbatim, so multi-line content round-trips
            # exactly instead of being flattened or truncated (mirrors
            # summary_store's directive-content discipline).
            for content_line in item.content.splitlines() or [""]:
                lines.append(f"> {content_line}")
            lines.append("")

    return "\n".join(lines)


def _parse_operator_layer(text: str) -> list[OperatorItem]:
    """Parse an operator working-layer file back into its :class:`OperatorItem` list."""
    if text.startswith("---"):
        end = text.index("\n---\n", 3)
        body = text[end + 5 :]
    else:
        raise ValueError("Missing YAML frontmatter in operator layer file")

    items: list[OperatorItem] = []

    cur_id: str | None = None
    cur_kind: str | None = None
    cur_subject: str | None = None
    cur_created_at: str | None = None
    cur_end: EndCondition | None = None
    cur_set_by: str | None = None
    cur_blockquote_lines: list[str] = []

    def _flush() -> None:
        nonlocal cur_id, cur_kind, cur_subject, cur_created_at, cur_blockquote_lines
        nonlocal cur_end, cur_set_by
        if cur_id is None:
            return
        items.append(
            OperatorItem(
                id=cur_id,
                kind=cur_kind,  # type: ignore[arg-type]
                content="\n".join(cur_blockquote_lines),
                subject=cur_subject if cur_subject else None,
                created_at=cur_created_at or "",
                end_condition=cur_end,
                set_by=cur_set_by,
            )
        )
        cur_id = None
        cur_kind = None
        cur_subject = None
        cur_created_at = None
        cur_end = None
        cur_set_by = None
        cur_blockquote_lines = []

    for raw_line in body.splitlines():
        line = raw_line.rstrip()

        m_heading = _ITEM_HEADING_RE.match(line)
        if m_heading:
            _flush()
            cur_id = m_heading.group(1)
            cur_kind = m_heading.group(2)
            continue

        if cur_id is None:
            # Title line, blank lines, or the "_(none yet)_" sentinel before
            # the first item heading — nothing to capture.
            continue

        m_subject = _SUBJECT_LINE_RE.match(line)
        if m_subject:
            cur_subject = m_subject.group(1).strip() or None
            continue

        m_created = _CREATED_AT_LINE_RE.match(line)
        if m_created:
            cur_created_at = m_created.group(1).strip()
            continue

        parsed_ends = parse_ends_line(line)
        if parsed_ends is not None:
            cur_end, cur_set_by = parsed_ends
            continue

        m_bq = _BLOCKQUOTE_RE.match(line)
        if m_bq:
            cur_blockquote_lines.append(m_bq.group(1))
            continue

    _flush()
    return items


def _write_operator_layer(scope_id: str, items: list[OperatorItem], *, summaries_dir: str) -> None:
    """Atomically write *items* as *scope_id*'s operator working layer.

    Write-to-tmp-then-``os.replace`` — same discipline as
    :meth:`~strata.summary_store.SummaryStore.write` — so a crashed writer
    never leaves a partial file visible to readers.
    """
    directory = _operator_layer_dir(summaries_dir)
    final = _operator_layer_path(summaries_dir, scope_id)  # refuses a path outside first
    directory.mkdir(parents=True, exist_ok=True)
    tmp = final.with_name(final.name + ".tmp")
    tmp.write_text(_render_operator_layer(scope_id, items), encoding="utf-8")
    os.replace(tmp, final)


def read_operator_layer(scope_id: str, *, summaries_dir: str) -> list[OperatorItem]:
    """Return the current operator memory attached at *scope_id*.

    Returns an empty list if no operator layer file exists for this
    attachment scope yet — an unattached scope has no operator memory, not
    an error.
    """
    path = _operator_layer_path(summaries_dir, scope_id)
    if not path.exists():
        return []
    return _parse_operator_layer(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Capacity 1 — writing the operator stratum (ADR 0008 D1). Not judged: the
# operator's own stratum authority is not delegated. Each call appends to the
# operator's OWN record (operator_acts) and rewrites the working layer file
# for the attachment scope. Guarded by a lock in a namespace disjoint from
# native scope ids ("operator:<scope_id>") so concurrent operator-stratum
# writes to the same attachment scope never race, without contending with
# that scope's own contribute-path lock (strata.locks.scope_lock).
# ---------------------------------------------------------------------------


def _operator_layer_lock_key(target_scope_id: str) -> str:
    return f"operator:{target_scope_id}"


def record_fleet_structure_act(
    *,
    record_store: RecordStore,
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
    """Append the one operator-act record for an applied fleet structure change.

    Structure acts are authority acts: recorded, never judged, and never
    announced as a change event. This is the same writer family as
    :meth:`RecordStore.append_operator_act` — an append-only operator record
    — but the row is not operator memory. ``operator_acts`` holds publish,
    supersede, and retire of the operator stratum; a live row there is a
    directive an outcome can name. A fleet change must not become one, so
    the record is the sibling table ``fleet_structure_acts``.

    No judge is called. No change event is emitted.
    """
    return record_store.append_fleet_structure_act(
        change_type=change_type,
        proposer_position=proposer_position,
        approver_position=approver_position,
        widens_proposer_reach=widens_proposer_reach,
        changes_proposer_binding=changes_proposer_binding,
        owner_scope_id=owner_scope_id,
        before_topology=before_topology,
        after_topology=after_topology,
        proposal_id=proposal_id,
        details=details,
    )


class OperatorFleetUnresolved(RuntimeError):
    """An operator primitive was called without ``fleet`` and none could be found from its store."""


def _resolve_operator_fleet(fleet: FleetConfig | None, record_store: RecordStore) -> FleetConfig:
    """The fleet an operator write tells about its change.

    An explicit *fleet* wins, unchanged. Otherwise the fleet is found from the store the
    caller handed in and from nothing else: with ``D`` the directory holding its db file,
    ``D/config.toml`` when ``D`` is a ``.strata`` directory (its ``fleet_yaml``, used only
    when its ``db`` is this same file), then ``D/fleet.yaml``. Never ``Settings``, the
    ``STRATA_*`` environment, the working directory or a parent directory: a library call on
    a temp store must not emit against some other, live fleet.

    Raises:
        OperatorFleetUnresolved: neither position holds a fleet.
    """
    if fleet is not None:
        return fleet
    from strata.fleet_reload import FleetReloader  # noqa: PLC0415
    from strata.project_config import load_project_config  # noqa: PLC0415

    db_file = Path(record_store.db_path).resolve()
    here = db_file.parent
    if here.name == ".strata" and (here / "config.toml").is_file():
        config = load_project_config(here.parent)  # finds exactly here/config.toml
        if config is not None and config.db.resolve() == db_file and config.fleet_yaml.is_file():
            return FleetReloader(config.fleet_yaml).get()
    beside = here / "fleet.yaml"
    if beside.is_file():
        return FleetReloader(beside).get()
    raise OperatorFleetUnresolved(
        f"no fleet found beside the store {db_file}: pass fleet=, or keep fleet.yaml next to it "
        "(or a .strata/config.toml that names this database)"
    )


def _emit_operator_layer_change(
    fleet: FleetConfig,
    *,
    record_store: RecordStore,
    target_scope_id: str,
    item_id: str,
    before: str | None,
    after: str | None,
) -> None:
    """Announce a change to the operator layer attached at *target_scope_id*.

    ADR 0014 D1 names an operator directive change as a trigger, and D3 makes
    its affected set the attachment scope PLUS its descendants — the one kind
    that includes the source, because the operator writes from outside the
    fleet and the attachment scope is a reader of the layer, not its author
    (ADR 0008 D2).

    Publish, supersede and retire all emit the same
    ``operator_directive_changed`` kind: the operator's stratum is not judged
    (ADR 0008 D1), so what an affected scope needs to know is that the
    binding layer above it moved — ``before``/``after`` say which way.
    """
    emit_change_event(
        fleet=fleet,
        record_store=record_store,
        item=item_id,
        kind="operator_directive_changed",
        source_scope_id=target_scope_id,
        before=before,
        after=after,
    )


def operator_publish(
    target_scope_id: str,
    content: str,
    subject: str | None = None,
    *,
    record_store: RecordStore,
    summaries_dir: str,
    fleet: FleetConfig | None = None,
    ends: Mapping[str, object] | None = None,
) -> OperatorItem:
    """Publish a new piece of operator memory attached at *target_scope_id*.

    Appends a ``publish`` act to the operator's own record and rewrites the
    operator working layer for *target_scope_id* to include the new item.
    Not judged (ADR 0008 D1) — the operator's stratum authority is not
    delegated.

    ADR 0013 D5/D7: the operator's ``context`` kind is retired — everything
    the operator attaches to a scope binds. Every new operator item is a
    directive; there is no *kind* argument any more, and no way to write a
    non-binding operator item going forward. A ``context``-kind item written
    before this ADR stays on disk exactly as it was (D7 — no migration) but
    stops composing into any perspective (:mod:`strata.perspective`).

    Args:
        target_scope_id: The attachment scope — the operator layer's reach
            point (ADR 0008 D2): attached at S, it composes above S and
            binds S's subtree.
        content: Verbatim operator memory text.
        subject: Optional short subject line.
        fleet: Read to name the scopes this write affects (ADR 0014 D3 — the
            attachment scope and its subtree). Optional: when omitted it is
            read from beside *record_store* (see :func:`_resolve_operator_fleet`).
        ends: Optional end condition (v1.20): ``{"until": "YYYY-MM-DD"}`` or
            ``{"when": "<text>"}``, validated by :func:`strata.forgetting.validate_ends`.
            Only the operator, when it writes the item, can set one.

    Raises:
        OperatorFleetUnresolved: *fleet* is omitted and none is beside the store;
            nothing is written.
        ValueError: *ends* is not a valid end condition; nothing is written.

    Returns:
        The newly published :class:`OperatorItem` (``kind="directive"``).
    """
    if fleet is not None:
        from strata.safe_paths import ensure_scope_files_free  # noqa: PLC0415

        ensure_scope_files_free(fleet, target_scope_id, summaries_dir, ("operator",))  # ADR 0002 D5

    fleet = _resolve_operator_fleet(fleet, record_store)  # before any write
    end_condition = validate_ends(ends)
    subject = collapse(subject)  # one line (spec 03a)
    with scope_lock(_operator_layer_lock_key(target_scope_id)):
        act = record_store.append_operator_act(
            act="publish",
            target_scope_id=target_scope_id,
            kind="directive",
            content=content,
            subject=subject,
        )
        if end_condition is not None:
            record_store.set_operator_act_forgetting(act.id, ends=end_condition.model_dump_json())
        item = OperatorItem(
            id=act.id,
            kind="directive",
            content=content,
            subject=subject,
            created_at=act.created_at,
            end_condition=end_condition,
            set_by=act.id if end_condition is not None else None,
        )
        items = read_operator_layer(target_scope_id, summaries_dir=summaries_dir)
        items.append(item)
        _write_operator_layer(target_scope_id, items, summaries_dir=summaries_dir)
        _emit_operator_layer_change(
            fleet,
            record_store=record_store,
            target_scope_id=target_scope_id,
            item_id=item.id,
            before=None,
            after=content,
        )
        return item


def keep_replace_reason(
    record_store: RecordStore, scope_id: str, old_id: str, new_id: str, reason: str | None
) -> bool:
    """Keep why the operator replaced *old_id* with *new_id*, so that the history of both has it.
    Without a reason nothing is written.

    The caller asks for this once the replacement stands. A failure here must not read as a failed
    replacement, or the operator would replace the directive again: it is logged, and the answer is
    ``False`` when a reason was given and is lost."""
    if not (reason and reason.strip()):
        return True
    try:
        record_store.record_attention_act(
            action="replace_directive",
            kind="directive",
            scope_id=scope_id,
            ids=[old_id, new_id],
            actor="operator",
            reason=reason.strip(),
        )
    except Exception:  # noqa: BLE001 — the replacement stands, whatever became of its reason
        _logger.exception("could not keep the reason for replacing %s with %s", old_id, new_id)
        return False
    return True


def operator_supersede_item(
    target_scope_id: str,
    item_id: str,
    content: str,
    subject: str | None = None,
    *,
    record_store: RecordStore,
    summaries_dir: str,
    fleet: FleetConfig | None = None,
    ends: Mapping[str, object] | None = None,
) -> OperatorItem:
    """Supersede an existing operator item attached at *target_scope_id*.

    Appends a ``supersede`` act (``supersedes=item_id``) to the operator's
    own record and rewrites the working layer: the old item is replaced,
    in place, by a new item under a new id. Not judged (ADR 0008 D1). The
    new item is a directive (ADR 0013 D5) — superseding is a fresh operator
    write, and every fresh operator write binds.

    A ``context``-kind item written before ADR 0013 cannot be superseded:
    superseding would mint a new, non-binding operator write, which ADR 0013
    D5/D7 forbids going forward — and re-attributing it to a directive would
    silently change what it means rather than replace it. Retire it instead
    (:func:`operator_retire_item`) and publish a fresh directive if the
    scope still needs the point made.

    Args:
        target_scope_id: The attachment scope the item lives at.
        item_id: The ``op_``-prefixed id of the operator item being replaced.
        ends: Optional end condition for the replacement (see :func:`operator_publish`).
        content: Verbatim replacement content.
        subject: Optional short subject line for the replacement; defaults
            to the superseded item's subject when omitted.
        fleet: Optional; read to name the scopes this write affects (ADR 0014 D3). When
            omitted it is read from beside *record_store* (see
            :func:`_resolve_operator_fleet`).

    Returns:
        The new :class:`OperatorItem` (``kind="directive"``).

    Raises:
        OperatorFleetUnresolved: *fleet* is omitted and none is beside the store;
            nothing is written.
        KeyError: *item_id* is not in *target_scope_id*'s current operator layer.
        ValueError: *item_id* is a legacy ``context``-kind item — retire it
            instead of superseding it.
    """
    if fleet is not None:
        from strata.safe_paths import ensure_scope_files_free  # noqa: PLC0415

        ensure_scope_files_free(fleet, target_scope_id, summaries_dir, ("operator",))  # ADR 0002 D5

    fleet = _resolve_operator_fleet(fleet, record_store)  # before any write
    end_condition = validate_ends(ends)  # a replacement may carry its own; it never inherits one
    with scope_lock(_operator_layer_lock_key(target_scope_id)):
        items = read_operator_layer(target_scope_id, summaries_dir=summaries_dir)
        index = next((i for i, it in enumerate(items) if it.id == item_id), None)
        if index is None:
            raise KeyError(
                f"Operator item {item_id!r} not found in the operator layer attached at "
                f"{target_scope_id!r}."
            )
        existing = items[index]
        if existing.kind != "directive":
            raise ValueError(
                f"Operator item {item_id!r} is a legacy non-binding item and cannot be "
                "superseded — retire it and publish a fresh directive instead."
            )
        effective_subject = collapse(subject if subject is not None else existing.subject)

        act = record_store.append_operator_act(
            act="supersede",
            target_scope_id=target_scope_id,
            kind="directive",
            content=content,
            subject=effective_subject,
            supersedes=item_id,
        )
        if end_condition is not None:
            record_store.set_operator_act_forgetting(act.id, ends=end_condition.model_dump_json())
        new_item = OperatorItem(
            id=act.id,
            kind="directive",
            content=content,
            subject=effective_subject,
            created_at=act.created_at,
            end_condition=end_condition,
            set_by=act.id if end_condition is not None else None,
        )
        items[index] = new_item
        _write_operator_layer(target_scope_id, items, summaries_dir=summaries_dir)
        _emit_operator_layer_change(
            fleet,
            record_store=record_store,
            target_scope_id=target_scope_id,
            item_id=new_item.id,
            before=existing.content,
            after=content,
        )
        record_store.close_retirement_candidates(scope_id=target_scope_id, directive_id=item_id)
        return new_item


def operator_retire_item(
    target_scope_id: str,
    item_id: str,
    *,
    record_store: RecordStore,
    summaries_dir: str,
    fleet: FleetConfig | None = None,
    kind: str | None = None,
    notice: str | None = None,
) -> OperatorAct:
    """Retire an operator item attached at *target_scope_id* without replacement.

    Appends a ``retire`` act (``retires=item_id``) to the operator's own
    record and rewrites the working layer with the item removed. No new
    memory enters — ``kind``/``content`` are ``None`` on the recorded act,
    matching :func:`operator_retire`'s scope-level counterpart. Not judged
    (ADR 0008 D1).

    v1.20: pass *kind* (``"currency"``, a release, or ``"correction"``, a retraction) and a
    *notice* and the act is a forgetting act: readers are told which, and why, through the
    ordinary change event. They go together. An operator confirms its OWN judged end
    condition by retiring the item here; nobody else can retire an operator item. Neither
    given keeps the plain retire, with no notice, as before.

    Args:
        target_scope_id: The attachment scope the item lives at.
        item_id: The ``op_``-prefixed id of the operator item being retired.
        fleet: Optional; read to name the scopes this write affects (ADR 0014 D3). When
            omitted it is read from beside *record_store* (see
            :func:`_resolve_operator_fleet`).
        kind, notice: Release or retraction, and the notice readers get. Both or neither.

    Returns:
        The ``retire`` :class:`~strata.record_store.OperatorAct`.

    Raises:
        OperatorFleetUnresolved: *fleet* is omitted and none is beside the store;
            nothing is written.
        KeyError: *item_id* is not in *target_scope_id*'s current operator layer.
        ValueError: only one of *kind* and *notice* given, an unknown kind, or a blank notice.
    """
    if fleet is not None:
        from strata.safe_paths import ensure_scope_files_free  # noqa: PLC0415

        ensure_scope_files_free(fleet, target_scope_id, summaries_dir, ("operator",))  # ADR 0002 D5

    if (kind is None) != (notice is None):
        raise ValueError("kind and notice go together: give both or neither.")
    if kind is not None:
        if kind not in ("currency", "correction"):
            raise ValueError(f"kind must be 'currency' or 'correction', got {kind!r}.")
        if not notice or not notice.strip():
            raise ValueError("A retirement needs a notice of at least one sentence.")
    fleet = _resolve_operator_fleet(fleet, record_store)  # before any write
    with scope_lock(_operator_layer_lock_key(target_scope_id)):
        return _operator_retire_locked(
            target_scope_id,
            item_id,
            kind=kind,
            notice=notice,
            actor_session_id="operator" if kind is not None else None,
            cause="act" if kind is not None else None,
            fleet=fleet,
            record_store=record_store,
            summaries_dir=summaries_dir,
        )


def _operator_retire_locked(
    target_scope_id: str,
    item_id: str,
    *,
    kind: str | None,
    notice: str | None,
    actor_session_id: str | None,
    cause: str | None,
    fleet: FleetConfig,
    record_store: RecordStore,
    summaries_dir: str,
) -> OperatorAct:
    """The retire itself. PRIVATE: the caller holds the operator-layer lock. ``cause`` other
    than ``"act"`` is only ever set by :func:`sweep_operator_date_lapses`."""
    items = read_operator_layer(target_scope_id, summaries_dir=summaries_dir)
    retired = next((it for it in items if it.id == item_id), None)
    if retired is None:
        raise KeyError(
            f"Operator item {item_id!r} not found in the operator layer attached at "
            f"{target_scope_id!r}."
        )
    act = record_store.append_operator_act(
        act="retire",
        target_scope_id=target_scope_id,
        kind=None,
        content=None,
        retires=item_id,
    )
    if kind is not None:
        record_store.set_operator_act_forgetting(
            act.id, kind=kind, notice=notice, cause=cause, actor_session_id=actor_session_id
        )
    remaining = [it for it in items if it.id != item_id]
    _write_operator_layer(target_scope_id, remaining, summaries_dir=summaries_dir)
    record_store.close_retirement_candidates(scope_id=target_scope_id, directive_id=item_id)
    _emit_operator_layer_change(
        fleet,
        record_store=record_store,
        target_scope_id=target_scope_id,
        item_id=item_id,
        before=retired.content,
        after=None,
    )
    return act


def sweep_operator_date_lapses(
    target_scope_id: str,
    *,
    record_store: RecordStore,
    summaries_dir: str,
    fleet: FleetConfig | None = None,
    now: datetime | None = None,
) -> list[OperatorAct]:
    """Retire every operator item attached at *target_scope_id* whose date end condition is
    over (``until`` is inclusive through 23:59:59 UTC). No judge call, idempotent.

    Reads the layer first and takes the operator-layer lock only when something is due."""
    today = (now or datetime.now(tz=UTC)).astimezone(UTC).date()

    def _due() -> list[OperatorItem]:
        out = []
        for it in read_operator_layer(target_scope_id, summaries_dir=summaries_dir):
            end = it.end_condition
            if end is not None and end.kind == "date" and end.until:
                try:
                    if date.fromisoformat(end.until) < today:
                        out.append(it)
                except ValueError:
                    continue
        return out

    if not _due():
        return []
    fleet = _resolve_operator_fleet(fleet, record_store)
    done: list[OperatorAct] = []
    with scope_lock(_operator_layer_lock_key(target_scope_id)):
        for it in _due():
            done.append(
                _operator_retire_locked(
                    target_scope_id,
                    it.id,
                    kind="currency",
                    notice=(
                        f"end condition set by {it.set_by or 'the operator'}: "
                        f"bound until {it.end_condition.until}."  # type: ignore[union-attr]
                    ),
                    actor_session_id="engine",
                    cause="date_lapse",
                    fleet=fleet,
                    record_store=record_store,
                    summaries_dir=summaries_dir,
                )
            )
    return done


# ---------------------------------------------------------------------------
# Composition input — what operator memory binds a scope (ADR 0008 D2/D3).
# ---------------------------------------------------------------------------


def operator_memory_binding(
    scope_id: str,
    *,
    fleet: FleetConfig,
    summaries_dir: str,
) -> list[tuple[str, list[OperatorItem]]]:
    """Return the operator memory binding *scope_id*, root-first.

    "Binding" here means: attached at *scope_id* itself, or at any of its
    inter-stratum ancestors — the same chain :mod:`strata.perspective`
    composes (ADR 0008 D2) and :mod:`strata.scope_manager` renders to the
    scope-manager (ADR 0008 D3). Only chain scopes that actually HAVE at
    least one DIRECTIVE-kind operator item are included — an unattached
    ancestor contributes no entry, and so does one whose operator memory is
    entirely legacy ``context``-kind items (ADR 0013 D5/D7): such an item is
    inert — it does not bind (it is not a directive) and it does not inform
    (it stopped composing), so rendering it to a judge under a binding
    header would be exactly the dishonesty D5 ends. The item stays on disk,
    untouched; this reader just stops surfacing it here, the same boundary
    :mod:`strata.perspective` filters at.

    Args:
        scope_id: The scope whose binding operator memory to resolve.
        fleet: The loaded fleet configuration (for the ancestor chain).
        summaries_dir: The summaries directory operator layers live under.

    Returns:
        ``[(attachment_scope_id, directive_items), ...]`` root-first, one
        entry per chain scope with at least one directive-kind item.

    Raises:
        ValueError: *scope_id* is not found in *fleet*.
    """
    scope = fleet.get_scope(scope_id)
    if scope is None:
        raise ValueError(f"Scope not found: {scope_id!r}")

    chain = [*fleet.inter_stratum_ancestors(scope_id), scope]
    binding: list[tuple[str, list[OperatorItem]]] = []
    for s in chain:
        items = [
            item
            for item in read_operator_layer(s.id, summaries_dir=summaries_dir)
            if item.kind == "directive"
        ]
        if items:
            binding.append((s.id, items))
    return binding


# ---------------------------------------------------------------------------
# Health signal — constitutional, not operational (ADR 0008 D6).
# ---------------------------------------------------------------------------


def operator_health(
    *,
    record_store: RecordStore,
    summaries_dir: str,
    churn_window_days: int = 30,
) -> dict:
    """Return the operator memory health signal.

    Doctrine (ADR 0008 D6, philosophy.md Concept 3): operator memory is
    **constitutional, not operational** — it should be small, rare, and
    mostly stable. A fleet steered day-to-day through the operator layer has
    replaced the self-correcting system Strata exists to build. This helper
    surfaces the numbers that reading is checked against; it renders no
    verdict of its own.

    Args:
        record_store: The operator's own record (``operator_acts``).
        summaries_dir: The summaries directory operator layers live under.
        churn_window_days: Trailing window, in days, for the churn count.
            Defaults to 30.

    Returns:
        ``{"per_scope": {scope_id: {"items": N, "words": N}, ...},
        "total_items": N, "total_words": N, "total_acts": N,
        "acts_last_N_days": N, "churn_window_days": N}``.
    """
    layer_dir = _operator_layer_dir(summaries_dir)
    per_scope: dict[str, dict[str, int]] = {}
    total_items = 0
    total_words = 0

    if layer_dir.is_dir():
        for entry in sorted(layer_dir.iterdir()):
            if entry.name.startswith(".") or entry.suffix != ".md":
                continue
            scope_id = entry.stem
            items = read_operator_layer(scope_id, summaries_dir=summaries_dir)
            if not items:
                continue
            words = sum(len(item.content.split()) for item in items)
            per_scope[scope_id] = {"items": len(items), "words": words}
            total_items += len(items)
            total_words += words

    all_acts = record_store.list_operator_acts()
    cutoff = datetime.now(tz=UTC) - timedelta(days=churn_window_days)
    recent_acts = 0
    for act in all_acts:
        ts = _parse_sqlite_timestamp(act.created_at)
        if ts is not None and ts >= cutoff:
            recent_acts += 1

    return {
        "per_scope": per_scope,
        "total_items": total_items,
        "total_words": total_words,
        "total_acts": len(all_acts),
        "acts_last_N_days": recent_acts,
        "churn_window_days": churn_window_days,
    }


def _parse_sqlite_timestamp(value: str) -> datetime | None:
    """Parse a SQLite ``datetime('now')`` string (``YYYY-MM-DD HH:MM:SS``, UTC) or an ISO one.

    ``operator_acts.created_at`` defaults to SQLite's ``datetime('now')``
    (naive, UTC, space-separated); tests may also feed ISO-8601 timestamps
    directly. Returns ``None`` for anything unparseable rather than raising —
    the health signal degrades gracefully rather than crashing on a
    malformed row.
    """
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


# ---------------------------------------------------------------------------
# Capacity 2 — correcting a scope's native memory in person (ADR 0008 D4,
# #83 primitive B). This IS a judgment: the operator exercises the TARGET
# SCOPE's authority in place of its standing delegate. Serializes under the
# same per-scope lock the contribute path uses (strata.locks.scope_lock) so
# a concurrent contribution and an in-person correction can never interleave.
# ---------------------------------------------------------------------------

OPERATOR_PROVENANCE_SCOPE = "operator"
_OPERATOR_PROVENANCE_SKILL = "operator"
_OPERATOR_PROVENANCE_SESSION = "operator"

_SUPERSEDE_NOTE = "Operator correction (ADR 0008 D4): in-person supersession."


def operator_supersede(
    scope_id: str,
    directive_id: str,
    content: str,
    subject: str | None = None,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> Directive:
    """Supersede a directive inside *scope_id*'s own summary, in person.

    Exercises *scope_id*'s authority as the operator, in place of its
    standing delegate (the scope-manager) — this genuinely is a judgment,
    made by the operator (ADR 0008 D4). Appends a contribution to
    *scope_id*'s own record under operator provenance
    (``ContributorRef(scope_id="operator", skill="operator",
    session_id="operator", ...)``) carrying ``supersedes=directive_id``,
    plus a judgment row with ``judged_by="operator"``. The summary is then
    spliced MECHANICALLY — the superseded directive replaced by the new one,
    keyed to the new contribution id — never rewritten by an LLM: a human
    ruling is not raw material for paraphrase.

    Args:
        scope_id: The scope whose own summary is being corrected.
        directive_id: The contribution id of the directive being superseded.
            Must be present in *scope_id*'s CURRENT summary.
        content: Verbatim replacement directive text.
        subject: Optional short subject line for the replacement.

    Returns:
        The new :class:`~strata.summary_store.Directive`, spliced into the
        summary already written.

    Raises:
        ValueError: *scope_id* is not found in *fleet*.
        KeyError: *directive_id* is not in *scope_id*'s current summary.
    """
    from strata.safe_paths import ensure_scope_files_free  # noqa: PLC0415

    ensure_scope_files_free(
        fleet, scope_id, summary_store.summaries_dir, ("summary",)
    )  # one file, one scope (ADR 0002 D5)

    scope = fleet.get_scope(scope_id)
    if scope is None:
        raise ValueError(f"Scope not found: {scope_id!r}")

    subject = collapse(subject)  # one line (spec 03a)
    with scope_lock(scope_id):
        current_summary = summary_store.read(scope_id)
        existing = None
        if current_summary is not None:
            existing = next((d for d in current_summary.directives if d.id == directive_id), None)
        if existing is None:
            raise KeyError(
                f"Directive {directive_id!r} not found in scope {scope_id!r}'s current summary "
                "— operator corrections target only directives currently in the record's summary."
            )

        ts = datetime.now(tz=UTC).isoformat()
        contributor = ContributorRef(
            scope_id=OPERATOR_PROVENANCE_SCOPE,
            skill=_OPERATOR_PROVENANCE_SKILL,
            session_id=_OPERATOR_PROVENANCE_SESSION,
            ts=ts,
        )
        contribution = record_store.append_contribution(
            scope_id=scope_id,
            content=content,
            proposed_classification="directive",
            subject=subject,
            supersedes=directive_id,
            contributor=contributor,
        )
        record_store.record_judgment(
            contribution_id=contribution.id,
            decision="accept_as_directive",
            judged_by="operator",
            notes=_SUPERSEDE_NOTE,
        )

        new_directive = Directive(
            id=contribution.id,
            content=content,
            subject=subject,
            source_scope_id=OPERATOR_PROVENANCE_SCOPE,
            source_skill=_OPERATOR_PROVENANCE_SKILL,
            created_at=contribution.created_at,
        )
        new_directives = [d for d in current_summary.directives if d.id != directive_id]
        new_directives.append(new_directive)
        to_write = current_summary.model_copy(
            update={"directives": new_directives, "updated_at": ts}
        )
        written = summary_store.write(scope_id, to_write)
        record_store.stamp_summary_version([contribution.id], version=written.version)
        _check_size(record_store, scope_id, written, fleet=fleet)

        # ADR 0007 D3 mechanical propagation: the superseded directive's id
        # just vanished from the summary — withdraw any published item
        # anchored only to it. No LLM in the loop.
        propagate_directive_removals(
            scope_id,
            {directive_id},
            contribution.id,
            surviving_directive_ids={d.id for d in new_directives},
            fleet=fleet,
            record_store=record_store,
            summaries_dir=str(summary_store.summaries_dir),
        )

        # ADR 0014 D1/D3 — the corrected scope's directive set changed, so it
        # and every descendant composing it must re-judge. `by_operator`
        # widens the set to include the scope itself (implementation pin 2):
        # this correction came from OUTSIDE the scope's own authority, so the
        # scope is as blind to it as any descendant.
        emit_change_event(
            fleet=fleet,
            record_store=record_store,
            item=directive_id,
            kind="directive_superseded",
            source_scope_id=scope_id,
            before=existing.content,
            after=f"{new_directive.id}: {content}",
            by_operator=True,
        )
        record_store.close_retirement_candidates(scope_id=scope_id, directive_id=directive_id)
        return new_directive


def operator_retire(
    scope_id: str,
    directive_id: str,
    reason: str | None = None,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> Retirement:
    """Retire a directive from *scope_id*'s own summary, in person, without replacement.

    No new memory enters, so no contribution row is fabricated (ADR 0008
    D4): the act appends a **retirement event**
    (:class:`~strata.record_store.Retirement`) to *scope_id*'s own record
    and mechanically filters the directive out of the summary.

    Args:
        scope_id: The scope whose own summary is being corrected.
        directive_id: The contribution id of the directive being retired.
            Must be present in *scope_id*'s CURRENT summary.
        reason: Optional free-text rationale.

    Returns:
        The appended :class:`~strata.record_store.Retirement`.

    Raises:
        ValueError: *scope_id* is not found in *fleet*.
        KeyError: *directive_id* is not in *scope_id*'s current summary.
    """
    from strata.safe_paths import ensure_scope_files_free  # noqa: PLC0415

    ensure_scope_files_free(
        fleet, scope_id, summary_store.summaries_dir, ("summary",)
    )  # one file, one scope (ADR 0002 D5)

    scope = fleet.get_scope(scope_id)
    if scope is None:
        raise ValueError(f"Scope not found: {scope_id!r}")

    with scope_lock(scope_id):
        current_summary = summary_store.read(scope_id)
        existing = None
        if current_summary is not None:
            existing = next((d for d in current_summary.directives if d.id == directive_id), None)
        if existing is None:
            raise KeyError(
                f"Directive {directive_id!r} not found in scope {scope_id!r}'s current summary "
                "— operator corrections target only directives currently in the record's summary."
            )

        retirement = record_store.append_retirement(
            scope_id=scope_id,
            directive_id=directive_id,
            retired_by="operator",
            reason=reason,
            directive_json=existing.model_dump_json(),
        )

        # The retirements row keeps its SQLite datetime('now') stamp; the
        # summary's updated_at is ISO-8601 UTC like every other summary write
        # (matching operator_supersede above), not the record row's format.
        ts = datetime.now(tz=UTC).isoformat()
        new_directives = [d for d in current_summary.directives if d.id != directive_id]
        to_write = current_summary.model_copy(
            update={"directives": new_directives, "updated_at": ts}
        )
        _check_size(record_store, scope_id, summary_store.write(scope_id, to_write), fleet=fleet)

        # ADR 0007 D3 mechanical propagation: same as operator_supersede's —
        # withdraw any published item anchored only to the retired directive.
        propagate_directive_removals(
            scope_id,
            {directive_id},
            retirement.id,
            surviving_directive_ids={d.id for d in new_directives},
            fleet=fleet,
            record_store=record_store,
            summaries_dir=str(summary_store.summaries_dir),
        )

        # ADR 0014 D1/D3 — see operator_supersede: the scope and its
        # descendants composed this directive and no longer do.
        emit_change_event(
            fleet=fleet,
            record_store=record_store,
            item=directive_id,
            kind="directive_retired",
            source_scope_id=scope_id,
            before=existing.content,
            by_operator=True,
        )
        record_store.close_retirement_candidates(scope_id=scope_id, directive_id=directive_id)
        return retirement


def operator_clear_end(
    scope_id: str,
    directive_id: str,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> str:
    """Remove the end condition of one directive, in person; the rule itself stays. Records an
    operator note and returns its contribution id.

    Raises:
        KeyError: no such scope or directive.
        ValueError: the directive has no end condition.
    """
    if fleet.get_scope(scope_id) is None:
        raise KeyError(f"Scope {scope_id!r} not found.")
    with scope_lock(scope_id):
        summary = summary_store.read(scope_id)
        directives = list(summary.directives) if summary is not None else []
        target = next((d for d in directives if d.id == directive_id), None)
        if target is None:
            raise KeyError(f"Directive {directive_id!r} not found in scope {scope_id!r}.")
        end = target.end_condition
        if end is None:
            raise ValueError(f"Directive {directive_id!r} has no end condition.")
        cleared = target.model_copy(update={"end_condition": None, "set_by": None})
        ts = datetime.now(tz=UTC).isoformat()
        note = record_store.append_contribution(
            scope_id=scope_id,
            content=(
                f"[Operator cleared the end condition of {directive_id} "
                f"({end.until or end.condition}, set by {target.set_by or 'unknown'}).]"
            ),
            proposed_classification="context",
            subject=ENGINE_NOTE_SUBJECT,
            supersedes=None,
            contributor=ContributorRef(
                scope_id=OPERATOR_PROVENANCE_SCOPE,
                skill=_OPERATOR_PROVENANCE_SKILL,
                session_id="operator",
                ts=ts,
            ),
        )
        written = summary_store.write(
            scope_id,
            summary.model_copy(
                update={
                    "directives": [cleared if d.id == directive_id else d for d in directives],
                    "updated_at": ts,
                }
            ),
        )
        _check_size(record_store, scope_id, written, fleet=fleet)
    return note.id


def _check_size(
    record_store: RecordStore, scope_id: str, written: ScopeSummary, *, fleet: FleetConfig
) -> None:
    """The own-directive size alerts after an operator write (slice 2); never raises."""
    from strata import memory_settings, metrics  # noqa: PLC0415

    metrics.check_directive_size(
        record_store,
        scope_id,
        written,
        config_path=memory_settings.project_config_path(),
        scope=fleet.get_scope(scope_id),
    )


def operator_restore_directive(
    scope_id: str,
    directive_id: str,
    reason: str,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    judge=None,  # noqa: ANN001 — strata.meaning_check.restore_judge's answer
    despite_conflict: bool = False,
):  # noqa: ANN201
    """Restore a retired directive of *scope_id*, in person (slice 4). The operator's door of
    :func:`strata.forgetting.restore_directive`: same id and bytes, the same mechanical checks,
    a ``directive_restored`` notice to the retirement's audience.

    With a *judge*, a restore that would set an inherited directive aside, or that cannot be
    checked, raises :class:`~strata.forgetting.RestoreNeedsConfirmation`; with none (and the
    check on) the 1.26 wording check does, naming the pair. *despite_conflict* is the operator
    going ahead."""
    from dataclasses import replace  # noqa: PLC0415

    from strata import meaning_check  # noqa: PLC0415
    from strata.forgetting import (  # noqa: PLC0415
        RestoreNeedsConfirmation,
        RestoreRefused,
        _meaning_check,
        _restorable,
        _wording_conflict,
        restore_locked,
    )

    retirement = record_store.retirement_for_directive(directive_id, scope_id=scope_id)
    if retirement is None:
        raise RestoreRefused(f"No retirement on record for {directive_id!r} in {scope_id!r}.")
    check = _meaning_check(
        scope_id,
        directive_id,
        reason,
        judge,
        fleet=fleet,
        record_store=record_store,
        summary_store=summary_store,
    )
    stopped = check is not None and check.status != meaning_check.FINE
    if stopped and not despite_conflict:
        raise RestoreNeedsConfirmation(
            check.as_dict(),
            f"{directive_id} was not restored yet: {meaning_check.describe(check.as_dict())}.",
        )
    wording = check is None
    accepted = check.as_dict() if stopped else None
    warning = None
    unchecked = judge is None and meaning_check.enabled()
    if unchecked:
        # every other refusal first: only a wording conflict is the operator's to override
        _, _, directive = _restorable(
            scope_id,
            directive_id,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            wording=False,
        )
        found = _wording_conflict(directive, scope_id, fleet, summary_store)
        if found is not None:
            refusal, pair = found
            hit = meaning_check.MeaningCheck(meaning_check.CONFLICT, conflict=pair).as_dict()
            warning = f"By wording, it {meaning_check.describe(hit)}."
            if not despite_conflict:
                raise RestoreNeedsConfirmation(hit, f"{refusal} {warning}")
            wording, accepted = False, hit
    restored = restore_locked(
        scope_id,
        directive_id,
        reason,
        restored_by="operator",
        fleet=fleet,
        record_store=record_store,
        summary_store=summary_store,
        wording=wording,
        accepted=accepted,
    )
    label = meaning_check.NOT_CHECKED if unchecked else None
    return replace(restored, label=label, warning=warning)
