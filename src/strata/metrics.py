"""Metrics rows: "features get metrics" (ADR 0020 D15/D16, 1.24.0).

The engine never lets a counter live only in a process: each feature's counter increments also
produce a :class:`MetricEvent`, which the app writes to ``metrics_events`` (migration 0033) in
the judgment's own transaction, or best-effort on a read. ``strata stats memory`` reads them.

The rules:

- the manager never touches a store: a judgment CARRIES its events (``metric_events``) and the app
  persists them, so the engine stays usable with no database (engine-standalone);
- a metrics write that fails is logged once and NEVER fails the judgment or the read it rides on;
- rows older than ``[metrics] metrics_retention_days`` (default 90; 0 keeps everything) are purged
  at a write, at most once an hour.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from strata import derived_metrics as _derived

_logger = logging.getLogger(__name__)

#: The kinds written by name. A persisted engine counter is ``<dict>.<key>`` (see
#: :data:`COUNTER_DICTS`), e.g. ``admit_counts.batch_member_nothing_stored``.
INHERITED_DIRECTIVE_WORDS = "inherited_directive_words"
ECHO_DECLINE = "echo_decline"
RESTORE_REFUSED_NEEDS_OPERATOR = "restore_refused_needs_operator"  # deprecated: no longer written
DELTA_READ_SERVED = "delta_read_served"  # 1.25 A2: metrics only, never read to decide a send
RESTORE_HELD = "restore_held"  # 1.25 A3: a session's restore filed for the operator
D14_REASON_NORMALISED = "d14_reason_normalised"
D14_REASON_UNRESOLVED = "d14_reason_unresolved"
JUDGE_PROPOSAL = "judge_proposal"
RULE_CHANGE = "rule_change"
DIRECTIVE_SIZE_WARN = "directive_size_warn"
DIRECTIVE_SIZE_ALERT = "directive_size_alert"

#: The manager's in-process counter dicts that are persisted, row for row.
COUNTER_DICTS: tuple[str, ...] = (
    "attribution_reask_counts",
    "occurrence_reask_counts",
    "cited_decline_counts",
    "invented_attribution_counts",
    "admit_counts",
)


@dataclass(frozen=True)
class MetricEvent:
    """One row for ``metrics_events``. ``value`` is the amount (1 for one occurrence)."""

    kind: str
    scope_id: str | None = None
    session_id: str | None = None
    value: float = 1.0
    detail: Mapping[str, Any] | None = None

    def detail_json(self) -> str | None:
        return None if self.detail is None else json.dumps(self.detail, sort_keys=True)


def counter_snapshot(manager: object) -> dict[str, int]:
    """The manager's persisted counters, flat: ``"<dict>.<key>" -> value``."""
    flat: dict[str, int] = {}
    for name in COUNTER_DICTS:
        for key, value in (getattr(manager, name, None) or {}).items():
            flat[f"{name}.{key}"] = int(value)
    return flat


def counter_events(
    before: Mapping[str, int],
    after: Mapping[str, int],
    *,
    scope_id: str | None,
    session_id: str | None,
) -> list[MetricEvent]:
    """One event per counter that rose between two snapshots, with the rise as its value."""
    return [
        MetricEvent(kind, scope_id=scope_id, session_id=session_id, value=float(rise))
        for kind, value in after.items()
        if (rise := value - before.get(kind, 0)) > 0
    ]


def rule_change_events(
    ops: Iterable[Any],
    *,
    scope_id: str,
    requester_scope_of: Mapping[str | None, str],
    default_requester: str,
    session_id: str | None,
) -> list[MetricEvent]:
    """D13: one event per APPLIED op that adds, rewords or removes a rule.

    The requester is the contributing scope (per op ``contribution_id`` in a batch); the level is
    ``own`` when the requester is the judged scope itself, ``ancestor`` otherwise."""
    events = []
    for op in ops:
        requester = requester_scope_of.get(getattr(op, "contribution_id", None), default_requester)
        events.append(
            MetricEvent(
                RULE_CHANGE,
                scope_id=scope_id,
                session_id=session_id,
                detail={
                    "op": op.op,
                    "requester": requester,
                    "level": "own" if requester == scope_id else "ancestor",
                    "contribution_id": getattr(op, "contribution_id", None),
                },
            )
        )
    return events


def log_failure_once(what: str, exc: BaseException) -> None:
    """A failed metrics write is logged ONCE per process and never raised."""
    global _failure_logged  # noqa: PLW0603
    if not _failure_logged:
        _failure_logged = True
        _logger.warning(
            "metrics: %s failed (%s: %s); further failures are not logged",
            what,
            type(exc).__name__,
            exc,
        )


_failure_logged = False


def own_directive_words(directives: Sequence[Any], scope_id: str) -> int:
    """The words of *scope_id*'s OWN directives (inherited ones excluded)."""
    return sum(len(d.content.split()) for d in directives if d.source_scope_id == scope_id)


def without_unapplied_rule_changes(
    events: Iterable[MetricEvent], *, held_contribution_ids: Collection[str] | None
) -> list[MetricEvent]:
    """Drop the ``rule_change`` rows of ops a review level HELD (they were not applied).
    ``held_contribution_ids=None`` drops every ``rule_change`` (a whole single judgment held)."""
    return [
        e
        for e in events
        if e.kind != RULE_CHANGE
        or (
            held_contribution_ids is not None
            and (e.detail or {}).get("contribution_id") not in held_contribution_ids
        )
    ]


def check_directive_size(
    record_store: Any,  # noqa: ANN401 — a RecordStore; typed loosely to keep this module import-free
    scope_id: str,
    summary: Any,  # noqa: ANN401 — the ScopeSummary just written
    *,
    config_path: Any = None,  # noqa: ANN401 — Path | None
    scope: Any = None,  # noqa: ANN401 — fleet_config.Scope | None
) -> list[str]:
    """The own-directive size alerts (ADR 0020 D4). Called AFTER a scope's summary was written.

    Counts the words of the scope's OWN directives (inherited and operator ones excluded) and
    writes ONE ``directive_size_warn`` / ``directive_size_alert`` row per upward crossing of
    ``[memory] directive_warn_words`` / ``directive_alert_words`` (the state is remembered per
    scope and level; going back below resets it silently). A *scope* that sets its own warn or
    alert words in ``fleet.yaml`` is measured against those. Never trims, refuses or re-asks, and
    never raises: the judgment it follows is unaffected. Returns the kinds written."""
    try:
        from strata import memory_settings  # noqa: PLC0415 — keeps this module import-light
        from strata.scope_settings import PAIR, memory_value  # noqa: PLC0415

        warn, alert = (memory_value(scope, key, config_path)[0] for key in PAIR)
        listed = memory_settings.read(config_path, memory_settings.ALERT_OLDEST_LISTED)
        own = sorted(
            (d for d in summary.directives if d.source_scope_id == scope_id),
            key=lambda d: (d.created_at, d.id),
        )
        words = sum(len(d.content.split()) for d in own)
        return record_store.note_directive_size(
            scope_id,
            words=words,
            oldest_ids=[d.id for d in own[:listed]],
            warn=warn,
            alert=alert,
        )
    except Exception as exc:  # noqa: BLE001
        log_failure_once("a size check", exc)
        return []


def inherited_words_event(
    perspective: Mapping[str, Any], *, scope_id: str, session_id: str | None
) -> MetricEvent:
    """D15: the words of the ANCESTOR directives one perspective read showed (value), and how many
    ancestor layers carried them (detail ``{"ancestors": n}``)."""
    layers = [
        layer for layer in perspective.get("layers", []) if layer.get("relation") == "ancestor"
    ]
    words = sum(
        len(str(d.get("content", "")).split())
        for layer in layers
        for d in layer.get("directives", [])
    )
    return MetricEvent(
        INHERITED_DIRECTIVE_WORDS,
        scope_id=scope_id,
        session_id=session_id,
        value=float(words),
        detail={"ancestors": len(layers)},
    )


#: A read never waits on a locked metrics table for longer than this.
READ_METRICS_BUSY_MS = 50


def record_read_metrics(
    record_store: Any,  # noqa: ANN401 — a RecordStore
    perspective: Mapping[str, Any],
    *,
    scope_id: str,
    session_id: str | None,
    config_path: Any = None,  # noqa: ANN401 — Path | None
) -> None:
    """Write the per-read ``inherited_directive_words`` row. Best-effort and OUTSIDE any scope lock:
    a locked, missing or failing metrics table is logged once and the read goes on unchanged; the
    wait for a lock is capped at :data:`READ_METRICS_BUSY_MS`. Never raises."""
    try:
        from strata import memory_settings  # noqa: PLC0415

        record_store.record_metric_events(
            [inherited_words_event(perspective, scope_id=scope_id, session_id=session_id)],
            retention_days=memory_settings.read(
                config_path, memory_settings.METRICS_RETENTION_DAYS
            ),
            busy_timeout_ms=READ_METRICS_BUSY_MS,
        )
    except Exception as exc:  # noqa: BLE001
        log_failure_once("a read metrics write", exc)


def _refresh_queue(
    record_store: Any,  # noqa: ANN401
    *,
    scope_id: str | None,
    in_fleet: set[str] | None,
) -> dict[str, int]:
    """Per scope, the unprocessed change events: the refresh queue, which is NOT waiting for a
    judge (ADR 0014 pin 4). Scopes with a queue only."""
    from strata import session_state  # noqa: PLC0415

    owners = {
        r[0]
        for r in record_store._conn.execute(  # noqa: SLF001
            "SELECT DISTINCT scope_id FROM change_events WHERE processed_at IS NULL"
        )
    }
    out: dict[str, int] = {}
    for owner in sorted(owners):
        if (scope_id is not None and owner != scope_id) or (
            in_fleet is not None and owner not in in_fleet
        ):
            continue
        depth = session_state.compute_refresh_pending(owner, record_store=record_store).depth
        if depth:
            out[owner] = depth
    return out


def memory_report(
    record_store: Any,  # noqa: ANN401 — a RecordStore
    *,
    since_days: int,
    scope_id: str | None = None,
    now: datetime | None = None,
    fleet: Any = None,  # noqa: ANN401 — a FleetConfig (M4 needs it)
    summaries: Any = None,  # noqa: ANN401 — a SummaryStore (M4 needs it)
) -> dict[str, Any]:
    """What ``strata stats memory`` prints: per-kind totals over the window, plus the open
    own-directive size alerts (scopes currently above a level). Read-only."""
    from strata import health  # noqa: PLC0415 — health imports this module
    from strata import notices as _notices  # noqa: PLC0415
    from strata.pending import pending_report  # noqa: PLC0415 — pending imports this module

    now = now or datetime.now(UTC)
    in_fleet = health.fleet_scope_ids(fleet)

    alerts = record_store.list_open_size_alerts()
    if scope_id is not None:
        alerts = [a for a in alerts if a["scope_id"] == scope_id]
    return {
        "since_days": since_days,
        "scope": scope_id,
        "totals": [
            {"kind": kind, "rows": rows, "value": value}
            for kind, rows, value in record_store.list_metric_totals(
                since_days=since_days, scope_id=scope_id
            )
        ],
        "open_size_alerts": alerts,
        "pending": pending_report(record_store, scope_id=scope_id),
        "notice_restored": _notice_restored_count(
            record_store, since_days=since_days, scope_id=scope_id
        ),
        "new_context_fallback": _fallback_by_day(
            record_store, since_days=since_days, now=now, scope_id=scope_id, scopes=in_fleet
        ),
        "judge_output": _judge_output_counts(
            record_store, since_days=since_days, scope_id=scope_id
        ),
        "scopes": {
            owner: health.scope_stats(record_store, owner, now=now, fleet=fleet)
            for owner in health.scopes_with_outcomes(record_store, scope_id=scope_id)
            if in_fleet is None or owner in in_fleet
        },
        "refresh_queue": _refresh_queue(record_store, scope_id=scope_id, in_fleet=in_fleet),
        "pending_ages": health.pending_ages(record_store, scope_id=scope_id, now=now, fleet=fleet),
        "notices": _notices.delivery_stats(record_store, since_days=since_days, scope_id=scope_id),
        "derived": _derived.build(
            record_store,
            since_days=since_days,
            now=now,
            scope_id=scope_id,
            scopes=in_fleet,
            fleet=fleet,
            summaries=summaries,
        ),
    }


# Slice 2b row kinds (every one falls under `metrics_retention_days`).
KIND_JUDGMENT_OUTCOME = "judgment_outcome"
KIND_CONTEXT_SIZE = "context_size"
KIND_CONTEXT_SHRINK = "context_shrink"
KIND_OVER_BUDGET_AFTER_REASK = "over_budget_after_reask"
KIND_DAILY_CAP = "daily_token_cap_reached"
KIND_MEMORY_HEALTH_DISMISSED = "memory_health_dismissed"
# Names reserved here: written by slice 2c (the condense call) and slice 5a (alert delivery).
KIND_CONDENSE_FAILED = "condense_failed"
KIND_CONDENSE_PARTIAL = "condense_partial"
KIND_NOTICE_RESTORED = "notice_restored"
KIND_ALERT_COMMAND_FAILED = "alert_command_failed"
KIND_ALERT_COMMAND_RUN = "alert_command_run"
KIND_REVIEW_PASS_TRIGGER_SKIPPED = "review_pass_trigger_skipped"

#: Slice 2a: the three counts `strata stats memory` shows for the truncation retry and the
#: context-loss guard.
JUDGE_OUTPUT_KINDS = ("judge_output_truncated", "judge_retry_higher_limit", "context_loss_hold")


def _notice_restored_count(
    record_store: Any,  # noqa: ANN401
    *,
    since_days: int,
    scope_id: str | None,
) -> int:
    """How many verdict writes had a correction/retirement/withdrawal line re-inserted."""
    try:
        return sum(
            rows
            for kind, rows, _ in record_store.list_metric_totals(
                since_days=since_days, scope_id=scope_id
            )
            if kind == KIND_NOTICE_RESTORED
        )
    except Exception:  # noqa: BLE001 — an unreadable metrics table counts as none
        return 0


def _fallback_by_day(
    record_store: Any,  # noqa: ANN401 — a RecordStore
    *,
    since_days: int,
    now: datetime,
    scope_id: str | None,
    scopes: Any,  # noqa: ANN401 — the fleet's scope ids, or None
) -> dict[str, dict[str, int]]:
    """``{scope: {day: verdicts that sent new_context instead of context_ops}}`` (1.25 B2): the
    fallback can be removed once this stays empty."""
    lo = (now - timedelta(days=since_days)).strftime("%Y-%m-%d")
    out: dict[str, dict[str, int]] = {}
    for row in record_store.list_metric_events(kind="new_context_fallback", scope_id=scope_id):
        scope, day = row["scope_id"], row["at"][:10]
        if day < lo or (scopes is not None and scope not in scopes):
            continue
        days = out.setdefault(scope, {})
        days[day] = days.get(day, 0) + 1
    return {s: dict(sorted(days.items())) for s, days in sorted(out.items())}


def _judge_output_counts(
    record_store: Any,  # noqa: ANN401 — a RecordStore
    *,
    since_days: int,
    scope_id: str | None,
) -> dict[str, int]:
    rows = {
        kind: n
        for kind, n, _v in record_store.list_metric_totals(since_days=since_days, scope_id=scope_id)
    }
    return {kind: int(rows.get(kind, 0)) for kind in JUDGE_OUTPUT_KINDS}


def format_memory_report(report: Mapping[str, Any]) -> str:
    """The text form of :func:`memory_report`."""
    scope = f" for {report['scope']}" if report["scope"] else ""
    lines = [f"Memory metrics, last {report['since_days']} days{scope}", ""]
    if report["totals"]:
        width = max(len(t["kind"]) for t in report["totals"])
        lines.append(f"{'kind'.ljust(width)}  {'rows':>6}  {'value':>10}")
        lines += [
            f"{t['kind'].ljust(width)}  {t['rows']:>6}  {t['value']:>10g}" for t in report["totals"]
        ]
    else:
        lines.append("No metrics recorded in this window.")
    lines += ["", "Open size alerts (a scope's own directives above a level):"]
    if report["open_size_alerts"]:
        for a in report["open_size_alerts"]:
            tail = f"; oldest: {', '.join(a['oldest'])}" if a["oldest"] else ""
            lines.append(
                f"  {a['scope_id']}  {a['level']}  {a['words']} words, since {a['since']}{tail}"
            )
    else:
        lines.append("  none")
    pending = report.get("pending")
    if pending is not None:
        lines += ["", "Pending list (D17):"]
        if pending["open_total"]:
            kinds = ", ".join(f"{k} {n}" for k, n in sorted(pending["open_by_kind"].items()))
            lines.append(f"  open {pending['open_total']} ({kinds})")
            lines.append(f"  median open age {pending['median_open_age_days']} days")
        else:
            lines.append("  open 0")
        lines.append(f"  escalated {pending['escalated']}")
    counts = report.get("judge_output")
    if counts is not None:
        lines += ["", "Judge output (cut-offs, retries, held context rewrites):"]
        lines += [f"  {kind} {counts[kind]}" for kind in JUDGE_OUTPUT_KINDS]
    fallback = report.get("new_context_fallback")
    if fallback is not None:
        lines += ["", "Judge new_context fallback (per scope per day; 0 means safe to remove):"]
        lines += [
            f"  {scope} {day}: {n}" for scope, days in fallback.items() for day, n in days.items()
        ] or ["  none"]
    notices = report.get("notices")
    if notices is not None:
        per = notices["deliveries_per_notice"]
        lines += [
            "",
            "Notices (retire / supersede / restore) and acknowledgements:",
            f"  notices {notices['notices']}, deliveries {notices['deliveries']}, "
            f"per notice {'n/a' if per is None else per}, "
            f"sessions reached {notices['sessions_reached']}",
            f"  date lapses {notices['lapses']}",
        ]
    restored = report.get("notice_restored")
    if restored is not None:
        lines += [
            "",
            f"Notice lines re-inserted into a verdict's rewrite (notice_restored): {restored}",
        ]
    derived = report.get("derived")
    if derived:
        lines += ["", *_derived.format_lines(derived)]
    queue = report.get("refresh_queue")
    if queue:
        lines += [
            "",
            "Refresh queue (change notices not yet read, not waiting for a judge): "
            + ", ".join(f"{owner} {depth}" for owner, depth in queue.items()),
        ]
    scopes = report.get("scopes")
    if scopes:
        lines += ["", "Per scope (last success, failures since it, waiting, context):"]
        for owner, st in scopes.items():
            age = st["last_success_age_seconds"]
            last = "never" if age is None else f"{_age(age)} ago"
            fails = ", ".join(f"{k} {v}" for k, v in st["failures_since_success"].items()) or "none"
            words = (
                "no context rows"
                if st["context_words"] is None
                else f"{st['context_words']}/{st['context_budget']} words"
            )
            lines.append(
                f"  {owner}  last success {last}; failures since: {fails}; "
                f"waiting {st['waiting']}; context {words}; "
                f"over-budget streak {st['over_budget_streak']}"
            )
            if st.get("over_budget_hint"):
                lines.append(f"    {st['over_budget_hint']}")
            cp = st.get("last_partial")
            if cp is not None:
                lines.append(
                    f"    last partial condense {cp['at']}: {cp['old_words']} -> {cp['new_words']} "
                    f"words (budget {cp['budget']}); consecutive partials {st['partial_streak']}"
                )
            cd = st.get("last_condense")
            if cd is not None:
                ids = ", ".join(cd["dropped_note_ids"]) or "none"
                drastic = " (drastic)" if cd["drastic"] else ""
                lines.append(
                    f"    last condense {cd['at']}: {cd['old_words']} -> {cd['new_words']} words"
                    f"{drastic}; dropped {cd['dropped_n']} note(s): {ids}"
                )
    ages = report.get("pending_ages")
    if ages is not None:
        buckets = ", ".join(f"{k} {v}" for k, v in ages["waiting"].items())
        failed = ", ".join(f"{k} {v}" for k, v in ages["failed_by_class"].items()) or "none"
        lines += ["", f"Contributions without a verdict: {buckets}", f"  failed by class: {failed}"]
    return "\n".join(lines)


def _age(seconds: int) -> str:
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"
