"""Running one action of the Needs-you list (#290).

Each action calls the function its ``strata`` command calls, as the operator. Only an action that
:func:`strata.attention.attention_items` offers now is run, so a page that is out of date writes
nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from strata import alerts, attention, forgetting, publication, review, review_pass
from strata.fingerprints import ItemTexts
from strata.fleet_changes import Actor, approve, reject
from strata.operator import (
    operator_publish,
    operator_retire,
    operator_retire_item,
    operator_supersede,
)
from strata.pending import dismiss_unjudged

if TYPE_CHECKING:
    from strata.fleet_config import FleetConfig
    from strata.fleet_reload import FleetFileFault
    from strata.record_store import RecordStore
    from strata.scope_manager import ScopeManager
    from strata.summary_store import SummaryStore


class ActionRefused(Exception):
    """The action was not run; nothing was written."""


class ActionNotOffered(ActionRefused):
    """The list no longer has that entry, or the entry does not offer that action."""


@dataclass(frozen=True)
class Context:
    fleet: FleetConfig
    record_store: RecordStore
    summary_store: SummaryStore
    config_path: Path | None
    summary_max_words: int
    #: Builds the judge; called only by an action that judges.
    judge: Callable[[], ScopeManager]
    window_verbatim_tail: int
    recency_window_size: int
    #: Why the fleet file did not load, when *fleet* is an earlier version of it.
    fleet_fault: FleetFileFault | None = None


def _held_approve(c: Context, a: dict, reason: str, days: int | None) -> None:
    if a["id"].startswith("hc_"):
        review.approve_held_condense(
            a["id"],
            operator="operator",
            fleet=c.fleet,
            record_store=c.record_store,
            summary_store=c.summary_store,
            scope_manager=c.judge(),
            summary_max_words=c.summary_max_words,
        )
        return
    review.approve(
        a["id"],
        operator="operator",
        fleet=c.fleet,
        record_store=c.record_store,
        summary_store=c.summary_store,
    )


def _held_reject(c: Context, a: dict, reason: str, days: int | None) -> None:
    review.reject(
        a["id"],
        reason,
        operator="operator",
        fleet=c.fleet,
        record_store=c.record_store,
        summary_store=c.summary_store,
        scope_manager=c.judge() if a["id"].startswith("hc_") else None,
        summary_max_words=c.summary_max_words,
    )


def _refresh(c: Context, a: dict, reason: str, days: int | None) -> None:
    from strata.app import drain_scope  # noqa: PLC0415 — app imports this module

    drain_scope(
        a["scope_id"],
        fleet=c.fleet,
        record_store=c.record_store,
        summary_store=c.summary_store,
        scope_manager=c.judge(),
        summary_max_words=c.summary_max_words,
    )


def _rejudge(c: Context, a: dict, reason: str, days: int | None) -> None:
    from strata.app import rejudge_contribution  # noqa: PLC0415 — app imports this module

    rejudge_contribution(
        a["id"],
        fleet=c.fleet,
        record_store=c.record_store,
        summary_store=c.summary_store,
        scope_manager=c.judge(),
        summary_max_words=c.summary_max_words,
        window_verbatim_tail=c.window_verbatim_tail,
        recency_window_size=c.recency_window_size,
    )


def _settle(c: Context, a: dict, reason: str, days: int | None) -> None:
    attention.settle(
        a["id"],
        reason=reason,
        record_store=c.record_store,
        summary_store=c.summary_store,
        fleet=c.fleet,
        config_path=c.config_path,
        fleet_fault=c.fleet_fault,
    )


def _retire_directive(c: Context, a: dict, reason: str, days: int | None) -> None:
    operator_retire(
        a["scope_id"],
        a["directive_id"],
        reason or None,
        fleet=c.fleet,
        record_store=c.record_store,
        summary_store=c.summary_store,
    )


def _publish_back(c: Context, a: dict, reason: str, days: int | None) -> None:
    lost = [
        item
        for item in attention.attention_items(
            c.record_store, c.summary_store, c.fleet, config_path=c.config_path,
            fleet_fault=c.fleet_fault,
        )
        if item["kind"] == "directive_missing" and item["scope_id"] == a["scope_id"]
        and item["actions"][1]["args"]["content"] == a["content"]
    ]  # fmt: skip
    operator_publish(
        a["scope_id"],
        a["content"],
        a.get("subject"),
        fleet=c.fleet,
        record_store=c.record_store,
        summaries_dir=c.summary_store.summaries_dir,
    )
    # the lost directive stays lost under its old id: its entry is settled by what replaces it
    for item in lost:
        _settle(c, {"id": item["ids"][0]}, "Set again as your own directive.", None)


def _retire_item(c: Context, a: dict, reason: str, days: int | None) -> None:
    operator_retire_item(
        a["scope_id"],
        a["id"],
        fleet=c.fleet,
        record_store=c.record_store,
        summaries_dir=c.summary_store.summaries_dir,
    )
    if "report" in a:  # retiring the rule answers the report about it
        _RUN["dismiss_report"](c, {"id": a["report"]}, reason, None)


_RUN: dict[str, Callable[[Context, dict, str, int | None], Any]] = {
    "held_approve": _held_approve,
    "held_reject": _held_reject,
    "refresh": _refresh,
    "rejudge": _rejudge,
    "settle": _settle,
    "retire_directive": _retire_directive,
    "use_sent_text": lambda c, a, reason, days: operator_supersede(
        a["scope_id"],
        a["directive_id"],
        a["content"],
        a.get("subject"),
        fleet=c.fleet,
        record_store=c.record_store,
        summary_store=c.summary_store,
    ),
    "publish_back": _publish_back,
    "retire_item": _retire_item,
    "snooze_candidate": lambda c, a, reason, days: forgetting.dismiss_operator_candidate(
        a["id"], reason=reason, days=days, record_store=c.record_store
    ),
    "restore_publication": lambda c, a, reason, days: publication.operator_restore(
        a["scope_id"],
        a["id"],
        reason or None,
        fleet=c.fleet,
        record_store=c.record_store,
        summaries_dir=c.summary_store.summaries_dir,
    ),
    "dismiss_report": lambda c, a, reason, days: review_pass.dismiss_report(
        c.record_store,
        a["id"],
        reason=reason,
        texts=ItemTexts(record_store=c.record_store, summary_store=c.summary_store, fleet=c.fleet),
    ),
    "fleet_apply": lambda c, a, reason, days: approve(
        c.fleet, c.record_store, a["id"], approver=Actor(None)
    ),
    "fleet_reject": lambda c, a, reason, days: reject(
        c.fleet, c.record_store, a["id"], approver=Actor(None)
    ),
    "ack_alert": lambda c, a, reason, days: alerts.ack(c.record_store, a["id"], reason=reason),
    "dismiss_note": lambda c, a, reason, days: dismiss_unjudged(
        c.record_store, a["id"], reason, by_scope=None, by_session=None
    ),
    "mark_seen": lambda c, a, reason, days: c.record_store.mark_operator_evidence_seen(
        a["id"], seen_at=datetime.now(UTC).isoformat()
    ),
}


def perform(
    items: list[dict[str, Any]],
    fingerprint: str,
    run: str,
    *,
    reason: str | None,
    days: int | None,
    context: Context,
) -> None:
    """Run action *run* of the entry with *fingerprint* in *items*, the list as it is now."""
    item, action = next(
        (
            (item, a)
            for item in items
            if item["fingerprint"] == fingerprint
            for a in item["actions"]
            if a.get("run") == run
        ),
        (None, None),
    )
    if action is None:
        raise ActionNotOffered("This is no longer offered. Reload the list; nothing was changed.")
    reason = (reason or "").strip()
    if "reason" in action["needs"] and not reason:
        raise ActionRefused("This needs a reason.")
    if "days" in action["needs"] and (days is None or days < 1):
        raise ActionRefused("This needs a number of days, at least 1.")
    try:
        _RUN[run](context, action["args"], reason, days)
    except ActionRefused:
        raise
    except Exception as exc:  # the engine's own refusals, in their own words
        raise ActionRefused(str(exc)) from exc
    # the entry's ids and whatever the action works on, so history finds it under any of them
    args = action["args"]
    worked_on = [args.get("id"), args.get("directive_id"), *args.get("replaces", "").split(",")]
    context.record_store.record_attention_act(
        action=run,
        kind=item["kind"],
        scope_id=item["scope_id"],
        ids=list(dict.fromkeys(i for i in [*item["ids"], *worked_on] if i)),
        actor="operator",
        reason=reason or None,
    )
