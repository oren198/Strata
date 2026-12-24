"""Acknowledgements and declared notices (1.24.0 slice 4, ADR 0020 D9).

A perspective read that DELIVERS a ``directive_retired``, ``directive_superseded`` or
``directive_restored`` notice to a session writes one ``notice_deliveries`` row (the session id is
the server-derived one; a repeat read writes nothing new). That is the acknowledgement: no tool, no
action by the agent.

A *declared notice* is a contribution that says a correction happened: one with ``supersedes`` set,
or the evidence note of a retirement. While a scope the notice's change event reached has had it
delivered to NO session, the notice may not be dropped from the context of the scope that wrote it:
a condense that drops it is held, and a verdict that loses it has it written back. A scope counts
as having received the notice once at least ONE of its sessions was delivered it. Nothing blocks
forever: past ``pending_escalate_days`` the hold escalates to the operator, who can approve it.

An UNDECLARED correction is protected only by the marker heuristic of slice 2c and the prompt; the
1.25 notes contract makes correction a declared kind.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from strata import memory_settings as _settings
from strata.perspective import _composes_as_input_change

_logger = logging.getLogger(__name__)

#: The change-event kinds whose delivery is acknowledged.
NOTICE_KINDS = frozenset({"directive_retired", "directive_superseded", "directive_restored"})

HOLD_REASON = "declared notice not yet acknowledged"


def acknowledgements_on(config_path: Path | None) -> bool:
    return bool(_settings.read(config_path, _settings.ACKNOWLEDGEMENTS))


def record_deliveries(
    record_store: Any,  # noqa: ANN401
    perspective: Mapping[str, Any],
    *,
    scope_id: str,
    session_id: str | None,
    config_path: Path | None,
) -> int:
    """Write one ``notice_deliveries`` row for each notice *perspective* delivers to the session.

    Best effort: a failed write is logged and blocks nothing. Returns the rows newly written.
    """
    if not session_id or not acknowledgements_on(config_path):
        return 0
    try:
        wanted = {
            e.get("contribution_id")
            for e in perspective.get("input_changes") or ()
            if e.get("kind") in NOTICE_KINDS
        }
        if not wanted:
            return 0
        written = 0
        for event in record_store.list_change_events(scope_id=scope_id):
            if event.kind in NOTICE_KINDS and event.contribution_id in wanted:
                written += int(record_store.record_notice_delivery(event.id, session_id))
        return written
    except Exception:  # noqa: BLE001 — an acknowledgement never blocks a read
        _logger.warning("notice delivery could not be recorded", exc_info=True)
        return 0


def delivery_stats(
    record_store: Any,  # noqa: ANN401
    *,
    since_days: int | None = None,
    scope_id: str | None = None,
) -> dict[str, Any]:
    """The acknowledgement metric for ``strata stats memory``: notices written, deliveries
    recorded, deliveries per notice (``None`` with no notice), the distinct sessions that were
    delivered one, and the date lapses in the window."""
    counts = record_store.notice_delivery_counts(since_days=since_days, scope_id=scope_id)
    per = round(counts["deliveries"] / counts["notices"], 3) if counts["notices"] else None
    return {**counts, "deliveries_per_notice": per}


@dataclass(frozen=True)
class UnackedScope:
    scope_id: str
    since: str  # when the scope's notice was written


def _notice_items(record_store: Any, contribution: Any) -> list[str]:  # noqa: ANN401
    """The directive ids a declared notice contribution is about (empty: it is not one)."""
    items: list[str] = []
    superseded = getattr(contribution, "supersedes", None)
    if superseded:
        items.append(superseded)
    for retirement in record_store.retirements_citing(contribution.id):
        items.append(retirement.directive_id)
    return items


def is_declared(record_store: Any, contribution: Any) -> bool:  # noqa: ANN401
    return bool(_notice_items(record_store, contribution))


def unacked_scopes(
    record_store: Any,  # noqa: ANN401
    contribution: Any,  # noqa: ANN401
    *,
    config_path: Path | None,
) -> list[UnackedScope]:
    """The scopes that notice's change events reached where NO session has been delivered it.
    Empty when the contribution is not a declared notice, nobody was told, everyone was, or
    ``acknowledgements`` is off (every reader then counts as acked)."""
    if not acknowledgements_on(config_path):
        return []
    items = _notice_items(record_store, contribution)
    if not items:
        return []
    by_scope: dict[str, list[Any]] = {}
    for item in items:
        for event in record_store.list_change_events_for_item(item, kinds=sorted(NOTICE_KINDS)):
            by_scope.setdefault(event.scope_id, []).append(event)
    delivered = {
        row["change_event_id"]
        for row in record_store.list_notice_deliveries(
            [e.id for events in by_scope.values() for e in events]
        )
    }
    out = []
    for scope_id, events in sorted(by_scope.items()):
        if any(e.id in delivered for e in events):
            continue
        out.append(UnackedScope(scope_id, min(e.created_at for e in events)))
    return out


def undelivered(
    record_store: Any,  # noqa: ANN401
    scope_ids: Sequence[str],
    *,
    config_path: Path | None,
    now: datetime | None = None,
) -> list[Any]:
    """The change events in *scope_ids* that tell of a retired, superseded or restored directive,
    are still owed to the scope's sessions, and have been delivered to NO session for longer than
    ``undelivered_notice_hours``. Empty when ``acknowledgements`` is off (nothing then records a
    delivery). Reads only."""
    if not acknowledgements_on(config_path):
        return []
    hours = _settings.read(config_path, _settings.UNDELIVERED_NOTICE_HOURS)
    before = (now or datetime.now(tz=UTC)) - timedelta(hours=hours)
    owed = [
        event
        for scope_id in scope_ids
        for event in record_store.list_change_events(scope_id=scope_id)
        if event.kind in NOTICE_KINDS
        and _composes_as_input_change(event, scope_id=scope_id)
        and _utc(event.created_at) < before
    ]
    told = {
        row["change_event_id"]
        for row in record_store.list_notice_deliveries([event.id for event in owed])
    }
    return [event for event in owed if event.id not in told]


def _utc(stamp: str) -> datetime:
    return datetime.strptime(stamp[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)


def escalation_due(
    unacked: Sequence[UnackedScope], *, config_path: Path | None, now: datetime | None = None
) -> bool:
    """True when some unacked scope has waited ``pending_escalate_days`` or more (0 = never)."""
    days = _settings.read(config_path, _settings.PENDING_ESCALATE_DAYS)
    if not days or not unacked:
        return False
    now = now or datetime.now(tz=UTC)
    return any((now - _utc(u.since)).days >= days for u in unacked)


def declared_unacked(
    record_store: Any,  # noqa: ANN401
    contributions: Sequence[Any],
    *,
    config_path: Path | None,
) -> dict[str, list[UnackedScope]]:
    """``{contribution_id: unacked scopes}`` for the declared notices among *contributions*."""
    out: dict[str, list[UnackedScope]] = {}
    for contribution in contributions:
        pending = unacked_scopes(record_store, contribution, config_path=config_path)
        if pending:
            out[contribution.id] = pending
    return out


def overdue_holds(
    record_store: Any,  # noqa: ANN401
    *,
    scope_id: str | None = None,
    config_path: Path | None = None,
    now: datetime | None = None,
) -> list[dict[str, str]]:
    """The held condenses a declared notice holds that are ESCALATED, derived at read time.

    A hold is escalated when some scope its notice reached still has had it delivered to no
    session after ``pending_escalate_days`` (0 never). Nothing is stored and nothing waits for a
    retry or a sweep: whoever lists the operator's items sees it. Rows are
    ``{item_id, scope_id, kind, reason, escalated_at, since, text}``."""
    days = _settings.read(config_path, _settings.PENDING_ESCALATE_DAYS)
    if not days or not acknowledgements_on(config_path):
        return []
    now = now or datetime.now(tz=UTC)
    out: list[dict[str, str]] = []
    for held in record_store.list_held_condenses(scope_id=scope_id, disposition="held"):
        if not held.reason.startswith(HOLD_REASON):
            continue
        waiting: list[UnackedScope] = []
        for note_id in held.dropped_note_ids:
            note = record_store.get_contribution(note_id)
            if note is not None:
                waiting += unacked_scopes(record_store, note, config_path=config_path)
        if not escalation_due(waiting, config_path=config_path, now=now):
            continue
        since = min(u.since for u in waiting)
        due = (_utc(since) + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        out.append(
            {
                "item_id": held.id,
                "scope_id": held.scope_id,
                "kind": "held_condense",
                "reason": "days",
                "escalated_at": due,
                "since": held.created_at,
                "text": held.reason,
            }
        )
    return out
