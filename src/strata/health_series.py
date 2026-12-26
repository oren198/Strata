"""A daily series of what the engine already records (1.26, #292): notes, judge calls, sessions
and removals per UTC day, how long since each scope learned, and the engine versions seen.

Reads only. A source with no rows yet on a day is left out of that day and named in ``not_kept``,
so a missing source never reads as zero.
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from strata.judge_usage import _group_rows, configured_daily_token_cap, load_price_table
from strata.session_state import (
    compute_fleet_staleness,
    freshness_state,
    last_learned_at,
    session_outcome,
)

if TYPE_CHECKING:
    from strata.fleet_config import FleetConfig
    from strata.record_store import RecordStore
    from strata.session_state import SessionState, SessionStateStore
    from strata.summary_store import SummaryStore

#: The longest range one series covers, in days.
MAX_DAYS = 366
DEFAULT_DAYS = 30
DEFAULT_COMPARE_DAYS = 14

_STATES = ("accepted", "declined", "held", "rejected", "lapsed", "judge_failed", "waiting")
_OUTCOMES = ("contributed", "closed_out", "silent")


class HealthRefused(ValueError):
    """A range or a comparison that cannot be answered, in words for the operator."""


def _day(text: str, name: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise HealthRefused(f"{name} must be a date, YYYY-MM-DD (got {text!r}).") from None


def default_range(since: str | None, until: str | None) -> tuple[str, str]:
    """The asked range, filled in: the last 30 days when nothing is named."""
    last = until or datetime.now(UTC).date().isoformat()
    first = since or (_day(last, "until") - timedelta(days=DEFAULT_DAYS - 1)).isoformat()
    return first, last


def _utc_day(stamp: str) -> str | None:
    try:
        parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (parsed if parsed.tzinfo is None else parsed.astimezone(UTC)).date().isoformat()


def _rows(record_store: RecordStore, sql: str, *params: Any) -> list[Any]:  # noqa: ANN401
    return record_store._conn.execute(sql, params).fetchall()  # noqa: SLF001


def _first_day(record_store: RecordStore, table: str, column: str = "created_at") -> str | None:
    (stamp,) = _rows(record_store, f"SELECT MIN({column}) FROM {table}")[0]  # noqa: S608
    return None if stamp is None else str(stamp)[:10]


def _state_key(state: Any) -> str | None:  # noqa: ANN401
    """The count a note's state falls in, or ``None`` for one that is only counted as sent."""
    if state.state == "held":
        return "held"
    if state.state == "judged":
        if state.disposition in ("rejected", "lapsed"):
            return state.disposition
        return "accepted" if state.accepted else "declined"
    if state.state == "judge_failed":
        return "judge_failed"
    return "waiting" if state.state == "pending" else None


def _note_counts(
    record_store: RecordStore, since: str, until: str, scope_id: str | None
) -> dict[tuple[str, str, str], Counter]:
    """``(day, scope, kind)`` to its counts, each note once by the record's own state."""
    counts: dict[tuple[str, str, str], Counter] = {}
    scopes = [r[0] for r in _rows(record_store, "SELECT DISTINCT scope_id FROM contributions")]
    for scope in scopes:
        if scope_id not in (None, scope):
            continue
        states = record_store.list_contribution_states(scope_id=scope)
        for note, state in zip(
            record_store.list_contributions(scope_id=scope), states, strict=True
        ):
            day = note.created_at[:10]
            if not since <= day <= until or state.state == "note":  # an engine note is not sent
                continue
            row = counts.setdefault((day, scope, note.proposed_classification), Counter())
            row["sent"] += 1
            key = _state_key(state)
            if key is not None:
                row[key] += 1
    return counts


def _removals(record_store: RecordStore, since: str, until: str) -> Counter:
    found: Counter = Counter()
    for table, kind in (("directive_drops", "directive"), ("context_line_drops", "context")):
        sql = f"SELECT substr(created_at, 1, 10), scope_id FROM {table}"  # noqa: S608
        for day, scope in _rows(record_store, sql):
            if since <= day <= until:
                found[(day, scope, kind)] += 1
    return found


def _session_rows(
    record_store: RecordStore, states: list[SessionState]
) -> list[tuple[str, str | None, str]]:
    """``(day, scope, outcome)`` for each kept session file, on its last activity day. Its scope
    is the one it contributed from, else the one it read most."""
    wrote = dict(
        _rows(
            record_store,
            "SELECT contributor_session_id, contributor_scope_id FROM contributions "
            "WHERE contributor_scope_id NOT IN ('operator', 'engine') ORDER BY created_at",
        )
    )
    found = []
    for state in states:
        day = _utc_day(state.updated_at or state.ended_at or state.connected_at)
        if day is None:
            continue
        scope = wrote.get(state.session_id)
        if scope is None and state.reads_by_scope:
            scope = max(state.reads_by_scope, key=lambda s: state.reads_by_scope[s].count)
        found.append((day, scope, session_outcome(state)))
    return found


def _freshness(
    fleet: FleetConfig,
    record_store: RecordStore,
    session_store: SessionStateStore,
    scope_id: str | None,
) -> list[dict[str, Any]]:
    scopes = [s for s in fleet.active_scopes() if scope_id in (None, s.id)]
    names = {s.id: s.name for s in scopes}
    today = datetime.now(UTC).date()
    rows = []
    for staleness in compute_fleet_staleness(
        list(names), record_store=record_store, session_store=session_store
    ):
        stamp = last_learned_at(staleness.scope_id, record_store=record_store)
        learned = None
        if stamp is not None:
            parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            learned = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        rows.append(
            {
                "scope_id": staleness.scope_id,
                "name": names[staleness.scope_id],
                "last_learned_at": None if learned is None else learned.isoformat(),
                "days_since": None if learned is None else (today - learned.date()).days,
                "sessions_read_since": staleness.reads_since_last_contribution,
            }
        )
    rows.sort(key=lambda r: (-r["sessions_read_since"], r["last_learned_at"] or "", r["scope_id"]))
    return rows


def health_series(
    *,
    since: str,
    until: str,
    scope_id: str | None = None,
    fleet: FleetConfig,
    record_store: RecordStore,
    session_store: SessionStateStore,
) -> dict[str, Any]:
    """The series for the UTC days *since* to *until*, both included."""
    first, last = _day(since, "since"), _day(until, "until")
    span = (last - first).days + 1
    if span < 1:
        raise HealthRefused(f"since ({since}) is after until ({until}).")
    if span > MAX_DAYS:
        raise HealthRefused(f"{span} days asked; one series covers at most {MAX_DAYS} days.")
    if scope_id is not None and fleet.get_scope(scope_id) is None:
        raise HealthRefused(f"Scope {scope_id!r} is not in the fleet.")

    sessions = _session_rows(record_store, session_store.all_states())
    versions = [
        (version, str(seen)[:10], str(still)[:10])
        for version, seen, still in _rows(
            record_store,
            "SELECT version, first_seen_at, last_seen_at FROM engine_versions "
            "ORDER BY first_seen_at, version",
        )
    ]
    drops = [
        d
        for d in (
            _first_day(record_store, "directive_drops"),
            _first_day(record_store, "context_line_drops"),
        )
        if d is not None
    ]
    coverage = {
        "record": _first_day(record_store, "contributions"),
        "judge_usage": _first_day(record_store, "judge_usage"),
        "sessions": min((day for day, _, _ in sessions), default=None),
        "removals": min(drops, default=None),
        "engine_versions": min((seen for _, seen, _ in versions), default=None),
    }

    since, until = first.isoformat(), last.isoformat()
    notes = _note_counts(record_store, since, until, scope_id)
    removed = _removals(record_store, since, until)
    prices, price_note = load_price_table()
    cursor = record_store._conn.execute(  # noqa: SLF001
        "SELECT created_at, scope_id, call_kind, model, input_tokens, output_tokens "
        "FROM judge_usage WHERE created_at >= ? AND created_at < ?",
        (since, (last + timedelta(days=1)).isoformat()),
    )
    columns = [c[0] for c in cursor.description]
    judged = _group_rows([dict(zip(columns, r, strict=True)) for r in cursor.fetchall()], prices)
    outcomes: dict[tuple[str, str | None], Counter] = {}
    for day, scope, outcome in sessions:
        if scope_id in (None, scope):
            outcomes.setdefault((day, scope), Counter())[outcome] += 1

    days = []
    for offset in range(span):
        day = (first + timedelta(days=offset)).isoformat()
        kept = {
            name: coverage[name] is not None and coverage[name] <= day
            for name in ("record", "judge_usage", "sessions", "removals")
        }
        entry: dict[str, Any] = {
            "day": day,
            "engine_versions": [v for v, seen, still in versions if seen <= day <= still],
        }
        if kept["record"] or kept["removals"]:
            keys = {k for k in notes if k[0] == day}
            keys |= {k for k in removed if k[0] == day and scope_id in (None, k[1])}
            entry["notes"] = []
            for key in sorted(keys, key=lambda k: (k[1], k[2])):
                count = notes.get(key, Counter())
                row = {"scope_id": key[1], "kind": key[2], "sent": count["sent"]}
                row.update({state: count[state] for state in _STATES})
                if kept["removals"]:
                    row["removed"] = removed[key]
                entry["notes"].append(row)
        if kept["judge_usage"]:
            entry["judge"] = [
                {
                    "scope_id": r["scope_id"],
                    "call_kind": r["call_kind"],
                    "calls": r["calls"],
                    "input_tokens": r["input_tokens"],
                    "output_tokens": r["output_tokens"],
                    "cost_usd": r["cost"],
                }
                for r in judged
                if r["day"] == day and scope_id in (None, r["scope_id"])
            ]
        if kept["sessions"]:
            entry["sessions"] = [
                {"scope_id": key[1], **{o: outcomes[key][o] for o in _OUTCOMES}}
                for key in sorted(outcomes, key=lambda k: k[1] or "")
                if key[0] == day
            ]
        missing = [name for name, is_kept in kept.items() if not is_kept]
        if missing:
            entry["not_kept"] = missing
        days.append(entry)

    return {
        "since": since,
        "until": until,
        "scope_id": scope_id,
        "timezone": "UTC",
        "coverage": coverage,
        "token_limit": configured_daily_token_cap(),
        "price_note": price_note,
        "days": days,
        "freshness": _freshness(fleet, record_store, session_store, scope_id),
    }


def with_states(series: dict[str, Any], summary_store: SummaryStore) -> dict[str, Any]:
    """*series* with each scope's freshness ``state``, by the rule ``/staleness`` uses."""
    for row in series["freshness"]:
        summary = summary_store.read(row["scope_id"])
        version = 0 if summary is None else summary.version
        row["state"] = freshness_state(version, row["sessions_read_since"])
    return series


# -- the command's text and comparisons ---------------------------------------------------------


def _totals(series: dict[str, Any]) -> dict[str, Any]:
    total: Counter = Counter()
    for day in series["days"]:
        for row in day.get("notes", []):
            total["sent"] += row["sent"]
            total["accepted"] += row["accepted"]
            total["declined"] += row["declined"]
        for row in day.get("judge", []):
            total["judge_calls"] += row["calls"]
            total["tokens"] += row["input_tokens"] + row["output_tokens"]
        for row in day.get("sessions", []):
            total.update({o: row[o] for o in _OUTCOMES})
    sent, accepted = total["sent"], total["accepted"]
    return {
        "since": series["since"],
        "until": series["until"],
        "sent": sent,
        "accepted_share": round(accepted / sent, 3) if sent else None,
        "declined_share": round(total["declined"] / sent, 3) if sent else None,
        "judge_calls": total["judge_calls"],
        "tokens_per_accepted_note": round(total["tokens"] / accepted) if accepted else None,
        "sessions": {o: total[o] for o in _OUTCOMES},
    }


def compare(
    *,
    version: str | None,
    at: str | None,
    days: int,
    scope_id: str | None,
    fleet: FleetConfig,
    record_store: RecordStore,
    session_store: SessionStateStore,
) -> dict[str, Any]:
    """The *days* before a version was first seen (or before a date) beside the *days* from it."""
    if version is not None and at is not None:
        raise HealthRefused("Give --compare-version or --compare-date, not both.")
    if days < 1 or days > MAX_DAYS:
        raise HealthRefused(f"--days must be from 1 to {MAX_DAYS}.")
    if version is not None:
        found = _rows(
            record_store, "SELECT first_seen_at FROM engine_versions WHERE version = ?", version
        )
        if not found:
            raise HealthRefused(
                f"This store never recorded version {version}. For an earlier upgrade, name its "
                "day with --compare-date YYYY-MM-DD."
            )
        at = str(found[0][0])[:10]
    pivot = _day(at or "", "--compare-date")
    report: dict[str, Any] = {"version": version, "date": pivot.isoformat(), "days": days}
    warnings = []
    for side, first in (("before", pivot - timedelta(days=days)), ("after", pivot)):
        series = health_series(
            since=first.isoformat(),
            until=(first + timedelta(days=days - 1)).isoformat(),
            scope_id=scope_id,
            fleet=fleet,
            record_store=record_store,
            session_store=session_store,
        )
        report[side] = _totals(series)
        for source in ("record", "judge_usage", "sessions"):
            begins = series["coverage"][source]
            if begins is None or begins > first.isoformat():
                since = "has no rows" if begins is None else f"begins {begins}"
                warnings.append(
                    f"The window {side} {pivot.isoformat()} is not fully covered: {source} {since}."
                )
    report["warnings"] = warnings
    return report


def format_series(series: dict[str, Any]) -> str:
    """One line per day with totals, then how long since each scope learned."""
    lines = [f"{series['since']} to {series['until']} (UTC days)"]
    for day in series["days"]:
        totals = _totals({**series, "days": [day]})
        sessions = sum(totals["sessions"].values())
        line = f"{day['day']}  sent {totals['sent']}  judge calls {totals['judge_calls']}"
        line += f"  sessions {sessions}"
        if day.get("not_kept"):
            line += f"  (not kept: {', '.join(day['not_kept'])})"
        lines.append(line)
    lines.append("")
    lines.append("Since each scope last learned:")
    for row in series["freshness"]:
        learned = "never" if row["days_since"] is None else f"{row['days_since']} days ago"
        lines.append(
            f"  {row['name']} ({row['scope_id']}): learned {learned}, "
            f"{row['sessions_read_since']} sessions read it since"
        )
    return "\n".join(lines)


def format_comparison(report: dict[str, Any]) -> str:
    around = f"version {report['version']}, first seen" if report["version"] else "the date"
    before, after = report["before"], report["after"]

    def shown(value: Any) -> str:  # noqa: ANN401
        return "-" if value is None else str(value)

    lines = [
        f"{report['days']} days before and from {around} {report['date']}",
        f"{'':28}{'before':>14}{'after':>14}",
    ]
    for key in (
        "sent",
        "accepted_share",
        "declined_share",
        "judge_calls",
        "tokens_per_accepted_note",
    ):
        lines.append(f"{key.replace('_', ' '):28}{shown(before[key]):>14}{shown(after[key]):>14}")
    for outcome in _OUTCOMES:
        name = f"sessions {outcome.replace('_', ' ')}"
        lines.append(f"{name:28}{before['sessions'][outcome]:>14}{after['sessions'][outcome]:>14}")
    return "\n".join(lines + report["warnings"])


# -- the versions seen --------------------------------------------------------------------------


def record_version(conn: sqlite3.Connection, version: str) -> None:
    """Note that *version* opened this store: once when new, then at most daily."""
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
    row = conn.execute(
        "SELECT last_seen_at FROM engine_versions WHERE version = ?", (version,)
    ).fetchone()
    if row is not None and str(row[0])[:10] >= now[:10]:
        return
    with conn:
        conn.execute(
            "INSERT INTO engine_versions (version, first_seen_at, last_seen_at) VALUES (?, ?, ?) "
            "ON CONFLICT(version) DO UPDATE SET last_seen_at = excluded.last_seen_at",
            (version, now, now),
        )
