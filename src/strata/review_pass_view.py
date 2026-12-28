"""What the Console's review pass section reads (1.27, #319). Nothing here writes.

A field the store has no record of is ``null`` with a ``<field>_note`` of ``"not recorded"``; it is
never worked out from something else.

A finding is the operator's ``review_reports`` row, the same row Needs you shows. What was done
about it is read from the acts already on record: the earliest one on any of its item ids, at or
after the report was filed, or the report's own dismissal or suppression.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from strata import list_hit, review_pass
from strata import memory_settings as _settings
from strata.fingerprints import ItemTexts
from strata.record_store import ACCEPTED_DECISIONS

NOT_RECORDED = "not recorded"
STATES = ("open", "acted", "dismissed", "suppressed")
#: Every kind a report to the operator can have.
KINDS = ("lost_rule", "stuck_item", *review_pass.JUDGE_KINDS, list_hit.KIND)


class UnknownCursor(Exception):
    """``before`` names no row of the list it pages."""


def _noted(out: dict[str, Any], field: str, value: Any) -> None:  # noqa: ANN401
    out[field] = value
    out[f"{field}_note"] = NOT_RECORDED if value is None else None


# -- passes ---------------------------------------------------------------------------------------


def _tokens(conn: Any, row: Any, unfinished: bool) -> dict[str, int] | None:  # noqa: ANN401
    """The sum of the pass's own usage rows. 0 only for a finished pass that made no call."""
    calls, sent, received = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(u.input_tokens), 0), COALESCE(SUM(u.output_tokens), 0) "
        "FROM review_pass_usage p JOIN judge_usage u ON u.id = p.usage_id WHERE p.pass_id = ?",
        (row["id"],),
    ).fetchone()
    if calls:
        return {"input": sent, "output": received}
    if row["no_judge"] is not None and not unfinished and row["judge_calls"] == 0:
        return {"input": 0, "output": 0}
    return None


def _pass(conn: Any, row: Any, stale_minutes: int) -> dict[str, Any]:  # noqa: ANN401
    """One ``review_passes`` row as the API gives it."""
    running, error, early = False, row["error"], row["stopped_early"]
    if row["finished_at"] is None:
        why = review_pass.stale_why(row["started_at"], row["pid"], datetime.now(UTC), stale_minutes)
        running = why is None
        if why:  # the next claim records this; say it now
            error, early = why, 1
    # ended by the lock or never started: its row holds only the defaults it was claimed with
    gave_up = (error or "").startswith(("stale lock recovered", "could not start:"))
    if early is None and gave_up:
        early = 1
    unfinished = running or gave_up
    out: dict[str, Any] = {
        "id": row["id"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "running": running,
        "trigger": row["trigger"],
        "error": error,
    }
    if row["trigger"] == "counter":
        _noted(out, "at_decision", row["at_decision"])
    else:
        out["at_decision"], out["at_decision_note"] = None, None
    _noted(out, "no_judge", None if row["no_judge"] is None else bool(row["no_judge"]))
    _noted(out, "stopped_early", False if running else None if early is None else bool(early))

    reasons = None
    if row["skip_reasons_json"] is not None:
        reasons = json.loads(row["skip_reasons_json"])
    scopes, coverage = None, None
    if not unfinished:
        skipped = set(json.loads(row["skipped"]))
        scopes = []
        for scope_id in json.loads(row["scopes"]):
            scope = {"scope_id": scope_id, "skipped": scope_id in skipped}
            _noted(scope, "skip_reason", None if reasons is None else reasons.get(scope_id))
            scopes.append(scope)
        covered = sum(
            1
            for s in scopes
            # a scope with no reason on a new row is one the pass never got to
            if not s["skipped"] and (reasons is None or s["scope_id"] in reasons)
        )
        coverage = {"covered": covered, "total": len(scopes)}
    out["scopes"] = scopes
    out["coverage"] = coverage
    out["judge_calls"] = None if unfinished else row["judge_calls"]
    out["findings"] = None if unfinished else row["findings"]
    out["not_raised_again"] = (
        None
        if unfinished
        else conn.execute(
            "SELECT COUNT(*) FROM review_reports WHERE pass_id = ? "
            "AND recipient_scope = 'operator' AND state = 'suppressed'",
            (row["id"],),
        ).fetchone()[0]
    )
    _noted(out, "tokens", _tokens(conn, row, unfinished))
    return out


def _stale_minutes(config_path: Path | None) -> int:
    return _settings.read(config_path, _settings.REVIEW_PASS_LOCK_STALE_MINUTES)


def passes(
    store: Any,  # noqa: ANN401 — a RecordStore
    *,
    limit: int,
    before: str | None = None,
    config_path: Path | None = None,
) -> dict[str, Any]:
    """Passes newest first: ``limit`` of those older than *before*, and the id to ask for more
    with (``null`` at the end)."""
    conn = store._conn  # noqa: SLF001
    older, args = "", []
    if before is not None:
        found = conn.execute("SELECT rowid FROM review_passes WHERE id = ?", (before,)).fetchone()
        if found is None:
            raise UnknownCursor(before)
        older, args = "WHERE rowid < ?", [found[0]]
    rows = conn.execute(
        f"SELECT * FROM review_passes {older} ORDER BY rowid DESC LIMIT ?",  # noqa: S608
        (*args, limit + 1),
    ).fetchall()
    stale = _stale_minutes(config_path)
    shown = [_pass(conn, row, stale) for row in rows[:limit]]
    return {
        "passes": shown,
        "next_before": shown[-1]["id"] if len(rows) > limit else None,
        "total": conn.execute("SELECT COUNT(*) FROM review_passes").fetchone()[0],
    }


def status(store: Any, *, config_path: Path | None = None) -> dict[str, Any]:  # noqa: ANN401
    info = review_pass.status(store, config_path=config_path)
    last = passes(store, limit=2, config_path=config_path)["passes"]
    running = next((p for p in last if p["running"]), None)
    return {
        "enabled": info["enabled"],
        "every": info["every"],
        "max_judge_calls": info["max_judge_calls"],
        "alert_review_findings": _settings.read(config_path, _settings.ALERT_REVIEW_FINDINGS),
        "judgments": info["judgments"],
        "next_pass_at_decision": info["next_trigger_at_judgment"] if info["enabled"] else None,
        "running": running and {"id": running["id"], "started_at": running["started_at"]},
        "last_pass": next((p for p in last if not p["running"]), None),
    }


# -- findings -------------------------------------------------------------------------------------

#: Each recorded act on an item: ``item_id, at, kind``. Only acts that carry their own time.
_ACTS = f"""
SELECT directive_id AS item_id, created_at AS at, 'retire' AS kind FROM retirements
UNION ALL SELECT directive_id, restored_at, 'restore' FROM retirements
    WHERE restored_at IS NOT NULL
UNION ALL SELECT retires, created_at, 'retire' FROM operator_acts WHERE retires IS NOT NULL
UNION ALL SELECT supersedes, created_at, 'replace' FROM operator_acts WHERE supersedes IS NOT NULL
UNION ALL SELECT COALESCE(a.withdraws, a.restores), a.created_at, a.act
    FROM publication_acts a LEFT JOIN publication_judgments j ON j.act_id = a.id
    WHERE a.act IN ('withdraw', 'restore') AND (j.decision = 'accept'
        OR (j.id IS NULL AND (a."trigger" IS NOT NULL OR a.proposer_scope_id = 'operator')))
UNION ALL SELECT item_id, created_at, action FROM review_acts
UNION ALL SELECT directive_id, created_at, action FROM review_acts WHERE directive_id IS NOT NULL
UNION ALL SELECT e.value, s.settled_at, 'settle'
    FROM attention_settled s, json_each(s.item_ids_json) e
UNION ALL SELECT e.value, a.created_at, 'rejudge'
    FROM attention_acts a, json_each(a.ids_json) e WHERE a.action = 'rejudge'
UNION ALL SELECT contribution_id, dismissed_at, 'dismiss_note' FROM note_dismissals
UNION ALL SELECT id, resolved_at, 'pending_' || state FROM pending_notices
    WHERE state != 'open' AND resolved_at IS NOT NULL
UNION ALL SELECT x.superseded_id, j.created_at, 'replace'
    FROM (SELECT supersedes AS superseded_id, id FROM contributions WHERE supersedes IS NOT NULL
          UNION SELECT superseded_id, contribution_id FROM contribution_supersedes) x
    JOIN judgments j ON j.contribution_id = x.id
    WHERE j.decision IN ({", ".join(f"'{d}'" for d in ACCEPTED_DECISIONS)})
      AND (j.disposition IS NULL OR j.disposition = 'approved')
"""  # noqa: S608 — constants only


def _when(value: str) -> str:
    """Any stored stamp as ``YYYY-MM-DD HH:MM:SS`` in UTC, so two compare as times."""
    moment = datetime.fromisoformat(value)
    moment = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")


def findings(
    store: Any,  # noqa: ANN401
    texts: ItemTexts,
    *,
    pass_id: str | None = None,
) -> list[dict[str, Any]]:
    """Every finding (of one pass, with *pass_id*), newest first, with its state."""
    conn = store._conn  # noqa: SLF001
    acts: dict[str, list[tuple[str, str]]] = {}
    for item_id, at, kind in conn.execute(_ACTS):
        acts.setdefault(item_id, []).append((_when(at), kind))
    rows = conn.execute(
        "SELECT * FROM review_reports WHERE recipient_scope = 'operator' ORDER BY rowid DESC"
    ).fetchall()
    # a dismissal of the same finding filed by another pass: Needs you counts it as settled
    dismissals: dict[str, list[str]] = {}
    for row in rows:
        if row["state"] == "dismissed" and row["dismissed_at"]:
            mark = review_pass.report_fingerprint(row, texts)
            dismissals.setdefault(mark, []).append(_when(row["dismissed_at"]))

    out = []
    for row in rows:
        if pass_id is not None and row["pass_id"] != pass_id:
            continue
        ids = json.loads(row["item_ids_json"] or "[]")
        filed = _when(row["created_at"])
        if row["state"] == "suppressed":
            done = (filed, "suppress")
        else:
            # ties go to the act on the item: retiring from Needs you also dismisses the report
            found = [(at, 0, kind) for i in ids for at, kind in acts.get(i, ()) if at >= filed]
            if row["state"] == "dismissed" and row["dismissed_at"]:
                found.append((_when(row["dismissed_at"]), 1, "dismiss"))
            elif row["state"] == "open" and dismissals:
                mark = review_pass.report_fingerprint(row, texts)
                found += [(at, 1, "dismiss") for at in dismissals.get(mark, ()) if at >= filed]
            done = min(found)[::2] if found else None
        if done is None:
            state = "dismissed" if row["state"] == "dismissed" else "open"
        else:
            state = {"suppress": "suppressed", "dismiss": "dismissed"}.get(done[1], "acted")
        held = texts.of(ids)
        if row["payload_json"]:  # a clash keeps the texts it was filed with
            payload = json.loads(row["payload_json"])
            for rule in [*payload.get("rules", []), *payload.get("ancestor", [])]:
                held.setdefault(rule["id"], rule["text"])
        finding = {
            "id": row["id"],
            "pass_id": None if row["pass_id"] == "list_hit" else row["pass_id"],
            "kind": row["kind"],
            "scope_id": row["finding_scope"],
            "created_at": row["created_at"],
            "reason": row["reason"],
            "items": [{"id": i, "text": held.get(i)} for i in ids],
            "state": state,
            "dismissed_reason": row["dismissed_reason"],
        }
        _noted(finding, "acted_on", done and {"at": done[0], "kind": done[1]})
        out.append(finding)
    return out


def findings_page(
    store: Any,  # noqa: ANN401
    texts: ItemTexts,
    *,
    state: str | None,
    kind: str | None,
    pass_id: str | None,
    limit: int,
    before: str | None,
) -> dict[str, Any]:
    """A page of the findings in *state* (``None`` or ``all``: open, acted on and dismissed) and of
    *kind* (``None`` or ``all``: any). ``counts`` has each state's number and ``kind_counts`` each
    kind's: both under the pass filter, and each under the OTHER filter, not its own."""
    every = findings(store, texts, pass_id=pass_id)
    wanted = STATES[:3] if state in (None, "all") else (state,)
    of_kind = [f for f in every if kind in (None, "all", f["kind"])]
    counts = {s: sum(1 for f in of_kind if f["state"] == s) for s in STATES}
    counts["all"] = sum(counts[s] for s in STATES if s != "suppressed")
    in_state = [f["kind"] for f in every if f["state"] in wanted]
    kind_counts = {k: in_state.count(k) for k in KINDS}
    kind_counts["all"] = len(in_state)
    if before is not None:
        # by position in the whole list: the cursor's own state may have changed since
        at = next((n for n, f in enumerate(every) if f["id"] == before), None)
        if at is None:
            raise UnknownCursor(before)
        of_kind = [f for f in every[at + 1 :] if kind in (None, "all", f["kind"])]
    matching = [f for f in of_kind if f["state"] in wanted]
    shown = matching[:limit]
    return {
        "findings": shown,
        "counts": counts,
        "kind_counts": kind_counts,
        "next_before": shown[-1]["id"] if len(matching) > limit else None,
    }
