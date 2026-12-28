"""``strata digest`` (1.24.0 slice 5, ADR 0020 D8): one read-only report for the operator.

What changed and who asked (by requester scope and effective automation level), what waits for
the operator, the declines, a per-scope health table, the large condense drops, and the metrics.
It reads rows and writes none: no store connection it is given is ever written to.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from strata import attention as _attention
from strata import derived_metrics as _derived
from strata import forgetting as _forgetting
from strata import health as _health
from strata import history as _history
from strata import memory_settings as _settings
from strata import metrics as _metrics
from strata import notices as _notices
from strata import pending as _pending
from strata import review as _review

_STAMP = "%Y-%m-%d %H:%M:%S"
_OPS = {"append": "added", "publish": "added", "retire": "retired", "supersede": "superseded"}


def build_digest(
    record_store: Any,  # noqa: ANN401
    fleet: Any,  # noqa: ANN401
    summary_store: Any,  # noqa: ANN401
    *,
    since: str | None = None,
    now: datetime | None = None,
    config_path: Path | None = None,
) -> dict[str, Any]:
    """The digest as plain data (it round-trips through JSON)."""
    now = now or datetime.now(tz=UTC)
    days = _settings.read(config_path, _settings.DIGEST_DAYS)
    if since:
        start = datetime.strptime(since[:10], "%Y-%m-%d").replace(tzinfo=UTC)
    else:
        start = now - timedelta(days=days)
    lo = start.strftime(_STAMP)
    conn = record_store._conn  # noqa: SLF001

    def rows(kind: str) -> list[dict[str, Any]]:
        return [r for r in record_store.list_metric_events(kind=kind) if r["at"] >= lo]

    scope_ids = [s.id for s in fleet.scopes if getattr(s, "status", "active") == "active"]
    return {
        "window": {
            "since": start.strftime(_STAMP),
            "until": now.strftime(_STAMP),
            "days": (now - start).days if since else days,
        },
        "automation": fleet.automation,
        "automation_line": fleet.automation_line(),
        "needs_you": len(
            _attention.attention_items(
                record_store, summary_store, fleet, config_path=config_path, now=now
            )
        ),
        "rule_changes": _rule_changes(
            rows(_metrics.RULE_CHANGE), rows("directive_restored"), fleet
        ),
        "open": _open(record_store, summary_store, scope_ids, config_path, now),
        "declines": _declines(conn, lo),
        "health": {sid: _health_row(record_store, sid, config_path, now) for sid in scope_ids},
        "condense_drops": _condense_drops(rows(_metrics.KIND_CONTEXT_SHRINK)),
        "removals": _history.removals(record_store, since=lo, config_path=config_path),
        "notice_restored": len(rows(_metrics.KIND_NOTICE_RESTORED)),
        "notice_holds": [
            {"id": h.id, "scope_id": h.scope_id, "reason": h.reason}
            for h in record_store.list_held_condenses(disposition="held")
            if h.reason.startswith(_notices.HOLD_REASON)
        ],
        "review_pass": _review_pass_section(conn, lo),
        "judge_metrics": _derived.build(
            record_store,
            since_days=max(1, math.ceil((now - start).total_seconds() / 86400)),
            now=now,
            scopes=scope_ids,
            fleet=fleet,
            summaries=summary_store,
        ),
        "metrics": {
            "judge_usage": _judge_usage(conn, lo),
            "daily_cap_hits": len(rows(_metrics.KIND_DAILY_CAP)),
            "ack_deliveries": conn.execute(
                "SELECT COUNT(*) AS n FROM notice_deliveries WHERE delivered_at >= ?", (lo,)
            ).fetchone()["n"],
        },
    }


def _rule_changes(
    changes: list[dict[str, Any]],
    restores: list[dict[str, Any]],
    fleet: Any,  # noqa: ANN401
) -> list[dict[str, Any]]:
    table: dict[tuple[str, str], dict[str, Any]] = {}

    def row(requester: str) -> dict[str, Any]:
        level = fleet.effective_automation(requester) if fleet.get_scope(requester) else "auto"
        return table.setdefault(
            (requester, level),
            {
                "requester": requester,
                "effective_level": level,
                "added": 0,
                "retired": 0,
                "superseded": 0,
                "restored": 0,
            },
        )

    for change in changes:
        detail = change["detail"] or {}
        kind = _OPS.get(detail.get("op", ""))
        if kind is not None:
            row(detail.get("requester") or change["scope_id"] or "?")[kind] += 1
    for restore in restores:
        row(restore["scope_id"] or "?")["restored"] += 1
    return sorted(table.values(), key=lambda r: (r["requester"], r["effective_level"]))


def _open(
    record_store: Any,  # noqa: ANN401
    summary_store: Any,  # noqa: ANN401
    scope_ids: list[str],
    config_path: Path | None,
    now: datetime,
) -> dict[str, Any]:
    held = [
        {
            "id": i.id,
            "kind": i.kind,
            "scope_id": i.scope_id,
            "held_at": i.held_at,
            "summary": i.summary,
        }
        for i in _review.list_held(record_store=record_store, now=now).items
    ]
    proposals = [
        {"id": c.id, "directive_id": c.directive_id, "scope_id": c.scope_id, "note": c.note or ""}
        for sid in scope_ids
        for c in _forgetting.in_force(
            record_store.list_retirement_candidates(scope_id=sid), summary_store
        )
        if c.ground == "judge_proposal"
    ]
    escalated = _pending.operator_pending(record_store, now=now)
    return {"held": held, "judge_proposals": proposals, "escalated": escalated}


def _declines(conn: Any, lo: str) -> list[dict[str, Any]]:  # noqa: ANN401
    return [
        dict(r)
        for r in conn.execute(
            "SELECT scope_id, contribution_id, reason, state, created_at AS since "
            "FROM pending_notices WHERE kind = 'declined' AND created_at >= ? "
            "ORDER BY created_at, rowid",
            (lo,),
        )
    ]


def _health_row(
    record_store: Any,  # noqa: ANN401
    scope_id: str,
    config_path: Path | None,
    now: datetime,
) -> dict[str, Any]:
    stats = _health.scope_stats(record_store, scope_id, now=now)
    item = _health.open_item(record_store, scope_id, config_path=config_path)
    return {
        "last_success_age_seconds": stats["last_success_age_seconds"],
        "failures_since_success": stats["failures_since_success"],
        "waiting": stats["waiting"],
        "context_words": stats["context_words"],
        "context_budget": stats["context_budget"],
        "over_budget_hint": stats["over_budget_hint"],
        "memory_health_open": item is not None,
        "partial_streak": stats["partial_streak"],
    }


def _condense_drops(shrinks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for row in shrinks:
        detail = row["detail"] or {}
        dropped = list(detail.get("dropped_note_ids") or [])
        if detail.get("drastic") or dropped:
            out.append(
                {
                    "scope_id": row["scope_id"],
                    "at": row["at"],
                    "old_words": detail.get("old_words"),
                    "new_words": detail.get("new_words"),
                    "drastic": bool(detail.get("drastic")),
                    "dropped_note_ids": dropped,
                }
            )
    return out


def _review_pass_section(conn: Any, lo: str) -> dict[str, Any]:  # noqa: ANN401
    """The review pass in the window (ADR 0020 D3): its cost (judge_usage kind ``review_pass``, no
    cap) and the findings the operator was given, by kind and by scope."""
    usage = conn.execute(
        "SELECT COUNT(*) AS calls, COALESCE(SUM(input_tokens), 0) AS i, "
        "COALESCE(SUM(output_tokens), 0) AS o FROM judge_usage WHERE call_kind = 'review_pass' "
        "AND SUBSTR(REPLACE(created_at, 'T', ' '), 1, 19) >= ?",
        (lo,),
    ).fetchone()
    passes = conn.execute(
        "SELECT COUNT(*) AS n FROM review_passes WHERE started_at >= ?", (lo,)
    ).fetchone()["n"]
    by_kind: dict[str, int] = {}
    by_scope: dict[str, int] = {}
    pairs: dict[tuple[str, str], int] = {}
    for row in conn.execute(
        "SELECT kind, finding_scope FROM review_reports WHERE recipient_scope = 'operator' "
        "AND state != 'suppressed' AND created_at >= ?",
        (lo,),
    ):
        scope = row["finding_scope"] or "fleet"
        by_kind[row["kind"]] = by_kind.get(row["kind"], 0) + 1
        by_scope[scope] = by_scope.get(scope, 0) + 1
        pairs[(row["kind"], scope)] = pairs.get((row["kind"], scope), 0) + 1
    return {
        "passes": passes,
        "cost": {"calls": usage["calls"], "input_tokens": usage["i"], "output_tokens": usage["o"]},
        "findings_by_kind": dict(sorted(by_kind.items())),
        "findings_by_scope": dict(sorted(by_scope.items())),
        "by_kind_scope": [
            {"kind": k, "scope_id": s, "count": n} for (k, s), n in sorted(pairs.items())
        ],
    }


def _judge_usage(conn: Any, lo: str) -> dict[str, int]:  # noqa: ANN401
    row = conn.execute(
        "SELECT COUNT(*) AS calls, COALESCE(SUM(input_tokens), 0) AS i, "
        "COALESCE(SUM(output_tokens), 0) AS o FROM judge_usage "
        "WHERE SUBSTR(REPLACE(created_at, 'T', ' '), 1, 19) >= ?",
        (lo,),
    ).fetchone()
    return {"calls": row["calls"], "input_tokens": row["i"], "output_tokens": row["o"]}


def format_digest(report: dict[str, Any]) -> str:
    """The text form of :func:`build_digest`."""
    w = report["window"]
    lines = [
        f"Strata digest, {w['since'][:10]} to {w['until'][:10]} ({w['days']} days)",
        f"automation: {report.get('automation_line', report['automation'])}",
        f"Needs you: {report['needs_you']} (strata attention lists them)",
        "",
    ]
    lines.append("What changed (rule changes by requester and effective level):")
    if report["rule_changes"]:
        for r in report["rule_changes"]:
            lines.append(
                f"  {r['requester']} [{r['effective_level']}]: added {r['added']}, "
                f"retired {r['retired']}, superseded {r['superseded']}, restored {r['restored']}"
            )
    else:
        lines.append("  Nothing changed in this window.")
    op = report["open"]
    lines += ["", "Waiting for you:"]
    for h in op["held"]:
        lines.append(f"  held {h['kind']} {h['id']} ({h['scope_id']}): {h['summary']}")
    for p in op["judge_proposals"]:
        lines.append(f"  judge proposal {p['id']} ({p['scope_id']}): retire {p['directive_id']}")
    for e in op["escalated"]:
        lines.append(f"  escalated {e['item_id']} ({e['scope_id']}): {e.get('text', '')}")
    if not (op["held"] or op["judge_proposals"] or op["escalated"]):
        lines.append("  nothing")
    lines += ["", "Declines routed to the operator:"]
    lines += [
        f"  {d['scope_id']} {d['contribution_id']}: {d['reason']}" for d in report["declines"]
    ]
    if not report["declines"]:
        lines.append("  none")
    lines += ["", "Scope health:"]
    for sid, h in report["health"].items():
        age = h["last_success_age_seconds"]
        fails = ", ".join(f"{k} x{n}" for k, n in h["failures_since_success"].items()) or "none"
        lines.append(
            f"  {sid}: last success {'never' if age is None else f'{age}s ago'}; "
            f"failures since: {fails}; waiting {h['waiting']}; context "
            f"{h['context_words']}/{h['context_budget']} words; "
            f"memory_health {'OPEN' if h['memory_health_open'] else 'closed'}; "
            f"partial streak {h['partial_streak']}"
            + (f"; {h['over_budget_hint']}" if h["over_budget_hint"] else "")
        )
    lines += ["", "Large condense drops:"]
    for d in report["condense_drops"]:
        lines.append(
            f"  {d['scope_id']} {d['old_words']}->{d['new_words']} words"
            + (", drastic" if d["drastic"] else "")
            + (f", dropped {', '.join(d['dropped_note_ids'])}" if d["dropped_note_ids"] else "")
        )
    if not report["condense_drops"]:
        lines.append("  none")
    lines.append(f"  notice lines re-inserted: {report['notice_restored']}")
    for h in report["notice_holds"]:
        lines.append(f"  notice hold {h['id']} ({h['scope_id']}): {h['reason']}")
    lines += ["", "Removed:"]
    lines += [f"  {_history.format_removal(r)}" for r in report["removals"]] or ["  nothing"]
    rp = report["review_pass"]
    lines += ["", "Review pass:"]
    if not rp["passes"] and not rp["cost"]["calls"]:
        lines.append("  no pass ran in this window")
    else:
        lines.append(
            f"  {rp['passes']} pass(es); cost: {rp['cost']['calls']} judge calls, tokens in "
            f"{rp['cost']['input_tokens']}, out {rp['cost']['output_tokens']}"
        )
        lines += [
            f"  {x['kind']} in {x['scope_id']}: {x['count']}" for x in rp["by_kind_scope"]
        ] or ["  no findings"]
    m = report["metrics"]
    u = m["judge_usage"]
    lines += [
        "",
        "Metrics:",
        f"  judge calls {u['calls']}, tokens in {u['input_tokens']}, out {u['output_tokens']}",
        f"  daily cap hits {m['daily_cap_hits']}",
        f"  acknowledgement deliveries {m['ack_deliveries']}",
    ]
    if report.get("judge_metrics"):
        lines += ["", *_derived.format_lines(report["judge_metrics"])]
    return "\n".join(lines)
