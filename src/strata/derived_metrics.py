"""1.24.1 S5: eight operator metrics (M1-M8) computed from rows the engine already records. No new
judge call, no new table, no write. ``strata stats memory`` (text and ``--json``) and ``strata
digest`` show them.

M5 classes come ONLY from the fixed bracket tags the engine itself appends to a judgment's
notes (:data:`DECLINE_TAGS`); an untagged decline counts as ``other``. Nothing reads the model's
own prose.
The judge's prose-only duplicate declines (e.g. "duplicates the content of contribution c_...")
carry no engine tag and land in ``other``; ``relevance`` has no engine tag yet and stays 0.
``followed_rule_report`` is the #262 shape (a note reporting a followed rule) sized apart.
"""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable
from datetime import datetime
from typing import Any

#: the window and stamp format: judge_usage and the metrics rows use both 'T' and ' ' separators
_STAMP = "%Y-%m-%d %H:%M:%S"

#: The engine's own decline tags, in the order they are tried. (prefix of a bracketed note -> class)
#: Every form the code appends is listed here (scope_manager.py: _inherited_relation_note, the
#: refusal at the operator-directive check, the attribution re-check's ``[declined (...)]`` suffix,
#: and the D14 reason ``ungiven_operator_reason``). ``relevance`` has no engine tag today: it is
#: reserved and stays 0 until the engine writes one.
DECLINE_TAGS: tuple[tuple[str, str], ...] = (
    ("[Declined: contrary to inherited directive", "contrary_to_rule"),
    ("[Refused: contrary to inherited directive", "contrary_to_rule"),
    ("[Declined: a report of following or departing from", "followed_rule_report"),
    ("[Declined: ", "contrary_to_rule"),  # the other [Declined: {id} ...] forms name a rule's id
    ("[declined (", "attribution"),  # manufactured attribution, names fleet authority, spans, ...
)
#: the D14 decline reason is fixed engine text, not a bracket tag
DUPLICATE_MARKER = "restates operator directive"
#: the engine's note on a decline as the duplicate of a note that is in memory (#279)
DUPLICATE_OF_TAG = "[Duplicate of "
#: and on a decline that stood after a second claim on a note that is not in memory (#279). Its
#: class is listed only when there is one.
UNSTORED_CLAIM_TAG = "[Duplicate claim on "
UNSTORED_CLAIM_CLASS = "duplicate_claim_not_in_memory"
CLASSES = (
    "contrary_to_rule",
    "followed_rule_report",
    "duplicate",
    "attribution",
    "relevance",
    "other",
)


def _lo(now: datetime, since_days: int) -> str:
    from datetime import timedelta  # noqa: PLC0415

    return (now - timedelta(days=since_days)).strftime(_STAMP)


def _pct(values: list[float], q: float) -> int | None:
    """Nearest-rank percentile; ``None`` for no values."""
    if not values:
        return None
    ordered = sorted(values)
    return int(ordered[max(0, math.ceil(q * len(ordered)) - 1)])


def _summary(values: list[float]) -> dict[str, int | None]:
    return {
        "n": len(values),
        "p50": _pct(values, 0.5),
        "p95": _pct(values, 0.95),
        "max": int(max(values)) if values else None,
    }


def _keep(scope: str | None, scopes: Collection[str] | None, only: str | None) -> bool:
    return (
        scope is not None
        and (only is None or scope == only)
        and (scopes is None or scope in scopes)
    )


def decline_class(notes: str | None) -> str:
    """The M5 class of one decline: its engine tag, else ``other``."""
    text = notes or ""
    if UNSTORED_CLAIM_TAG in text:
        return UNSTORED_CLAIM_CLASS
    if DUPLICATE_MARKER in text or DUPLICATE_OF_TAG in text:
        return "duplicate"
    for prefix, name in DECLINE_TAGS:
        if prefix in text:
            return name
    return "other"


def m1_output_tokens(conn: Any, lo: str, scopes: Collection[str] | None, only: str | None) -> dict:  # noqa: ANN401
    """Output tokens per judge call, p50/p95/max per scope, split by what became of the
    contribution: ``verdict`` (it has a judgment), ``truncated`` (no judgment, a
    JudgeOutputTruncated attempt), ``other_failure`` (no judgment, another failed attempt),
    ``waiting`` (no attempt)."""
    out: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    rows = conn.execute(
        "SELECT u.scope_id, u.output_tokens, "
        "EXISTS (SELECT 1 FROM judgments j WHERE j.contribution_id = u.contribution_id), "
        "EXISTS (SELECT 1 FROM judgment_attempts a WHERE a.contribution_id = u.contribution_id "
        "        AND a.error_class = 'JudgeOutputTruncated'), "
        "EXISTS (SELECT 1 FROM judgment_attempts a WHERE a.contribution_id = u.contribution_id) "
        "FROM judge_usage u WHERE u.contribution_id IS NOT NULL AND u.output_tokens IS NOT NULL "
        "AND replace(u.created_at, 'T', ' ') >= ?",
        (lo,),
    ).fetchall()
    for scope, tokens, judged, truncated, attempted in rows:
        if not _keep(scope, scopes, only):
            continue
        cls = (
            "verdict"
            if judged
            else "truncated"
            if truncated
            else "other_failure"
            if attempted
            else "waiting"
        )
        out[scope][cls].append(tokens)
    return {s: {c: _summary(v) for c, v in sorted(by.items())} for s, by in sorted(out.items())}


def m2_truncations(conn: Any, lo: str, scopes: Collection[str] | None, only: str | None) -> dict:  # noqa: ANN401
    """Per scope per day: truncated answers, and the retry's result (recovered or failed twice)."""
    out: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    for scope, kind, detail, at in conn.execute(
        "SELECT scope_id, kind, detail, at FROM metrics_events WHERE kind IN "
        "('judge_output_truncated', 'judge_retry_higher_limit') AND at >= ?",
        (lo,),
    ):
        if not _keep(scope, scopes, only):
            continue
        day = at[:10]
        if kind == "judge_output_truncated":
            out[scope][day]["truncated"] += 1
        else:
            ok = bool((json.loads(detail) if detail else {}).get("succeeded"))
            out[scope][day]["recovered_on_retry" if ok else "failed_twice"] += 1
    return {
        s: {
            d: {k: c.get(k, 0) for k in ("truncated", "recovered_on_retry", "failed_twice")}
            for d, c in sorted(days.items())
        }
        for s, days in sorted(out.items())
    }


def m3_waiting(conn: Any, scopes: Collection[str] | None, only: str | None) -> dict:  # noqa: ANN401
    """Per scope, what is waiting, split: judge queue, refresh queue (unprocessed change events),
    never-judged notices (processed manager-refresh rows) and engine notes."""
    from strata.record_store import is_engine_note, is_refresh_notice, judge_queue  # noqa: PLC0415

    out: dict[str, Counter] = defaultdict(Counter)
    for row in judge_queue(conn, only, scope_ids=scopes):
        out[row["scope_id"]]["judge_queue"] += 1
    for scope, n in conn.execute(
        "SELECT scope_id, COUNT(*) FROM change_events WHERE processed_at IS NULL GROUP BY scope_id"
    ):
        if _keep(scope, scopes, only):
            out[scope]["refresh_queue"] += n
    for scope, subject, processed in conn.execute(
        "SELECT c.scope_id, c.subject, "
        "EXISTS (SELECT 1 FROM change_events e WHERE e.contribution_id = c.id "
        "        AND e.processed_at IS NULL) "
        "FROM contributions c WHERE NOT EXISTS "
        "(SELECT 1 FROM judgments j WHERE j.contribution_id = c.id)"
    ):
        if not _keep(scope, scopes, only):
            continue
        if is_engine_note(subject):
            out[scope]["engine_notes"] += 1
        elif is_refresh_notice(subject) and not processed:
            out[scope]["never_judged_notices"] += 1
    keys = ("judge_queue", "refresh_queue", "never_judged_notices", "engine_notes")
    return {s: {k: c.get(k, 0) for k in keys} for s, c in sorted(out.items())}


def m4_rules(
    conn: Any,  # noqa: ANN401
    fleet: Any,  # noqa: ANN401
    summaries: Any,  # noqa: ANN401
    scopes: Collection[str] | None,
    only: str | None,
) -> dict:
    """Per scope: directives admitted in the record, present in the summary, retired, superseded,
    lapsed, and unexplained (= lost: the review pass's lost_rule ids); plus the review pass's
    lost_rule count per pass (over time)."""
    from strata import review_pass  # noqa: PLC0415

    admitted: dict[str, list[str]] = defaultdict(list)
    for cid, scope in conn.execute(
        "SELECT c.id, c.scope_id FROM contributions c JOIN judgments j ON j.contribution_id = c.id "
        "WHERE j.decision = 'accept_as_directive' "
        "AND (j.disposition IS NULL OR j.disposition = 'approved') ORDER BY c.rowid"
    ):
        if _keep(scope, scopes, only):
            admitted[scope].append(cid)
    retired = {
        r[0]: r[1]
        for r in conn.execute("SELECT directive_id, cause FROM retirements")  # noqa: S608
    }
    superseded = {
        r[0]
        for r in conn.execute("SELECT supersedes FROM contributions WHERE supersedes IS NOT NULL")
    }
    lost: Counter = Counter()
    for f in review_pass.lost_rules(_Shim(conn), fleet, summaries):
        lost[f["scope_id"]] += len(f["item_ids"])
    out: dict[str, dict[str, int]] = {}
    for scope, ids in sorted(admitted.items()):
        present = {
            d.id for d in (summaries.read(scope).directives if summaries.read(scope) else [])
        }
        out[scope] = {
            "admitted": len(ids),
            "in_summary": sum(1 for i in ids if i in present),
            "retired": sum(1 for i in ids if i in retired and retired[i] != "date_lapse"),
            "lapsed": sum(1 for i in ids if retired.get(i) == "date_lapse"),
            "superseded": sum(1 for i in ids if i in superseded),
            "unexplained": lost.get(scope, 0),
        }
    over_time = [
        {"pass_id": pid, "lost_rules": n}
        for pid, n in conn.execute(
            "SELECT pass_id, SUM(json_array_length(item_ids_json)) FROM review_reports "
            "WHERE recipient_scope = 'operator' AND kind = 'lost_rule' GROUP BY pass_id "
            "ORDER BY MIN(rowid)"
        )
    ]
    return {"scopes": out, "lost_rule_per_pass": over_time}


class _Shim:
    """lost_rules wants a store with ``_conn``; the connection is all it uses."""

    def __init__(self, conn: Any) -> None:  # noqa: ANN401
        self._conn = conn


def m5_declines(conn: Any, lo: str, scopes: Collection[str] | None, only: str | None) -> dict:  # noqa: ANN401
    """Declines per scope by the class of the engine's own tag in the judgment's notes."""
    out: dict[str, Counter] = defaultdict(Counter)
    for scope, notes in conn.execute(
        "SELECT c.scope_id, j.notes FROM judgments j JOIN contributions c "
        "ON c.id = j.contribution_id WHERE j.decision = 'decline' "
        "AND replace(j.created_at, 'T', ' ') >= ?",
        (lo,),
    ):
        if _keep(scope, scopes, only):
            out[scope][decline_class(notes)] += 1
    extra = (UNSTORED_CLAIM_CLASS,)
    return {
        s: {c: n.get(c, 0) for c in (*CLASSES, *(e for e in extra if n[e]))}
        for s, n in sorted(out.items())
    }


def m6_latency(conn: Any, lo: str, scopes: Collection[str] | None, only: str | None) -> dict:  # noqa: ANN401
    """Per scope per day: judge latency p50/p95 (ms) and the failed attempts by error class."""
    lat: dict[tuple[str, str], list[float]] = defaultdict(list)
    for scope, ms, at in conn.execute(
        "SELECT scope_id, latency_ms, replace(created_at, 'T', ' ') FROM judge_usage "
        "WHERE latency_ms IS NOT NULL AND replace(created_at, 'T', ' ') >= ?",
        (lo,),
    ):
        if _keep(scope, scopes, only):
            lat[(scope, at[:10])].append(ms)
    fails: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for scope, cls, at in conn.execute(
        "SELECT c.scope_id, a.error_class, replace(a.attempted_at, 'T', ' ') "
        "FROM judgment_attempts a JOIN contributions c ON c.id = a.contribution_id "
        "WHERE replace(a.attempted_at, 'T', ' ') >= ?",
        (lo,),
    ):
        if _keep(scope, scopes, only):
            fails[(scope, at[:10])][cls] += 1
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    for key in sorted(set(lat) | set(fails)):
        scope, day = key
        out[scope][day] = {
            "latency_ms": {"p50": _pct(lat.get(key, []), 0.5), "p95": _pct(lat.get(key, []), 0.95)},
            "failures": dict(sorted(fails[key].items())),
        }
    return dict(sorted(out.items()))


def m7_alerts(conn: Any, lo: str) -> dict:  # noqa: ANN401
    """Per trigger: opened and closed in the window, the repeat count and the acknowledgements."""
    out: dict[str, Counter] = defaultdict(Counter)
    for trigger, first, closed, state, count, ack in conn.execute(
        "SELECT trigger, replace(first_seen, 'T', ' '), replace(closed_at, 'T', ' '), state, "
        "count, ack_reason FROM alerts"
    ):
        row = out[trigger]
        if first >= lo:
            row["opened"] += 1
            row["repeats"] += max(0, count - 1)
        if closed and closed >= lo:
            row["closed"] += 1
        if state == "acked" and ack and (closed or first) >= lo:
            row["acked"] += 1
    return {
        t: {k: c.get(k, 0) for k in ("opened", "closed", "repeats", "acked")}
        for t, c in sorted(out.items())
    }


def m8_findings(conn: Any, scopes: Collection[str] | None, only: str | None) -> dict:  # noqa: ANN401
    """Review findings per pass by kind and scope, open versus dismissed (the operator's copy of
    each finding, one row per finding)."""
    out: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    for pid, kind, scope, state in conn.execute(
        "SELECT pass_id, kind, finding_scope, state FROM review_reports "
        "WHERE recipient_scope = 'operator' AND state != 'suppressed' ORDER BY rowid"
    ):
        if scope is None or _keep(scope, scopes, only):
            out[pid][f"{kind}/{scope or 'fleet'}"][state] += 1
    return {
        pid: {
            k: {"open": c.get("open", 0), "dismissed": c.get("dismissed", 0)} for k, c in by.items()
        }
        for pid, by in out.items()
    }


def build(
    record_store: Any,  # noqa: ANN401
    *,
    since_days: int,
    now: datetime,
    scope_id: str | None = None,
    scopes: Iterable[str] | None = None,
    fleet: Any = None,  # noqa: ANN401
    summaries: Any = None,  # noqa: ANN401
) -> dict[str, Any]:
    """M1-M8 for the window. *scopes* limits the report to the fleet's scopes (``None``: every
    scope with rows); M4 needs the *fleet* and the *summaries* and is left out without them."""
    conn = record_store._conn  # noqa: SLF001
    keep = None if scopes is None else set(scopes)
    lo = _lo(now, since_days)
    report: dict[str, Any] = {
        "m1_output_tokens": m1_output_tokens(conn, lo, keep, scope_id),
        "m2_truncations": m2_truncations(conn, lo, keep, scope_id),
        "m3_waiting": m3_waiting(conn, keep, scope_id),
        "m5_declines": m5_declines(conn, lo, keep, scope_id),
        "m6_latency": m6_latency(conn, lo, keep, scope_id),
        "m7_alerts": m7_alerts(conn, lo),
        "m8_findings": m8_findings(conn, keep, scope_id),
    }
    if fleet is not None and summaries is not None:
        report["m4_rules"] = m4_rules(conn, fleet, summaries, keep, scope_id)
    return dict(sorted(report.items()))


def format_lines(report: dict[str, Any]) -> list[str]:  # noqa: PLR0912
    """The text form: one block per metric, empty metrics say so."""
    lines = ["Judge metrics (from recorded rows; nothing is judged):"]

    def block(title: str, rows: list[str]) -> None:
        lines.append(f"  {title}")
        lines.extend(f"    {r}" for r in rows or ["(none in this window)"])

    block(
        "M1 judge output tokens per call (n, p50/p95/max) by outcome:",
        [
            f"{s}: "
            + "; ".join(f"{c} {v['n']} ({v['p50']}/{v['p95']}/{v['max']})" for c, v in by.items())
            for s, by in report["m1_output_tokens"].items()
        ],
    )
    block(
        "M2 truncations per scope per day (cut / recovered on retry / failed twice):",
        [
            f"{s} {d}: {v['truncated']} / {v['recovered_on_retry']} / {v['failed_twice']}"
            for s, days in report["m2_truncations"].items()
            for d, v in days.items()
        ],
    )
    block(
        "M3 waiting (judge / change-notice backlog / never-judged notices / engine notes):",
        [
            f"{s}: {v['judge_queue']} / {v['refresh_queue']} / {v['never_judged_notices']} / "
            f"{v['engine_notes']}"
            for s, v in report["m3_waiting"].items()
        ],
    )
    if "m4_rules" in report:
        m4 = report["m4_rules"]
        block(
            "M4 directives (admitted / in summary / retired / lapsed / superseded / unexplained):",
            [
                f"{s}: {v['admitted']} / {v['in_summary']} / {v['retired']} / {v['lapsed']} / "
                f"{v['superseded']} / {v['unexplained']}"
                for s, v in m4["scopes"].items()
            ]
            + [
                f"pass {p['pass_id']}: {p['lost_rules']} lost_rule id(s)"
                for p in m4["lost_rule_per_pass"]
            ],
        )
    block(
        "M5 declines by the engine's own tag (" + ", ".join(CLASSES) + "):",
        [
            f"{s}: "
            + ", ".join(f"{c} {v[c]}" for c in CLASSES)
            + (
                f", duplicate claims on notes not in memory {v[UNSTORED_CLAIM_CLASS]}"
                if UNSTORED_CLAIM_CLASS in v
                else ""
            )
            for s, v in report["m5_declines"].items()
        ],
    )
    block(
        "M6 judge latency ms p50/p95 and failures per scope per day:",
        [
            f"{s} {d}: {v['latency_ms']['p50']}/{v['latency_ms']['p95']}; failures "
            + (", ".join(f"{k} {n}" for k, n in v["failures"].items()) or "none")
            for s, days in report["m6_latency"].items()
            for d, v in days.items()
        ],
    )
    block(
        "M7 alerts (opened / closed / repeats / acked):",
        [
            f"{t}: {v['opened']} / {v['closed']} / {v['repeats']} / {v['acked']}"
            for t, v in report["m7_alerts"].items()
        ],
    )
    block(
        "M8 review findings per pass, kind/scope (open / dismissed):",
        [
            f"{pid} {k}: {v['open']} / {v['dismissed']}"
            for pid, by in report["m8_findings"].items()
            for k, v in by.items()
        ],
    )
    return lines
