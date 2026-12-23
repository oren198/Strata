"""Memory health, derived from the outcome rows (1.24.0 slice 2b).

Every judgment attempt writes one ``judgment_outcome`` metrics row (success or a named failure),
but the scope's health signal does NOT depend on metrics, which are best-effort and purged: the
open ``memory_health`` item and the per-scope failure counts are read off the RECORD
(``judgments`` and ``judgment_attempts``). The only metrics row it reads is the dismissal, and
losing that only shows the item again. So "no news" can never hide a frozen scope.

An EPISODE is the run of attempts after a scope's last success (a verdict, accept or decline). The
item opens when the episode holds ``memory_health_failures`` failed outcomes or any
context-loss hold, closes at the next success (a new episode then gets a new id), and is one item
per scope: later failures update its counts and classes. ``JudgeDailyCapReached`` failures are
fleet-wide: they are shown in the stats but never count toward an item.
"""

from __future__ import annotations

import contextlib
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from strata import memory_settings as _memory_settings
from strata import metrics as _metrics
from strata.record_store import judge_queue as _judge_queue_rows

#: A failure of this class is the operator's fleet-wide cap, not the scope's own memory.
FLEET_WIDE_CLASS = "JudgeDailyCapReached"

_EPISODE_ROWS = 5000


def parse_at(stamp: str) -> datetime:
    return datetime.strptime(stamp[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)


def item_id(scope_id: str, last_success_row: int) -> str:
    return f"mh_{scope_id}_{last_success_row}"


def scope_of_item(item: str) -> str | None:
    """The scope an ``mh_<scope>_<n>`` id names, or ``None``."""
    if not item.startswith("mh_") or item.count("_") < 2:
        return None
    return item[3:].rsplit("_", 1)[0]


_HOLD_WORDS = re.compile(r"(\d+) words became (\d+)")


def episode(record_store: Any, scope_id: str) -> dict[str, Any]:  # noqa: ANN401
    """The scope's failed attempts since its last verdict, read from the RECORD (``judgments`` and
    ``judgment_attempts``), never from the metrics rows: those are best-effort and purged, and a
    scope's health signal must not depend on either.

    "Since" compares timestamps; within one second the contribution's insertion order decides
    (a verdict's contribution against the failed attempt's). A dismissal is a metrics row: losing
    one only shows the item again."""
    conn = record_store._conn  # noqa: SLF001
    verdict = conn.execute(
        "SELECT j.rowid AS jid, j.created_at AS at, c.rowid AS crow FROM judgments j "
        "JOIN contributions c ON c.id = j.contribution_id WHERE c.scope_id = ? "
        "ORDER BY j.created_at DESC, j.rowid DESC LIMIT 1",
        (scope_id,),
    ).fetchone()
    failures: list[dict[str, Any]] = []
    holds: list[dict[str, Any]] = []
    rows = conn.execute(
        "SELECT a.rowid AS aid, a.attempted_at AS at, a.error_class AS error_class, "
        "a.message AS message, c.rowid AS crow FROM judgment_attempts a "
        "JOIN contributions c ON c.id = a.contribution_id WHERE c.scope_id = ? "
        "ORDER BY a.attempted_at DESC, a.rowid DESC",
        (scope_id,),
    ).fetchall()
    for row in rows:
        if verdict is not None and (row["at"], row["crow"]) <= (verdict["at"], verdict["crow"]):
            continue
        failures.append({"id": row["aid"], "at": row["at"], "error_class": row["error_class"]})
        if row["error_class"] == "ContextLossHold" or (
            row["error_class"] == "CondenseFailed"
            and (row["message"] or "").startswith(("ContextLossHold", "CondenseNoticeHold"))
        ):  # a condense the guard held is a hold too (slice 2c)
            found = _HOLD_WORDS.search(row["message"] or "")
            holds.append(
                {
                    "at": row["at"],
                    "old_words": int(found.group(1)) if found else None,
                    "new_words": int(found.group(2)) if found else None,
                }
            )
    last_id = verdict["jid"] if verdict is not None else 0
    try:
        dismissed = any(
            (r["detail"] or {}).get("item_id") == item_id(scope_id, last_id)
            for r in record_store.list_metric_events(
                kind=_metrics.KIND_MEMORY_HEALTH_DISMISSED, scope_id=scope_id
            )
        )
    except Exception:  # noqa: BLE001 — an unreadable metrics table only re-shows the item
        dismissed = False
    return {
        "last_success_id": last_id,
        "last_success_at": verdict["at"] if verdict is not None else None,
        "failures": failures,  # newest first
        "holds": holds,  # newest first
        "dismissed": dismissed,
    }


def _classes(failures: list[dict[str, Any]], *, counted_only: bool) -> dict[str, int]:
    counts = Counter(
        f["error_class"] or "unknown"
        for f in failures
        if not counted_only or f["error_class"] != FLEET_WIDE_CLASS
    )
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def open_item(
    record_store: Any,  # noqa: ANN401
    scope_id: str,
    *,
    config_path: Path | None = None,
) -> dict[str, Any] | None:
    """The scope's open ``memory_health`` item, or ``None``. One per scope: the one for the
    current episode."""
    ep = episode(record_store, scope_id)
    counted = [f for f in ep["failures"] if f["error_class"] != FLEET_WIDE_CLASS]
    threshold = _memory_settings.read(config_path, _memory_settings.MEMORY_HEALTH_FAILURES)
    stuck, _last = partial_streak(record_store, scope_id)
    stuck_over = stuck >= threshold
    if ep["dismissed"] or not (len(counted) >= threshold or ep["holds"] or stuck_over):
        return None
    classes = _classes(ep["failures"], counted_only=True)
    if stuck_over and not ep["holds"] and len(counted) < threshold:
        sizes = record_store.list_metric_events(
            kind=_metrics.KIND_CONTEXT_SIZE, scope_id=scope_id, descending=True, limit=1
        )
        now_words = ((sizes[0]["detail"] or {}).get("words") if sizes else None) or "?"
        reason = (
            f"Your scope's context is still over its budget ({now_words} words) after {stuck} "
            "condenses in a row that each made progress. Contributions are being judged; if this "
            "continues, tell the operator."
        )
        since = _last["at"] if _last else ep["last_success_at"]
    elif ep["holds"]:
        hold = ep["holds"][0]
        lost = (
            f"{hold['old_words']}→{hold['new_words']} words"
            if hold["old_words"] is not None
            else "notes it rests on"
        )
        reason = (
            "A rewrite of your scope's context was refused because it would have lost "
            f"{lost}; the contribution is pending."
        )
        since = ep["holds"][-1]["at"]
    else:
        when = (
            f"since {ep['last_success_at'][:10]}"
            if ep["last_success_at"]
            else "in the period these rows cover"
        )
        listed = ", ".join(f"{name} ×{n}" for name, n in classes.items())
        reason = (
            f"Your scope's memory has not accepted a contribution {when}: the last "
            f"{len(counted)} attempts failed ({listed}). Contributions are kept and will be "
            "judged again; nothing is lost. If this continues, tell the operator."
        )
        since = counted[-1]["at"]
    hint = over_budget_hint(record_store, scope_id)
    if hint is not None:
        reason = f"{reason} {hint['text']}"
    return {
        "id": item_id(scope_id, ep["last_success_id"]),
        "since": since,
        "reason": reason,
        "about": {
            "failures": len(counted),
            "classes": classes,
            "context_loss_holds": len(ep["holds"]),
            "last_success_at": ep["last_success_at"],
        },
    }


def over_budget_hint(
    record_store: Any,  # noqa: ANN401
    scope_id: str,
) -> dict[str, Any] | None:
    """When the scope's latest ``context_size`` row is over its budget: ``{words, budget, text}``,
    where text is what the operator should do about it. ``None`` when within budget (or unknown)."""
    try:
        rows = record_store.list_metric_events(
            kind=_metrics.KIND_CONTEXT_SIZE, scope_id=scope_id, descending=True, limit=1
        )
    except Exception:  # noqa: BLE001 — an unreadable metrics table shows no hint
        return None
    detail = (rows[0]["detail"] or {}) if rows else {}
    if not detail.get("over"):
        return None
    words, budget = detail.get("words"), detail.get("budget")
    return {
        "words": words,
        "budget": budget,
        "text": (
            f"Your scope's memory is over its word budget ({words} of {budget} words). Tell the "
            f"operator: raising STRATA_SUMMARY_MAX_WORDS above {words} lets contributions be "
            "judged again."
        ),
    }


def partial_streak(
    record_store: Any,  # noqa: ANN401
    scope_id: str,
) -> tuple[int, dict[str, Any] | None]:
    """Consecutive condenses that made progress but left the context over budget (newest first,
    ended by a condense that fitted or by a context back within budget), and the latest partial's
    before/after."""
    try:
        return _partial_streak(record_store, scope_id)
    except Exception:  # noqa: BLE001 — an unreadable metrics table means no partials to show
        return 0, None


def _partial_streak(
    record_store: Any,  # noqa: ANN401
    scope_id: str,
) -> tuple[int, dict[str, Any] | None]:
    try:
        return _partial_streak(record_store, scope_id)
    except Exception:  # noqa: BLE001 — an unreadable metrics table means no partials to show
        return 0, None


def _partial_streak(
    record_store: Any,  # noqa: ANN401
    scope_id: str,
) -> tuple[int, dict[str, Any] | None]:
    sizes = record_store.list_metric_events(
        kind=_metrics.KIND_CONTEXT_SIZE, scope_id=scope_id, descending=True, limit=1
    )
    if sizes and not (sizes[0]["detail"] or {}).get("over"):
        return 0, None
    streak = 0
    for row in record_store.list_metric_events(
        kind=_metrics.KIND_CONTEXT_SHRINK, scope_id=scope_id, descending=True, limit=50
    ):
        detail = row["detail"] or {}
        if detail.get("source") != "condense":
            continue
        if not detail.get("partial"):
            break
        streak += 1  # noqa: SIM113
    last = None
    for row in record_store.list_metric_events(
        kind=_metrics.KIND_CONDENSE_PARTIAL, scope_id=scope_id, descending=True, limit=1
    ):
        d = row["detail"] or {}
        last = {
            "at": row["at"],
            "old_words": d.get("old_words"),
            "new_words": d.get("new_words"),
            "budget": d.get("budget"),
        }
    return (streak, last) if streak else (0, last)


def scope_stats(
    record_store: Any,  # noqa: ANN401
    scope_id: str,
    *,
    now: datetime,
    fleet: Any = None,  # noqa: ANN401 — the caller's loaded FleetConfig, so it is read once
) -> dict[str, Any]:
    """The per-scope section of ``strata stats memory``."""
    ep = episode(record_store, scope_id)
    sizes = record_store.list_metric_events(
        kind=_metrics.KIND_CONTEXT_SIZE, scope_id=scope_id, descending=True, limit=200
    )
    streak = 0
    for row in sizes:
        if not (row["detail"] or {}).get("over"):
            break
        streak += 1
    latest = (sizes[0]["detail"] or {}) if sizes else {}
    last = ep["last_success_at"]
    last_condense = None
    for row in record_store.list_metric_events(
        kind=_metrics.KIND_CONTEXT_SHRINK, scope_id=scope_id, descending=True, limit=50
    ):
        detail = row["detail"] or {}
        if detail.get("source") == "condense":
            dropped = list(detail.get("dropped_note_ids") or [])
            last_condense = {
                "at": row["at"],
                "old_words": detail.get("old_words"),
                "new_words": detail.get("new_words"),
                "drastic": bool(detail.get("drastic")),
                "dropped_n": len(dropped),
                "dropped_note_ids": dropped,
            }
            break
    partials, last_partial = partial_streak(record_store, scope_id)
    return {
        "over_budget_hint": (over_budget_hint(record_store, scope_id) or {}).get("text"),
        "last_condense": last_condense,
        "last_partial": last_partial,
        "partial_streak": partials,
        "last_success_at": last,
        "last_success_age_seconds": (
            None if last is None else int((now - parse_at(last)).total_seconds())
        ),
        "failures_since_success": _classes(ep["failures"], counted_only=False),
        "context_loss_holds_since_success": len(ep["holds"]),
        "waiting": len(waiting_contributions(record_store, scope_id=scope_id, fleet=fleet)),
        "context_words": latest.get("words"),
        "context_budget": latest.get("budget"),
        "over_budget_streak": streak,
    }


def load_fleet(fleet: Any = None) -> Any:  # noqa: ANN401
    """*fleet* when the caller holds one, else fleet.yaml loaded the way the CLI and the MCP server
    resolve it; ``None`` when it cannot be loaded (callers then filter and judge nothing)."""
    try:
        if fleet is not None:
            return fleet
        from strata.fleet_config import FleetConfig  # noqa: PLC0415
        from strata.project_config import resolve_storage_paths  # noqa: PLC0415
        from strata.settings import Settings  # noqa: PLC0415

        # a FRESH Settings, never the cached get_settings(): a long-lived process must see the
        # fleet.yaml the environment and the project config name now, not the one it first saw
        path = Path(resolve_storage_paths(Settings()).fleet_yaml_path)
        return FleetConfig.load(path) if path.exists() else None
    except Exception:  # noqa: BLE001 — a fleet that cannot be read never breaks a report
        return None


def fleet_scope_ids(fleet: Any = None) -> set[str] | None:  # noqa: ANN401
    """The ids of the scopes in fleet.yaml: from *fleet* when the caller holds one, else loaded
    the way the CLI and the MCP server resolve it. ``None`` when it cannot be loaded: a caller
    then filters nothing (fail-safe: behaviour as it was before the fleet was consulted)."""
    loaded = load_fleet(fleet)
    return None if loaded is None else {s.id for s in loaded.scopes}


def waiting_contributions(
    record_store: Any,  # noqa: ANN401
    *,
    scope_id: str | None = None,
    fleet: Any = None,  # noqa: ANN401
) -> list[dict[str, Any]]:
    """Contributions waiting for a judge (``record_store.judge_queue``): ``{id, created_at,
    error_class}`` (the last attempt's class, or ``None`` when none was recorded)."""
    rows = _judge_queue(record_store, scope_id=scope_id, fleet=fleet)
    return [
        {"id": r["id"], "created_at": r["created_at"], "error_class": r["error_class"]}
        for r in rows
    ]


def _judge_queue(
    record_store: Any,  # noqa: ANN401
    *,
    scope_id: str | None = None,
    fleet: Any = None,  # noqa: ANN401
) -> list[Any]:
    return _judge_queue_rows(
        record_store._conn,  # noqa: SLF001
        scope_id,
        scope_ids=fleet_scope_ids(fleet),
    )


BUCKETS = (("<1h", 3600), ("<1d", 86400), ("<7d", 7 * 86400), ("older", None))


def pending_ages(
    record_store: Any,  # noqa: ANN401
    *,
    scope_id: str | None,
    now: datetime,
    fleet: Any = None,  # noqa: ANN401 — the caller's loaded FleetConfig, so it is read once
) -> dict[str, Any]:
    """Contributions without a verdict by age bucket, and the failed ones by error class."""
    waiting = {name: 0 for name, _ in BUCKETS}
    failed: Counter[str] = Counter()
    for row in waiting_contributions(record_store, scope_id=scope_id, fleet=fleet):
        age = (now - parse_at(row["created_at"])).total_seconds()
        for name, limit in BUCKETS:
            if limit is None or age < limit:
                waiting[name] += 1
                break
        if row["error_class"]:
            failed[row["error_class"]] += 1
    return {"waiting": waiting, "failed_by_class": dict(sorted(failed.items()))}


def scopes_with_outcomes(record_store: Any, *, scope_id: str | None = None) -> list[str]:  # noqa: ANN401
    """Scopes with any contribution or any monitoring row."""
    extra = " WHERE scope_id = ?" if scope_id else ""
    params = (scope_id,) if scope_id else ()
    conn = record_store._conn  # noqa: SLF001
    found = {
        r[0] for r in conn.execute(f"SELECT DISTINCT scope_id FROM contributions{extra}", params)
    }
    with contextlib.suppress(Exception):  # the contribution list above stands without metrics
        found |= {
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT scope_id FROM metrics_events WHERE scope_id IS NOT NULL "
                "AND kind IN (?, ?)" + (" AND scope_id = ?" if scope_id else ""),
                (_metrics.KIND_JUDGMENT_OUTCOME, _metrics.KIND_CONTEXT_SIZE, *params),
            )
        }
    return sorted(found)
