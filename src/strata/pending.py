"""The pending list (1.24.0 slice 3, ADR 0020 D2/D11/D17).

Today a scope only learns that its contribution was declined, or that an engine gate withheld
its change, if it goes looking in the record. A scope now sees ONE list of what is waiting on
it, first in its perspective, every session, until each item is handled.

Five kinds of item, each with a stable id:

=================  ======================================================  ===================
kind               source                                                  id
=================  ======================================================  ===================
``declined``       a judgment that declined a contribution this scope      ``pn_…`` (notice)
                   made, whichever scope judged it (D11)
``not_stored``     an admit that stored nothing, or whose change an        ``pn_…`` (notice)
                   engine gate withheld
``retire_proposal`` an open ``judge_proposal`` candidate on this scope's    ``rc_…`` (candidate)
                   directive
``suggested_wording`` an open wording / ratification proposal               ``dp_…`` (proposal)
``held_review``    a judgment held for the operator (shown read-only)      ``held_<contribution>``
=================  ======================================================  ===================

When nothing is pending the perspective carries NO ``pending`` key and is byte for byte what it
was before this slice. The module only reads the record and writes the pending tables and the
metrics rows (``pending_shown``, ``pending_handled``, ``pending_escalation``); it never changes
what a judge sees or decides.
"""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from strata import health as _health
from strata import memory_settings as _memory_settings
from strata import metrics as _metrics
from strata import notices as _notices
from strata.locks import scope_lock
from strata.record_store import PendingNoticeInput, is_engine_note, is_refresh_notice

#: The characters of a contribution's text shown in an item's ``about``.
ABOUT_CHARS = 120

#: The one fixed sentence the session-start hook adds (test-pinned). Static: the hook never opens
#: the store.
SESSION_START_SENTENCE = (
    "Your perspective starts with a pending list: handle those items before other work."
)

HOW_TO_HANDLE = {
    "declined": (
        "Contribute it again with strata_contribute, passing answers_pending=<this item's id>, "
        "or dismiss it with strata_dismiss_pending(item_id, reason)."
    ),
    "not_stored": (
        "Contribute it again with strata_contribute, passing answers_pending=<this item's id>, "
        "or dismiss it with strata_dismiss_pending(item_id, reason)."
    ),
    "retire_proposal": (
        "Retire the directive with strata_retire, or dismiss the proposal with "
        "strata_dismiss_candidate. The directive binds until you do."
    ),
    "suggested_wording": (
        "Adopt it by contributing the wording as your own decision (strata_contribute, "
        "adopted_from=<the contribution id>), or dismiss it with "
        "strata_dismiss_pending(item_id, reason)."
    ),
    "held_review": "Waiting for the operator; there is nothing for you to do.",
    "memory_health": (
        "Nothing is lost: your contributions are kept and judged again. Tell the operator if it "
        "continues. It closes by itself at the next verdict; dismiss it with "
        "strata_dismiss_pending(item_id, reason)."
    ),
}

#: Group order in the list: declined and not_stored first (newest first), then the rest.
_KIND_ORDER = (
    "memory_health",
    "declined",
    "not_stored",
    "retire_proposal",
    "suggested_wording",
    "held_review",
)

HELD_REASON = "waiting for the operator"

KIND_SHOWN = "pending_shown"
KIND_HANDLED = "pending_handled"
KIND_ESCALATION = "pending_escalation"


# -- the notices a judgment produces ---------------------------------------------------------------


def notices_for_judgment(judgment: Any) -> list[PendingNoticeInput]:  # noqa: ANN401
    """The pending notices a single judgment produces: a decline, or a not-stored admit."""
    contribution_id = getattr(judgment, "contribution_id", None)
    if judgment.decision == "decline":
        return [PendingNoticeInput("declined", judgment.reasoning)]
    if contribution_id is not None and contribution_id in judgment.not_stored:
        return [PendingNoticeInput("not_stored", judgment.not_stored[contribution_id])]
    if judgment.not_stored:  # a single judgment holds exactly one entry
        return [PendingNoticeInput("not_stored", next(iter(judgment.not_stored.values())))]
    return []


def notices_for_verdict(batch: Any, verdict: Any) -> list[PendingNoticeInput]:  # noqa: ANN401
    """The pending notices a batch produces for ONE member."""
    if verdict.decision == "decline":
        return [PendingNoticeInput("declined", verdict.reasoning)]
    if verdict.contribution_id in batch.not_stored:
        return [PendingNoticeInput("not_stored", batch.not_stored[verdict.contribution_id])]
    return []


# -- composing the list ---------------------------------------------------------------------------


def _utc(stamp: str) -> datetime:
    return datetime.strptime(stamp[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)


def _about_contribution(record_store: Any, contribution_id: str) -> dict[str, str]:  # noqa: ANN401
    contribution = record_store.get_contribution(contribution_id)
    text = "" if contribution is None else contribution.content
    return {"contribution_id": contribution_id, "text": text[:ABOUT_CHARS]}


def _open_items(
    record_store: Any,  # noqa: ANN401
    scope_id: str,
    *,
    directive_content: Mapping[str, str] | None,
    config_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Every open item for *scope_id*, in list order (before the cap)."""
    grouped: dict[str, list[dict[str, Any]]] = {kind: [] for kind in _KIND_ORDER}
    health = _health.open_item(record_store, scope_id, config_path=config_path)
    if health is not None:
        grouped["memory_health"].append({**health, "kind": "memory_health"})
    for notice in record_store.list_pending_notices(scope_id=scope_id):
        grouped[notice.kind].append(
            {
                "id": notice.id,
                "kind": notice.kind,
                "since": notice.created_at,
                "about": _about_contribution(record_store, notice.contribution_id),
                "reason": notice.reason,
            }
        )
    for candidate in record_store.list_retirement_candidates(scope_id=scope_id):
        # a directive that was replaced or retired is not asked about
        if candidate.ground != "judge_proposal":
            continue
        if directive_content is not None and candidate.directive_id not in directive_content:
            continue
        grouped["retire_proposal"].append(
            {
                "id": candidate.id,
                "kind": "retire_proposal",
                "since": candidate.opened_at,
                "about": {
                    "directive_id": candidate.directive_id,
                    "content": (directive_content or {}).get(candidate.directive_id, ""),
                },
                "reason": candidate.note or "",
            }
        )
    for proposal in record_store.list_directive_proposals(scope_id=scope_id, states=("open",)):
        grouped["suggested_wording"].append(
            {
                "id": proposal.id,
                "kind": "suggested_wording",
                "since": proposal.created_at,
                "about": _about_contribution(record_store, proposal.contribution_id),
                "reason": proposal.wording,
            }
        )
    for held in record_store.list_held_judgments(scope_id=scope_id):
        grouped["held_review"].append(
            {
                "id": f"held_{held.contribution_id}",
                "kind": "held_review",
                "since": held.held_at,
                "about": _about_contribution(record_store, held.contribution_id),
                "reason": HELD_REASON,
            }
        )
    for restore in record_store.list_restore_requests(scope_id=scope_id, disposition="held"):
        grouped["held_review"].append(
            {
                "id": f"held_{restore.id}",
                "kind": "held_review",
                "since": restore.requested_at,
                "about": {
                    "contribution_id": restore.directive_id,
                    "text": f"restore {restore.directive_id}: {restore.reason}"[:ABOUT_CHARS],
                },
                "reason": HELD_REASON,
            }
        )
    # Newest first for the two notice kinds together; the other groups keep their store order.
    notices = sorted(
        [*grouped["declined"], *grouped["not_stored"]], key=lambda item: item["since"], reverse=True
    )
    ordered = [*grouped["memory_health"], *notices]
    for kind in ("retire_proposal", "suggested_wording", "held_review"):
        ordered.extend(grouped[kind])
    for item in ordered:
        item["how_to_handle"] = HOW_TO_HANDLE[item["kind"]]
    return ordered


def _emit(record_store: Any, events: list[_metrics.MetricEvent], config_path: Path | None) -> None:  # noqa: ANN401
    if events:
        record_store.record_metric_events(
            events,
            retention_days=_memory_settings.read(
                config_path, _memory_settings.METRICS_RETENTION_DAYS
            ),
            busy_timeout_ms=_metrics.READ_METRICS_BUSY_MS,
        )


def _escalate(
    record_store: Any,  # noqa: ANN401
    scope_id: str,
    items: Sequence[dict[str, Any]],
    *,
    config_path: Path | None,
    now: datetime,
    session_id: str | None,
) -> dict[str, dict[str, str]]:
    """Escalate every open item past a threshold (sessions OR days, whichever comes first), and
    return ``{item_id: {"at": ..., "reason": ...}}`` for every escalated item, old and new."""
    sessions_limit = _memory_settings.read(config_path, _memory_settings.PENDING_ESCALATE_SESSIONS)
    days_limit = _memory_settings.read(config_path, _memory_settings.PENDING_ESCALATE_DAYS)
    shown = record_store.pending_shown_info([item["id"] for item in items])
    done = {row["item_id"]: row for row in record_store.list_pending_escalations(scope_id=scope_id)}
    events: list[_metrics.MetricEvent] = []
    for item in items:
        if item["kind"] == "held_review" or item["id"] in done:
            continue  # the operator's own queue never escalates against the scope
        reason = None
        if sessions_limit and shown.get(item["id"], ("", 0))[1] >= sessions_limit:
            reason = "sessions"
        elif days_limit and (now - _utc(item["since"])).days >= days_limit:
            reason = "days"
        if reason is None:
            continue
        if record_store.escalate_pending(
            item_id=item["id"], scope_id=scope_id, kind=item["kind"], reason=reason
        ):
            events.append(
                _metrics.MetricEvent(
                    kind=KIND_ESCALATION,
                    scope_id=scope_id,
                    session_id=session_id,
                    value=1,
                    detail={"item_id": item["id"], "item_kind": item["kind"], "by": reason},
                )
            )
    _emit(record_store, events, config_path)
    return {
        row["item_id"]: {"at": row["escalated_at"], "reason": row["reason"]}
        for row in record_store.list_pending_escalations(scope_id=scope_id)
    }


def build_pending(
    record_store: Any,  # noqa: ANN401
    scope_id: str,
    *,
    session_id: str | None,
    config_path: Path | None,
    directive_content: Mapping[str, str] | None = None,
    now: datetime | None = None,
    record_shown: bool = True,
) -> dict[str, Any] | None:
    """The ``pending`` block for *scope_id*, or ``None`` when nothing is pending (the perspective
    then carries no key at all). Best-effort in everything it writes: a failure to record what was
    shown never changes the block."""
    now = now or datetime.now(UTC)
    try:
        items = _open_items(
            record_store,
            scope_id,
            directive_content=directive_content,
            config_path=config_path,
        )
    except Exception as exc:  # noqa: BLE001 — an unreadable pending table never fails a read
        _metrics.log_failure_once("the pending list", exc)
        return None
    if not items:
        return None
    cap = _memory_settings.read(config_path, _memory_settings.PENDING_SHOWN_MAX)
    shown = items if cap == 0 else items[:cap]
    try:
        if record_shown and session_id:
            # Shown FIRST: the read that shows an item to its Nth distinct session is the one
            # that escalates it.
            first = record_store.pending_shown_info([item["id"] for item in shown])
            record_store.record_pending_shown(
                scope_id=scope_id, item_ids=[item["id"] for item in shown], session_id=session_id
            )
            _emit(
                record_store,
                [
                    _metrics.MetricEvent(
                        kind=KIND_SHOWN,
                        scope_id=scope_id,
                        session_id=session_id,
                        value=1,
                        detail={"item_id": item["id"], "item_kind": item["kind"]},
                    )
                    for item in shown
                    if item["id"] not in first
                ],
                config_path,
            )
        if record_shown:
            escalated = _escalate(
                record_store,
                scope_id,
                items,
                config_path=config_path,
                now=now,
                session_id=session_id,
            )
        else:  # a viewer (the Console) writes nothing: it only shows what already escalated
            escalated = {
                row["item_id"]: {"at": row["escalated_at"], "reason": row["reason"]}
                for row in record_store.list_pending_escalations(scope_id=scope_id)
            }
    except Exception as exc:  # noqa: BLE001
        _metrics.log_failure_once("the pending list bookkeeping", exc)
        escalated = {}
    out_items = []
    for item in shown:
        entry = dict(item)
        if item["id"] in escalated:
            entry["escalated_at"] = escalated[item["id"]]["at"]
        out_items.append(entry)
    return {
        "count": len(items),
        "shown": len(shown),
        "items": out_items,
        "more": len(items) - len(shown),
    }


def with_pending_first(
    perspective: dict[str, Any], pending: dict[str, Any] | None
) -> dict[str, Any]:
    """*perspective* with ``pending`` as its FIRST key; unchanged (the same dict) when there is
    nothing pending, so a quiet scope's perspective is byte for byte what it always was."""
    if pending is None:
        return perspective
    return {"pending": pending, **perspective}


def flagged_marks(record_store: Any, scope_id: str) -> dict[str, dict[str, str]]:  # noqa: ANN401
    """``{directive_id: {proposal_id, reason, since}}`` for each directive with an open
    ``judge_proposal``. A mark never changes the directive: it still binds."""
    marks: dict[str, dict[str, str]] = {}
    try:
        candidates = record_store.list_retirement_candidates(scope_id=scope_id)
    except Exception as exc:  # noqa: BLE001
        _metrics.log_failure_once("the flagged marks", exc)
        return marks
    for candidate in candidates:
        if candidate.ground == "judge_proposal":
            marks[candidate.directive_id] = {
                "proposal_id": candidate.id,
                "reason": candidate.note or "",
                "since": candidate.opened_at,
            }
    return marks


def apply_flagged(perspective: dict[str, Any], marks: Mapping[str, Mapping[str, str]]) -> None:
    """Add a ``flagged`` entry to each self-layer directive that has an open proposal. The
    directive's own bytes (its ``content``) are untouched."""
    if not marks:
        return
    for layer in perspective.get("layers", []):
        if layer.get("relation") != "self":
            continue
        summary = layer.get("summary") or {}
        for directive in summary.get("directives", []) or []:
            mark = marks.get(directive.get("id"))
            if mark is not None:
                directive["flagged"] = dict(mark)


def self_directive_content(perspective: dict[str, Any]) -> dict[str, str]:
    """``{directive_id: content}`` for the self layer's directives (a composed perspective)."""
    out: dict[str, str] = {}
    for layer in perspective.get("layers", []):
        if layer.get("relation") == "self":
            for directive in (layer.get("summary") or {}).get("directives", []) or []:
                out[directive.get("id")] = directive.get("content", "")
    return out


# -- handling -------------------------------------------------------------------------------------


class PendingRefused(RuntimeError):
    """An item that cannot be handled this way (wrong scope, unknown id, wrong tool)."""


def handled_event(
    scope_id: str, session_id: str | None, item_id: str, kind: str, how: str
) -> _metrics.MetricEvent:
    """The D17 ``handled_at`` / ``handled_how`` row."""
    return _metrics.MetricEvent(
        kind=KIND_HANDLED,
        scope_id=scope_id,
        session_id=session_id,
        value=1,
        detail={"item_id": item_id, "item_kind": kind, "how": how},
    )


def close_memory_health(
    record_store: Any,  # noqa: ANN401
    scope_id: str,
    *,
    config_path: Path | None = None,
) -> None:
    """A success closes the scope's open ``memory_health`` item (state ``acted``): write the D17
    row. Called BEFORE the success's own outcome row, while the item is still open. Never raises."""
    try:
        item = _health.open_item(record_store, scope_id, config_path=config_path)
        if item is not None:
            _emit(
                record_store,
                [handled_event(scope_id, None, item["id"], "memory_health", "acted")],
                config_path,
            )
    except Exception as exc:  # noqa: BLE001 — closing is bookkeeping, never a judgment's problem
        _metrics.log_failure_once("closing a memory_health item", exc)


def check_answers_pending(record_store: Any, notice_id: str, *, agent_scope: str) -> Any:  # noqa: ANN401
    """Validate ``answers_pending`` BEFORE anything is judged: the notice exists, is open and
    belongs to the calling session's own scope. Returns the notice."""
    notice = record_store.get_pending_notice(notice_id)
    if notice is None:
        raise PendingRefused(f"answers_pending: no pending item {notice_id!r}.")
    if notice.scope_id != agent_scope:
        raise PendingRefused(
            f"answers_pending: {notice_id!r} belongs to another scope; only a session bound to "
            "the scope it concerns can answer it."
        )
    if notice.state != "open":
        raise PendingRefused(
            f"answers_pending: {notice_id!r} is already {notice.state}; it can be answered once."
        )
    return notice


def resolve_resubmitted(
    record_store: Any,  # noqa: ANN401
    notice_id: str,
    *,
    new_contribution_id: str,
    agent_scope: str,
    session_id: str | None,
    config_path: Path | None,
    decision: str | None = None,
) -> None:
    """Mark *notice_id* ``resubmitted`` (the new contribution is recorded) and write its D17 row.

    When the new contribution was then ADMITTED (*decision* is an accept and the judgment is not
    held for the operator), the notice moves on to ``acted``. If it was declined the notice stays
    ``resubmitted``, and the new decline has its own notice."""
    notice = record_store.get_pending_notice(notice_id)
    if notice is None:
        return
    if not record_store.resolve_pending_notice(
        notice_id, state="resubmitted", note=new_contribution_id
    ):
        return
    events = [handled_event(agent_scope, session_id, notice_id, notice.kind, "resubmitted")]
    if decision is not None and decision != "decline":
        judgment = record_store.get_judgment(new_contribution_id)
        if judgment is not None and getattr(judgment, "disposition", None) != "held":
            record_store.close_resubmitted_notice(notice_id, note=new_contribution_id)
            events.append(handled_event(agent_scope, session_id, notice_id, notice.kind, "acted"))
    _emit(record_store, events, config_path)


def dismiss_pending(
    record_store: Any,  # noqa: ANN401
    item_id: str,
    reason: str,
    *,
    agent_scope: str,
    session_id: str | None,
    config_path: Path | None,
) -> dict[str, str]:
    """Dismiss a ``declined`` / ``not_stored`` notice, a ``suggested_wording`` proposal, a
    ``memory_health`` item (the dismissal covers the current episode only) or a note that was
    never judged (#280).

    *reason* is required. Only a session bound to the item's own scope may dismiss it."""
    if not reason or not reason.strip():
        raise PendingRefused("strata_dismiss_pending needs a reason: say why you are dismissing.")
    reason = reason.strip()
    if item_id.startswith("pn_"):
        notice = record_store.get_pending_notice(item_id)
        if notice is None:
            raise PendingRefused(f"No pending item {item_id!r}.")
        if notice.scope_id != agent_scope:
            raise PendingRefused(
                f"{item_id!r} belongs to another scope; only a session bound to it can dismiss it."
            )
        if not record_store.resolve_pending_notice(item_id, state="dismissed", note=reason):
            raise PendingRefused(f"{item_id!r} is already {notice.state}.")
        kind = notice.kind
    elif item_id.startswith("dp_"):
        proposal = record_store.get_directive_proposal(item_id)
        if proposal is None:
            raise PendingRefused(f"No pending item {item_id!r}.")
        if proposal.scope_id != agent_scope:
            raise PendingRefused(
                f"{item_id!r} belongs to another scope; only a session bound to it can dismiss it."
            )
        if not record_store.set_directive_proposal_state(item_id, state="dismissed"):
            raise PendingRefused(f"{item_id!r} is already {proposal.state}.")
        kind = "suggested_wording"
    elif item_id.startswith("mh_"):
        owner = _health.scope_of_item(item_id)
        if owner != agent_scope:
            raise PendingRefused(
                f"{item_id!r} belongs to another scope; only a session bound to it can dismiss it."
            )
        open_now = _health.open_item(record_store, owner, config_path=config_path)
        if open_now is None or open_now["id"] != item_id:
            raise PendingRefused(f"{item_id!r} is already closed.")
        if not record_store.record_metric_events(
            [
                _metrics.MetricEvent(
                    kind=_metrics.KIND_MEMORY_HEALTH_DISMISSED,
                    scope_id=owner,
                    session_id=session_id,
                    value=1,
                    detail={"item_id": item_id, "reason": reason},
                )
            ],
            retention_days=_memory_settings.read(
                config_path, _memory_settings.METRICS_RETENTION_DAYS
            ),
        ):
            raise PendingRefused(f"{item_id!r} could not be dismissed: the store is not writable.")
        kind = "memory_health"
    elif item_id.startswith("c_") and record_store.get_contribution(item_id) is not None:
        dismiss_unjudged(record_store, item_id, reason, by_scope=agent_scope, by_session=session_id)
        kind = "unjudged_note"
    elif item_id.startswith("rc_"):
        raise PendingRefused(
            f"{item_id!r} is a retirement proposal: dismiss it with strata_dismiss_candidate, or "
            "retire the directive with strata_retire."
        )
    elif item_id.startswith("held_"):
        raise PendingRefused(
            f"{item_id!r} is waiting for the operator; only the operator handles it."
        )
    else:
        raise PendingRefused(f"No pending item {item_id!r}.")
    _emit(
        record_store,
        [handled_event(agent_scope, session_id, item_id, kind, "dismissed")],
        config_path,
    )
    return {"item_id": item_id, "state": "dismissed", "kind": kind}


def dismiss_unjudged(
    record_store: Any,  # noqa: ANN401
    contribution_id: str,
    reason: str,
    *,
    by_scope: str | None,
    by_session: str | None,
) -> str:
    """Close a note that has no verdict: it stays in the record and is not judged (#280).

    *by_scope* is the dismissing session's scope, ``None`` for the operator. Returns the note's
    scope. Takes the scope's judge lock, so a judgment in flight finishes first and then wins."""
    reason = (reason or "").strip()
    if not reason:
        raise PendingRefused("A dismissal needs a reason: say why.")
    note = record_store.get_contribution(contribution_id)
    if note is None:
        raise PendingRefused(f"No note {contribution_id!r}.")
    if by_scope is not None and note.scope_id != by_scope:
        raise PendingRefused(
            f"{contribution_id!r} belongs to another scope; only a session bound to it can "
            "dismiss it."
        )
    if is_engine_note(note.subject) or is_refresh_notice(note.subject):
        raise PendingRefused(f"{contribution_id!r} is the engine's own note, not one to judge.")
    with scope_lock(note.scope_id):
        if record_store.get_judgment(contribution_id) is not None:
            raise PendingRefused(f"{contribution_id!r} already has a decision.")
        if not record_store.dismiss_note(
            contribution_id, reason, by_scope=by_scope, by_session=by_session
        ):
            raise PendingRefused(f"{contribution_id!r} is already dismissed.")
    return note.scope_id


# -- the operator and stats surfaces --------------------------------------------------------------


def operator_pending(
    record_store: Any,  # noqa: ANN401
    *,
    scope_id: str | None = None,
    now: datetime | None = None,
) -> list[dict[str, str]]:
    """The escalated items still open, for ``strata operator pending``."""
    out = []
    for row in record_store.list_pending_escalations(scope_id=scope_id):
        item = _item_state(record_store, row["item_id"])
        if item is not None:
            out.append({**row, **item})
    # slice 4: a declared-notice hold past pending_escalate_days is escalated by being read, with
    # no retry or sweep needed (never blocks indefinitely)
    out.extend(
        _notices.overdue_holds(
            record_store,
            scope_id=scope_id,
            config_path=_memory_settings.project_config_path(),
            now=now,
        )
    )
    return out


def _item_state(record_store: Any, item_id: str) -> dict[str, str] | None:  # noqa: ANN401
    """``{since, text}`` of an item that is still open, else ``None``."""
    if item_id.startswith("pn_"):
        notice = record_store.get_pending_notice(item_id)
        if notice is not None and notice.state == "open":
            return {"since": notice.created_at, "text": notice.reason}
    elif item_id.startswith("dp_"):
        proposal = record_store.get_directive_proposal(item_id)
        if proposal is not None and proposal.state == "open":
            return {"since": proposal.created_at, "text": proposal.wording}
    elif item_id.startswith("mh_"):
        owner = _health.scope_of_item(item_id)
        item = (
            _health.open_item(
                record_store, owner, config_path=_memory_settings.project_config_path()
            )
            if owner
            else None
        )
        if item is not None and item["id"] == item_id:
            return {"since": item["since"], "text": item["reason"]}
    elif item_id.startswith("hc_"):
        held = record_store.get_held_condense(item_id)
        if held is not None and held.disposition == "held":
            return {"since": held.created_at, "text": held.reason}
    elif item_id.startswith("rc_"):
        row = record_store._conn.execute(  # noqa: SLF001
            "SELECT opened_at, note FROM retirement_candidates WHERE id = ? AND state = 'open'",
            (item_id,),
        ).fetchone()
        if row is not None:
            return {"since": row["opened_at"], "text": row["note"] or ""}
    return None


def pending_report(
    record_store: Any,  # noqa: ANN401
    *,
    scope_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """D17's section for ``strata stats memory``: open count by kind, median open age (days) and
    the escalated count. Reads only."""
    now = now or datetime.now(UTC)
    conn = record_store._conn  # noqa: SLF001
    where = " AND scope_id = ?" if scope_id else ""
    params: tuple[str, ...] = (scope_id,) if scope_id else ()
    open_by_kind: dict[str, int] = {}
    ages: list[float] = []

    def take(kind: str, rows: Sequence[Any]) -> None:
        if rows:
            open_by_kind[kind] = open_by_kind.get(kind, 0) + len(rows)
            ages.extend((now - _utc(row[0])).total_seconds() / 86400 for row in rows)

    for kind in ("declined", "not_stored"):
        take(
            kind,
            conn.execute(
                f"SELECT created_at FROM pending_notices WHERE state = 'open' AND kind = ?{where}",
                (kind, *params),
            ).fetchall(),
        )
    take(
        "retire_proposal",
        conn.execute(
            f"SELECT opened_at FROM retirement_candidates WHERE state = 'open' "
            f"AND ground = 'judge_proposal'{where}",
            params,
        ).fetchall(),
    )
    take(
        "suggested_wording",
        conn.execute(
            f"SELECT created_at FROM directive_proposals WHERE state = 'open'{where}", params
        ).fetchall(),
    )
    health_ages = []
    for owner in _health.scopes_with_outcomes(record_store, scope_id=scope_id):
        item = _health.open_item(
            record_store, owner, config_path=_memory_settings.project_config_path()
        )
        if item is not None:
            health_ages.append((now - _utc(item["since"])).total_seconds() / 86400)
    if health_ages:
        open_by_kind["memory_health"] = len(health_ages)
        ages.extend(health_ages)
    escalated = conn.execute(
        f"SELECT COUNT(*) AS n FROM pending_escalations WHERE 1 = 1{where}", params
    ).fetchone()["n"] + len(
        _notices.overdue_holds(
            record_store,
            scope_id=scope_id,
            config_path=_memory_settings.project_config_path(),
            now=now,
        )
    )
    return {
        "open_by_kind": open_by_kind,
        "open_total": sum(open_by_kind.values()),
        "median_open_age_days": round(statistics.median(ages), 2) if ages else None,
        "escalated": escalated,
    }
