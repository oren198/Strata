"""Human review (ADR 0018, #126): a person disposes of every directive change at level 1.

In a scope whose ``human_review`` level is 1 the judge still judges every contribution and its
verdict is recorded verbatim, but a judgment that would change the scope's directives is HELD
(disposition ``held``) and nothing is applied. A bound session's own ``strata_retire`` becomes a
held retirement request. The operator then approves or rejects each item.

This module is mechanical. It takes no scope manager, so an approval can never call the judge:
before it applies anything it re-runs the engine's mechanical checks against the CURRENT state
(that the targets still exist, that the contributor still holds the position, and that the
directive does not contradict what the scope now inherits). Approvals therefore work while the
judge is down.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from strata import meaning_check
from strata.locks import scope_lock
from strata.record_store import REVIEW_ACTIONS

if TYPE_CHECKING:
    from strata.fleet_config import FleetConfig
    from strata.record_store import RecordStore, RetirementRequest, ReviewAct
    from strata.summary_store import SummaryStore

#: The judge ops that change a scope's directives (ADR 0018 D5).
_HELD_OPS = ("append", "publish", "supersede", "retire")

#: The review dispositions (ADR 0018 D8).
HELD, APPROVED, REJECTED, LAPSED = "held", "approved", "rejected", "lapsed"
KEPT_CONTEXT = "kept_context"


class ReviewRefusal(Exception):  # noqa: N818 — a refusal of an act, named like PositionGateRefusal
    """An approval the re-check refused. Nothing changed; the item is still held."""


#: What the ``supervised`` fleet level holds (ADR 0020 D8): the removals. Additions apply.
_SUPERVISED_HELD_OPS = ("supersede", "retire")


def review_holds(judgment: Any, level: str = "manual") -> bool:  # noqa: ANN401
    """Would this judgment be held at *level* (``supervised`` or ``manual``)?

    ``manual`` (``human_review: 1``): a judgment the judge reads as binding
    (``accept_as_directive``) is held whatever the contribution was proposed as, and so is any
    judgment that carries an append, publish, supersede or retire op (ADR 0018 D5, D7). Context
    and decline are not. ``supervised`` holds only a judgment that carries a supersede or retire
    op: an addition still applies (ADR 0020 D8)."""
    if judgment.decision == "decline":
        return False
    if level == "supervised":
        return any(
            op.op in _SUPERVISED_HELD_OPS for op in getattr(judgment, "directive_ops", None) or []
        )
    return judgment.decision == "accept_as_directive" or any(
        op.op in _HELD_OPS for op in getattr(judgment, "directive_ops", None) or []
    )


def encode_held(judgment_json: str, summary_version: int) -> str:
    """The stored form of a held judgment: the judge's whole answer plus the version of the
    scope's summary it was judged against, so an approval can tell whether the scope moved on."""
    return json.dumps({"summary_version": summary_version, "judgment": json.loads(judgment_json)})


def _decode_held(raw: str) -> tuple[str, int | None]:
    data = json.loads(raw)
    if isinstance(data, dict) and "judgment" in data:
        return json.dumps(data["judgment"]), data.get("summary_version")
    return raw, None  # a bare judgment (no version recorded)


def operator_accepted_set_aside(
    record_store: RecordStore, scope_id: str, rule_id: str, text: str, context: str
) -> str | None:
    """#322: the operator-accepted label for *text* under *rule_id*, when the operator approved a
    note of *scope_id* with that same text that the set-aside check held for that rule, and the
    note's marked line is still in *context*; else ``None``. The record decides, never a label a
    text carries: only an approval writes this mark."""
    from strata import set_aside  # noqa: PLC0415
    from strata.scope_manager import marked_line, operator_accepted_label  # noqa: PLC0415

    body = " ".join(text.split())
    lines = set(context.split("\n"))
    for act in record_store.list_review_acts():
        if act.action != "approve" or act.scope_id != scope_id:
            continue
        stored = record_store.get_held_payload(act.item_id)
        contribution = record_store.get_contribution(act.item_id)
        if stored is None or contribution is None:
            continue
        held = json.loads(_decode_held(stored)[0]).get("inherited_relation")
        if not set_aside.is_held(held) or held.get("inherited_id") != rule_id:
            continue
        if " ".join(contribution.content.split()) != body:
            continue
        label = operator_accepted_label(held)
        if marked_line(contribution.content, label) in lines:
            return label
    return None


# -- the held list ----------------------------------------------------------------------------


@dataclass(frozen=True)
class HeldItem:
    id: str
    kind: str  # "judgment" or "retirement_request"
    scope_id: str
    held_at: str
    summary: str
    requester: str | None = None
    """The session that asked, for a retirement request; ``None`` for a judge-held item."""
    meaning: str | None = None
    """1.27: what the meaning check found on a restore request (operator surfaces only)."""

    weaker_than: dict | None = None
    """#321: the inherited rule and the note side by side, for a held note found weaker than the
    rule (see ``ScopeManagerJudgment.weaker_than``); ``None`` for every other item. Such an item
    also takes :func:`keep_context`."""


@dataclass(frozen=True)
class ReviewList:
    items: list[HeldItem]
    count: int
    oldest_age_seconds: float | None


def _parse(stamp: str) -> datetime:
    parsed = datetime.fromisoformat(stamp.replace(" ", "T"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _held_weaker(item_id: str, record_store: RecordStore) -> dict | None:
    """The held note's ``weaker_than``, when the operator can still choose a rule or context."""
    stored = record_store.get_held_payload(item_id)
    if stored is None:
        return None
    judgment = json.loads(_decode_held(stored)[0])
    if judgment.get("decision") != "accept_as_directive":
        return None
    return judgment.get("weaker_than")


def list_held(
    *, record_store: RecordStore, scope_id: str | None = None, now: datetime | None = None
) -> ReviewList:
    """Every held item (judgments and session retirement requests), with the count and the age
    of the oldest (ADR 0018 D4: a hold nobody gets to must be visible)."""
    items: list[HeldItem] = []
    for held in record_store.list_held_judgments(scope_id=scope_id):
        contribution = record_store.get_contribution(held.contribution_id)
        text = contribution.content if contribution is not None else ""
        items.append(
            HeldItem(
                held.contribution_id,
                "judgment",
                held.scope_id,
                held.held_at,
                text,
                weaker_than=_held_weaker(held.contribution_id, record_store),
            )
        )
    for request in record_store.list_retirement_requests(scope_id=scope_id, disposition=HELD):
        items.append(
            HeldItem(
                request.id,
                "retirement_request",
                request.scope_id,
                request.requested_at,
                f"retire {request.directive_id} ({request.kind}): {request.notice}",
                requester=request.actor_session_id,
            )
        )
    for restore in record_store.list_restore_requests(scope_id=scope_id, disposition=HELD):
        items.append(
            HeldItem(
                restore.id,
                "restore_request",
                restore.scope_id,
                restore.requested_at,
                f"restore {restore.directive_id}: {restore.reason}",
                requester=restore.actor_session_id,
                meaning=meaning_check.describe(restore.meaning_check),
            )
        )
    from strata import memory_settings as _ms  # noqa: PLC0415
    from strata import notices as _notices  # noqa: PLC0415

    overdue = {
        row["item_id"]
        for row in _notices.overdue_holds(
            record_store, scope_id=scope_id, config_path=_ms.project_config_path(), now=now
        )
    }
    for condense in record_store.list_held_condenses(scope_id=scope_id, disposition=HELD):
        items.append(
            HeldItem(
                condense.id,
                "condense",
                condense.scope_id,
                condense.created_at,
                f"a condensed context of {condense.new_words} words (from {condense.old_words}) "
                f"for the pending contribution(s) {', '.join(condense.contribution_ids)}: "
                f"{condense.reason}"
                + (" [ESCALATED: unacknowledged past the limit]" if condense.id in overdue else ""),
            )
        )
    items.sort(key=lambda item: _parse(item.held_at))
    now = now or datetime.now(tz=UTC)
    oldest = (now - _parse(items[0].held_at)).total_seconds() if items else None
    return ReviewList(items=items, count=len(items), oldest_age_seconds=oldest)


# -- what the contributing scope sees (ADR 0018 D6) ---------------------------------------------


def perspective_notes(scope_id: str, *, record_store: RecordStore) -> list[dict[str, str]]:
    """The labelled lines the CONTRIBUTING scope reads about its own reviewed items: a held
    proposal ("held for the operator: proposes ...; not binding"), then "approved -> directive
    <id>" or "rejected: <reason>". Descendants and publications never see these."""
    notes: list[dict[str, str]] = []
    for item in list_held(record_store=record_store, scope_id=scope_id).items:
        notes.append(
            {
                "id": item.id,
                "status": HELD,
                "text": f"held for the operator: proposes {item.summary}; not binding",
            }
        )
    for act in record_store.list_review_acts():
        if act.scope_id != scope_id:
            continue
        label = REVIEW_ACTIONS[act.action].note_label  # an unknown act is an error
        if act.action == "approve":
            text = f"{label} → directive {act.directive_id or act.item_id}"
        elif act.action == "reject":
            text = f"{label}: {act.reason}"
        elif act.action == "keep_context":
            text = f"{label}: {act.reason}" if act.reason else label
        else:
            text = f"{label}: the directive it targeted changed while it was held"
        notes.append({"id": act.item_id, "status": act.action, "text": text})
    return notes


# -- the held session request -------------------------------------------------------------------


def request_retirement(
    scope_id: str,
    directive_id: str,
    kind: str,
    notice: str,
    *,
    actor_session_id: str,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> RetirementRequest:
    """Record a bound session's own retire as a HELD request (level 1). Nothing changes: the
    directive keeps binding for everyone, and no notice goes out until the operator enacts it.

    The caller (``forgetting.retire_directive``) has already done the position check."""
    from strata.forgetting import RETIRE_KINDS  # noqa: PLC0415

    if fleet.get_scope(scope_id) is None:
        raise ValueError(f"Unknown scope {scope_id!r}.")
    if kind not in RETIRE_KINDS:
        raise ValueError(f"kind must be one of {RETIRE_KINDS}, got {kind!r}.")
    if not (notice and notice.strip()):
        raise ValueError("A retirement needs a notice.")
    summary = summary_store.read(scope_id)
    if summary is None or directive_id not in {d.id for d in summary.directives}:
        raise KeyError(
            f"Directive {directive_id!r} not found in scope {scope_id!r}'s current summary."
        )
    return record_store.append_retirement_request(
        scope_id=scope_id,
        directive_id=directive_id,
        kind=kind,  # type: ignore[arg-type]
        notice=notice.strip(),
        actor_session_id=actor_session_id,
    )


# -- approve / reject ---------------------------------------------------------------------------


def approve(
    item_id: str,
    *,
    operator: str,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    summary_max_words: int = 500,
    scope_manager: Any = None,
) -> ReviewAct:
    """The operator approves a held item: an act, recorded as one (ADR 0018 D4).

    The judge's ops are applied unchanged through the SAME amendment writer today's path uses,
    after the mechanical re-check; the resulting directive is the scope's own. A failed check
    raises :class:`ReviewRefusal` and nothing changes. A directive that was superseded or
    retired while the item was held makes it lapse instead."""
    if item_id.startswith("hc_"):
        return approve_held_condense(
            item_id,
            operator=operator,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            scope_manager=scope_manager,
            summary_max_words=summary_max_words,
        ).act
    if item_id.startswith("rs_"):
        return _approve_restore_request(
            item_id,
            operator=operator,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
        )
    if item_id.startswith("rr_"):
        return _approve_request(
            item_id,
            operator=operator,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
        )
    return _approve_judgment(
        item_id,
        operator=operator,
        fleet=fleet,
        record_store=record_store,
        summary_store=summary_store,
        summary_max_words=summary_max_words,
    )


def reject(
    item_id: str,
    reason: str,
    *,
    operator: str,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    scope_manager: Any = None,
    summary_max_words: int = 500,
) -> ReviewAct:
    """The operator rejects a held item. The reason is recorded and reaches the scope as
    evidence; nothing enters. A rejected item stays in the record."""
    if not (reason and reason.strip()):
        raise ValueError("A reject needs a reason.")
    reason = reason.strip()
    if item_id.startswith("hc_"):
        return reject_held_condense(
            item_id,
            reason,
            operator=operator,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            scope_manager=scope_manager,
            summary_max_words=summary_max_words,
        ).act
    if item_id.startswith("rs_"):
        restore = _held_restore(item_id, record_store)
        with scope_lock(restore.scope_id):
            record_store.set_restore_request_disposition(item_id, REJECTED, resolution=reason)
            return record_store.append_review_act(
                item_id=item_id,
                scope_id=restore.scope_id,
                action="reject",
                actor=operator,
                reason=reason,
                directive_id=restore.directive_id,
            )
    if item_id.startswith("rr_"):
        request = _held_request(item_id, record_store)
        with scope_lock(request.scope_id):
            record_store.set_request_disposition(item_id, REJECTED, reason=reason)
            return record_store.append_review_act(
                item_id=item_id,
                scope_id=request.scope_id,
                action="reject",
                actor=operator,
                reason=reason,
                directive_id=request.directive_id,
            )
    judgment, contribution = _held_judgment(item_id, record_store)
    with scope_lock(contribution.scope_id):
        record_store.set_judgment_disposition(item_id, REJECTED)
        return record_store.append_review_act(
            item_id=item_id,
            scope_id=contribution.scope_id,
            action="reject",
            actor=operator,
            reason=reason,
        )


def _held_request(item_id: str, record_store: RecordStore) -> RetirementRequest:
    request = record_store.get_retirement_request(item_id)
    if request is None or request.disposition != HELD:
        raise ReviewRefusal(f"{item_id} is not a held retirement request.")
    return request


def _held_restore(item_id: str, record_store: RecordStore):  # noqa: ANN202
    request = record_store.get_restore_request(item_id)
    if request is None or request.disposition != HELD:
        raise ReviewRefusal(f"{item_id} is not a held restore request.")
    return request


def _approve_restore_request(
    item_id: str,
    *,
    operator: str,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> ReviewAct:
    """Approve a session's held restore: the directive comes back under its original id and
    bytes, with a ``rule_change`` row naming the scope that asked and the operator who approved.
    If it is no longer retired (the operator restored it meanwhile) the request lapses."""
    from strata.forgetting import RestoreRefused, restore_locked  # noqa: PLC0415

    request = _held_restore(item_id, record_store)
    # restore_locked takes the scope lock itself (it is not re-entrant): none is held here
    retirement = record_store.retirement_for_directive(
        request.directive_id, scope_id=request.scope_id
    )
    if retirement is None or record_store.restoration_of(retirement.id) is not None:
        record_store.set_restore_request_disposition(item_id, LAPSED)
        return record_store.append_review_act(
            item_id=item_id,
            scope_id=request.scope_id,
            action="lapse",
            actor=operator,
            directive_id=request.directive_id,
        )
    try:
        restore_locked(
            request.scope_id,
            request.directive_id,
            request.reason,
            restored_by=f"operator-approved:{operator}",
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            # a checked request: the operator approves what the check said, wording or not
            wording=request.meaning_check is None,
            accepted=(request.meaning_check or {}).get("conflict"),
        )
    except RestoreRefused as exc:
        raise ReviewRefusal(str(exc)) from exc
    record_store.set_restore_request_disposition(item_id, APPROVED)
    _record_rule_changes(
        record_store,
        [_RequestOp("restore")],
        scope_id=request.scope_id,
        requester=request.scope_id,
        contribution_id=None,
        operator=operator,
    )
    return record_store.append_review_act(
        item_id=item_id,
        scope_id=request.scope_id,
        action="approve",
        actor=operator,
        directive_id=request.directive_id,
    )


def _held_judgment(item_id: str, record_store: RecordStore):  # noqa: ANN202
    judgment = record_store.get_judgment(item_id)
    contribution = record_store.get_contribution(item_id)
    if judgment is None or contribution is None or judgment.disposition != HELD:
        raise ReviewRefusal(f"{item_id} is not a held item.")
    return judgment, contribution


@dataclass(frozen=True)
class _RequestOp:
    """The one op a held session retirement request stands for, shaped like a judge op."""

    op: str
    contribution_id: str | None = None


def _approve_request(
    item_id: str,
    *,
    operator: str,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> ReviewAct:
    from strata.app import recover_amendment_intents  # noqa: PLC0415
    from strata.forgetting import _retire_locked  # noqa: PLC0415

    request = _held_request(item_id, record_store)
    with scope_lock(request.scope_id):
        # finish what a death during an earlier approval left pending (the intent journal)
        recover_amendment_intents(
            request.scope_id, fleet=fleet, record_store=record_store, summary_store=summary_store
        )
        summary = summary_store.read(request.scope_id)
        live = {d.id for d in summary.directives} if summary is not None else set()
        if request.directive_id not in live and any(
            r.directive_id == request.directive_id
            and r.retired_by in ("scope-session", "operator-approved")
            and r.actor_session_id == request.actor_session_id
            for r in record_store.list_retirements(scope_id=request.scope_id)
        ):
            # a crash after the retirement and before the disposition: record the approval only
            record_store.set_request_disposition(item_id, APPROVED)
            return record_store.append_review_act(
                item_id=item_id,
                scope_id=request.scope_id,
                action="approve",
                actor=operator,
                reason="already enacted; recorded the approval",
                directive_id=request.directive_id,
            )
        if summary is None or request.directive_id not in live:
            # the SAME directive must still stand; if it was superseded or retired meanwhile
            # the request lapses and nothing is applied (ADR 0018 D5)
            record_store.set_request_disposition(item_id, LAPSED)
            return record_store.append_review_act(
                item_id=item_id,
                scope_id=request.scope_id,
                action="lapse",
                actor=operator,
                directive_id=request.directive_id,
            )
        _retire_locked(
            request.scope_id,
            request.directive_id,
            request.kind,
            request.notice,
            actor_session_id=request.actor_session_id,  # the requester
            retired_by="operator-approved",  # 1.25: the operator enacted it; restoring is theirs
            cause="act",
            end_condition=None,
            evidence_contribution_id=None,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
        )
        record_store.set_request_disposition(item_id, APPROVED)
        _record_rule_changes(
            record_store,
            [_RequestOp("retire")],
            scope_id=request.scope_id,
            requester=request.scope_id,
            contribution_id=None,
            operator=operator,
        )
        return record_store.append_review_act(  # the enactor
            item_id=item_id,
            scope_id=request.scope_id,
            action="approve",
            actor=operator,
            directive_id=request.directive_id,
        )


def _approve_judgment(
    item_id: str,
    *,
    operator: str,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    summary_max_words: int,
) -> ReviewAct:
    from strata import relations, set_aside  # noqa: PLC0415
    from strata.app import (  # noqa: PLC0415
        _read_judge_inputs,
        _write_amendment,
        recover_amendment_intents,
    )
    from strata.scope_manager import (  # noqa: PLC0415
        ScopeManagerJudgment,
        _append_line,
        _apply_amendment,
        _first_inherited_conflict,
        _follows_sets_aside,
        _inherited_directive_texts,
        append_member_line,
        inherited_word_list_hit,
        marked_line,
        operator_accepted_label,
        weaker_line,
    )

    held_row, contribution = _held_judgment(item_id, record_store)
    scope = fleet.get_scope(contribution.scope_id)
    if scope is None:
        raise ReviewRefusal(f"scope {contribution.scope_id!r} no longer exists.")
    stored = record_store.get_held_payload(item_id)
    if stored is None:
        raise ReviewRefusal(f"{item_id} has no stored judgment to apply.")
    payload_json, held_version = _decode_held(stored)
    payload = ScopeManagerJudgment.model_validate_json(payload_json)
    with scope_lock(scope.id):
        # finish what a death after a summary write left pending (v1.22): the intent journal
        recover_amendment_intents(
            scope.id, fleet=fleet, record_store=record_store, summary_store=summary_store
        )
        current = summary_store.read(scope.id)
        live = {d.id for d in current.directives} if current is not None else set()
        if _already_applied(contribution.id, record_store):
            # a crash after the write and before the disposition: record what was written
            held_weaker = payload.weaker_than and payload.decision == "accept_as_directive"
            if held_weaker and contribution.id not in live:  # keep_context wrote it
                return _record_kept(item_id, scope.id, operator, record_store)
            record_store.set_judgment_disposition(item_id, APPROVED)
            return record_store.append_review_act(
                item_id=item_id,
                scope_id=scope.id,
                action="approve",
                actor=operator,
                reason="already applied; recorded the approval",
                directive_id=_minted_id(payload, contribution.id),
            )
        # -- the mechanical re-check: no judge call ------------------------------------------
        lapsed = False
        for op in payload.directive_ops:
            if op.op == "supersede" and op.id not in live:
                raise ReviewRefusal(
                    f"supersede target {op.id} is no longer in {scope.id}'s directives; "
                    "reject the item, or have the contributor re-propose."
                )
            if op.op == "retire" and op.id not in live:
                lapsed = True
        if lapsed:
            record_store.set_judgment_disposition(item_id, LAPSED)
            return record_store.append_review_act(
                item_id=item_id,
                scope_id=scope.id,
                action="lapse",
                actor=operator,
                reason="the directive it targeted was superseded or retired while held",
            )
        admits = [op for op in payload.directive_ops if op.op in ("append", "publish")]
        binds = bool(admits) or payload.decision == "accept_as_directive"
        if binds and contribution.contributor.scope_id != scope.id:
            raise ReviewRefusal(
                f"the contributor is bound to {contribution.contributor.scope_id!r}, not "
                f"{scope.id!r}: only a session bound to the scope may propose its directives."
            )
        warned: tuple[str, str, str] | None = None
        if admits:
            inputs = _read_judge_inputs(
                scope=scope, fleet=fleet, record_store=record_store, summary_store=summary_store
            )
            inherited = _inherited_directive_texts(
                inputs.ancestor_directives, inputs.operator_memory
            )
            for op in admits:
                text = op.content or contribution.content
                hit = _first_inherited_conflict(text, inherited)
                # a hit the judge's `follows` answer set aside when the item was judged (#284)
                if hit is not None and not _follows_sets_aside(
                    text, inherited, payload.directive_relation
                ):
                    directive_id, origin, _reason = hit
                    raise ReviewRefusal(
                        f"it now contradicts the inherited directive {directive_id} ({origin}); "
                        "a scope's own directive may never contradict what it inherits, even "
                        "when enacted in person."
                    )
                warned = warned or inherited_word_list_hit(
                    op.content or contribution.content, inherited
                )
        # -- apply, through the same writer the accept path uses -----------------------------
        directive_id = _minted_id(payload, contribution.id)
        # The judge's context rewrite REPLACES the whole context. Apply it only if the scope's
        # summary has not moved since the hold; otherwise keep the current context and apply the
        # directive ops alone, so context admitted meanwhile is never wiped.
        current_version = current.version if current is not None else 0
        apply_context = held_version is not None and current_version == held_version
        new_context = payload.new_context if apply_context else None
        listed = relations.flagged(payload.inherited_relation, payload.directive_relation)
        aside = set_aside.is_held(payload.inherited_relation) and not admits
        if aside:
            # #322: held by the set-aside check. Approving enters the note's own text under the
            # operator's mark, on the context as it is now (moved or not): the Needs-you line the
            # hold carried is never written, and no unmarked copy of the note enters.
            new_context = _append_line(
                current.context if current is not None else "",
                marked_line(
                    contribution.content, operator_accepted_label(payload.inherited_relation)
                ),
            )
            payload = payload.model_copy(update={"new_context": new_context})
            apply_context = True
        elif listed and not admits and new_context is None:
            # held for a word-list hit: approving must still enter the note itself
            kept_text = current.context if current is not None else ""
            new_context = (
                _append_line(kept_text, weaker_line(contribution, payload.weaker_than["rule_id"]))
                if payload.weaker_than and payload.decision == "accept_as_context"
                else append_member_line(kept_text, contribution)
            )
            payload = payload.model_copy(update={"new_context": new_context})
            apply_context = True
        if aside:
            how = "entered the note with the operator's mark"
        elif payload.new_context is None:
            how = None
        elif apply_context:
            how = "applied the judge's context rewrite"
        else:
            how = "kept the current context: the scope's summary changed since the hold"
        if payload.new_summary is not None or ((listed or aside) and new_context is not None):
            fresh = payload.model_copy(
                update={
                    "new_summary": _apply_amendment(
                        scope=scope,
                        current_summary=current,
                        contribution=contribution,
                        ops=payload.directive_ops,
                        new_context=new_context,
                    )
                }
            )
            _write_amendment(
                fresh,
                scope=scope,
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
                summary_max_words=summary_max_words,
                previous_summary=current,
                retirements=[
                    (d, payload.reasoning, payload.retirement_circumstances().get(d))
                    for d in payload.retired_directive_ids
                ],
                removals=[(d, contribution.id) for d in payload.removed_directive_ids],
                withdraw_reasoning=payload.reasoning,
                judged_contribution_ids=[contribution.id],
                removed_by="operator",
            )
        if warned is not None:
            # 1.25 B5: a word list warns the operator; the approval is the operator's act
            from strata import alerts  # noqa: PLC0415

            reason = (
                f"a word list matched ({warned[2]}) against the inherited directive "
                f"{warned[0]} ({warned[1]})"
            )
            how = "; ".join(filter(None, [how, f"warning: {reason}"]))
            alerts.on_list_hit(record_store, scope.id, item_id, reason, held=False)
        record_store.set_judgment_disposition(item_id, APPROVED)
        _record_rule_changes(
            record_store,
            payload.directive_ops,
            scope_id=scope.id,
            requester=contribution.contributor.scope_id,
            contribution_id=contribution.id,
            operator=operator,
        )
        return record_store.append_review_act(
            item_id=item_id,
            scope_id=scope.id,
            action="approve",
            actor=operator,
            reason=how,
            directive_id=directive_id,
        )


def _record_kept(
    item_id: str, scope_id: str, operator: str, record_store: RecordStore
) -> ReviewAct:
    record_store.set_judgment_disposition(item_id, KEPT_CONTEXT)
    return record_store.append_review_act(
        item_id=item_id, scope_id=scope_id, action="keep_context", actor=operator, reason=None
    )


def keep_context(
    item_id: str,
    *,
    operator: str,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    summary_max_words: int = 500,
) -> ReviewAct:
    """The operator stores a held weaker note as context, not as a rule (#321): an act, like
    approve and reject. The note's own words are appended to the current context; no directive
    changes, so a rule the note meant to replace still stands."""
    from strata.app import _write_amendment, recover_amendment_intents  # noqa: PLC0415
    from strata.scope_manager import (  # noqa: PLC0415
        ScopeManagerJudgment,
        _append_line,
        _apply_amendment,
        weaker_line,
    )

    refusal = f"{item_id} is not a held note that was found weaker than an inherited rule."
    if not item_id.startswith("c_"):
        raise ReviewRefusal(refusal)
    _row, contribution = _held_judgment(item_id, record_store)
    scope = fleet.get_scope(contribution.scope_id)
    if scope is None:
        raise ReviewRefusal(f"scope {contribution.scope_id!r} no longer exists.")
    stored = record_store.get_held_payload(item_id)
    payload = ScopeManagerJudgment.model_validate_json(_decode_held(stored)[0]) if stored else None
    if payload is None or not payload.weaker_than or payload.decision != "accept_as_directive":
        raise ReviewRefusal(refusal)
    with scope_lock(scope.id):
        recover_amendment_intents(
            scope.id, fleet=fleet, record_store=record_store, summary_store=summary_store
        )
        current = summary_store.read(scope.id)
        if _already_applied(contribution.id, record_store):
            if current is not None and contribution.id in {d.id for d in current.directives}:
                raise ReviewRefusal(f"{item_id} was already stored as a rule; approve it.")
            return _record_kept(item_id, scope.id, operator, record_store)
        context = _append_line(
            current.context if current is not None else "",
            weaker_line(contribution, payload.weaker_than["rule_id"]),
        )
        fresh = payload.model_copy(
            update={
                "decision": "accept_as_context",
                "directive_ops": [],
                "withdraw_published": [],
                "context_sources": [],
                "context_plan": None,
                "removed_reasons": {},
                "new_context": context,
                "new_summary": _apply_amendment(
                    scope=scope,
                    current_summary=current,
                    contribution=contribution,
                    ops=[],
                    new_context=context,
                ),
            }
        )
        _write_amendment(
            fresh,
            scope=scope,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            summary_max_words=summary_max_words,
            previous_summary=current,
            retirements=[],
            removals=[],
            withdraw_reasoning=payload.reasoning,
            judged_contribution_ids=[contribution.id],
            removed_by="operator",
        )
        return _record_kept(item_id, scope.id, operator, record_store)


def _record_rule_changes(
    record_store: RecordStore,
    ops: Any,  # noqa: ANN401 — the held judgment's directive ops
    *,
    scope_id: str,
    requester: str,
    contribution_id: str | None,
    operator: str,
) -> None:
    """Slice 5 (plan-1240 acceptance): an approval writes one ``rule_change`` row per op it
    APPLIED, naming the scope that asked and the operator who approved. A lapse, a refusal and a
    reject never reach this. Best effort: a metrics write never changes an approval."""
    from strata import memory_settings, metrics  # noqa: PLC0415

    try:
        events = metrics.rule_change_events(
            ops,
            scope_id=scope_id,
            requester_scope_of={},
            default_requester=requester,
            session_id=None,
        )
        events = [
            replace(
                event,
                detail={
                    **(event.detail or {}),
                    "contribution_id": contribution_id,
                    "approved_by": operator,
                },
            )
            for event in events
        ]
        config = memory_settings.project_config_path()
        record_store.record_metric_events(
            events,
            retention_days=memory_settings.read(config, memory_settings.METRICS_RETENTION_DAYS),
        )
    except Exception:  # noqa: BLE001
        metrics.log_failure_once("rule_change rows of an approval", RuntimeError("write failed"))


def _minted_id(payload: Any, contribution_id: str) -> str | None:
    """The directive an append/publish op mints: its id is the contribution's own."""
    admits = any(op.op in ("append", "publish") for op in payload.directive_ops)
    return contribution_id if admits else None


def _already_applied(contribution_id: str, record_store: RecordStore) -> bool:
    """Did an earlier approval of this item write its amendment and die before recording the
    disposition? The amendment intent journal answers it (v1.22): the writer records an intent
    before the summary file is written and marks it done after the last step, and recovery (run
    just before this check, under the scope lock) finishes a pending intent whose file was
    written, so "done" means exactly "this item's amendment was applied", whatever its ops were."""
    intent = record_store.intent_for_contribution(contribution_id)
    return intent is not None and intent.state == "done"


# -- a held condense (1.24 slice 2c) -------------------------------------------------------------


@dataclass
class CondenseResolution:
    """What resolving a held condense did: the review act, and one result per waiting contribution
    (a ``ContributionOutcome``, or the ``JudgeUnavailable`` when its verdict attempt failed)."""

    act: ReviewAct
    outcomes: list[Any]


def _held_condense(item_id: str, record_store: RecordStore):  # noqa: ANN202
    held = record_store.get_held_condense(item_id)
    if held is None or held.disposition != HELD:
        raise ReviewRefusal(f"{item_id} is not a held condense.")
    return held


def show_held(item_id: str, *, record_store: RecordStore) -> dict[str, Any]:
    """What the operator reads before acting on a held condense: the proposed text, its drop list
    and why it was held."""
    held = record_store.get_held_condense(item_id)
    if held is None:
        raise KeyError(f"{item_id} is not a held condense.")
    return {
        "id": held.id,
        "kind": "condense",
        "scope_id": held.scope_id,
        "disposition": held.disposition,
        "contribution_ids": held.contribution_ids,
        "old_words": held.old_words,
        "new_words": held.new_words,
        "reason": held.reason,
        "proposed_context": held.new_context,
        "dropped_note_ids": held.dropped_note_ids,
        "summary_version": held.summary_version,
    }


def _rejudge_waiting(
    contribution_ids: list[str],
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    scope_manager: Any,
    summary_max_words: int,
) -> list[Any]:
    from strata.app import JudgeUnavailable, rejudge_contribution  # noqa: PLC0415

    results: list[Any] = []
    for contribution_id in contribution_ids:
        try:
            results.append(
                rejudge_contribution(
                    contribution_id,
                    fleet=fleet,
                    record_store=record_store,
                    summary_store=summary_store,
                    scope_manager=scope_manager,
                    summary_max_words=summary_max_words,
                )
            )
        except JudgeUnavailable as exc:
            results.append(exc)
    return results


def approve_held_condense(
    item_id: str,
    *,
    operator: str,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    scope_manager: Any,
    summary_max_words: int = 500,
) -> CondenseResolution:
    """Write the proposed context as an operator act, then IMMEDIATELY run the verdict for each
    contribution it was for (the rejudge path: one verdict call, no condense, since the context
    is now within budget). A refused approval changes nothing. A failed verdict leaves the
    contribution pending with its named class; the approved context stays."""
    if scope_manager is None:
        raise ReviewRefusal("approving a held condense runs the verdict, which needs the judge.")
    from strata.app import write_condensed_context  # noqa: PLC0415

    held = _held_condense(item_id, record_store)
    scope = fleet.get_scope(held.scope_id)
    if scope is None:
        raise ReviewRefusal(f"scope {held.scope_id} no longer exists.")
    with scope_lock(held.scope_id):
        current = summary_store.read(held.scope_id)
        version = current.version if current is not None else 0
        if current is None or version != held.summary_version:
            raise ReviewRefusal(
                f"{item_id} was proposed against summary version {held.summary_version}, but "
                f"{held.scope_id} is now at version {version}. Do not approve it: reject it, and "
                "the engine will retry with a fresh condense."
            )
        write_condensed_context(
            removed_by="operator",
            scope=scope,
            current=current,
            new_context=held.new_context,
            raw_lineage=held.lineage,
            dropped=held.dropped_note_ids,
            judged=held.contribution_ids,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            summary_max_words=summary_max_words,
        )
        record_store.set_held_condense_disposition(
            item_id, APPROVED, note=f"approved by {operator}"
        )
        act = record_store.append_review_act(
            item_id=item_id, scope_id=held.scope_id, action="approve", actor=operator
        )
    outcomes = _rejudge_waiting(
        held.contribution_ids,
        fleet=fleet,
        record_store=record_store,
        summary_store=summary_store,
        scope_manager=scope_manager,
        summary_max_words=summary_max_words,
    )
    return CondenseResolution(act, outcomes)


def reject_held_condense(
    item_id: str,
    reason: str,
    *,
    operator: str,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    scope_manager: Any,
    summary_max_words: int = 500,
) -> CondenseResolution:
    """Reject = retry: mark the row ``retried``, then IMMEDIATELY run a fresh attempt for each
    waiting contribution (condense again, then the verdict). A new hold makes a new row."""
    if not (reason and reason.strip()):
        raise ValueError("A reject needs a reason.")
    if scope_manager is None:
        raise ReviewRefusal("retrying a held condense runs the judge, which is not available.")
    held = _held_condense(item_id, record_store)
    with scope_lock(held.scope_id):
        record_store.set_held_condense_disposition(item_id, "retried", note=reason.strip())
        act = record_store.append_review_act(
            item_id=item_id,
            scope_id=held.scope_id,
            action="reject",
            actor=operator,
            reason=reason.strip(),
        )
    outcomes = _rejudge_waiting(
        held.contribution_ids,
        fleet=fleet,
        record_store=record_store,
        summary_store=summary_store,
        scope_manager=scope_manager,
        summary_max_words=summary_max_words,
    )
    return CondenseResolution(act, outcomes)
