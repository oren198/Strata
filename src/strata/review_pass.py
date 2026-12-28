"""The review pass (1.24.0 slice 6, ADR 0020 D3, D5): "dreaming" that flags and never deletes.

``strata review-pass`` audits the store and REPORTS. It never retires, supersedes or rewrites
anything and writes no directive and no summary: a finding is filed through the existing acts only
(a ``judge_proposal`` candidate on the directive, which the owning scope sees in its pending list),
plus a ``review_reports`` row for every report, so what crossed a boundary is auditable.

1. SQL checks, no model: lost rules, stuck items, passed end dates.
2. One judge call per scope (``submit_review_findings``), read UNLOCKED: contradictions inside the
   scope's binding perspective (and with its siblings' rules), stale attributions, stale directives.

Who is told: the operator gets everything; a scope gets findings about its own memory; a clash
between two siblings goes to their CLOSEST COMMON PARENT as a report holding exactly the two rules,
the shared ancestor rule(s) and the publications each side relied on, never as a contribution.

A finding the operator dismissed is not raised again while every text it is about is unchanged
(#268): the pass files it as ``suppressed``, which is recorded and counted, never shown as open.

It runs on a counter (every ``every`` completed judgments, OFF by default), as a detached
subprocess after the judgment that triggered it, or on demand.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from strata import alerts as _alerts
from strata import judge_usage as _usage
from strata import memory_settings as _settings
from strata import metrics as _metrics
from strata.fingerprints import ItemTexts, fingerprint
from strata.perspective import ancestor_directives
from strata.publication import read_publication
from strata.single_line import collapse

_logger = logging.getLogger(__name__)

REVIEW_TOOL_NAME = "submit_review_findings"
SWITCH_KEY = "[review_pass] enabled"
JUDGE_KINDS = ("contradiction", "stale_attribution", "expiry_passed", "stale_directive")
_STAMP = "%Y-%m-%d %H:%M:%S"
#: Context notes shown to the judge for the stale-directive check (newest first).
_NOTE_LIMIT = 30
_NOTE_CHARS = 400

REVIEW_SYSTEM_PROMPT = """\
You audit ONE scope's memory. You are given the scope's rules (its own directives), the rules it \
inherits from its ancestors, the rules of its sibling scopes, the publications it may rely on, and \
its recent admitted context notes. Report ONLY real problems, each with the ids involved. Report \
nothing when the memory is consistent: an empty list is the usual answer.

Kinds:
- contradiction: two rules that bind the same reader and cannot both be followed. A rule of this \
scope against an inherited rule, two of its own rules, or two SIBLING rules that apply the same \
inherited rule and disagree about what it requires (list both sibling rules and that inherited \
rule). Siblings may differ on matters they do not share: that is not a contradiction.
- stale_attribution: a rule that cites a publication or an ancestor rule that is no longer shown \
here, or that has changed since the rule was written.
- stale_directive: a rule that NEWER admitted context notes or publications contradict or make \
obsolete. List the rule id first, then the newer item ids.
- expiry_passed: a rule that states its own end date, which has passed.

Use ONLY ids that appear above, exactly as written. Give one short line of reason per finding. \
You flag; you never decide, retire or rewrite.
"""

REVIEW_TOOL = {
    "name": REVIEW_TOOL_NAME,
    "description": "Submit the problems found in this scope's memory (an empty list if none).",
    "input_schema": {
        "type": "object",
        "properties": {
            "findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "kind": {"type": "string", "enum": list(JUDGE_KINDS)},
                        "item_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "The ids involved, exactly as shown.",
                        },
                        "reason": {"type": "string", "description": "One line."},
                    },
                    "required": ["kind", "item_ids", "reason"],
                },
            }
        },
        "required": ["findings"],
    },
}


def _now() -> datetime:
    return datetime.now(UTC)


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(_STAMP)


def _cfg(config_path: Path | None) -> Path | None:
    return config_path if config_path is not None else _settings.project_config_path()


# -- the pass registry and its lock -------------------------------------------------------------


def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def stale_why(started_at: str, pid: int | None, now: datetime, stale_minutes: int) -> str | None:
    """Why a running pass is no longer running: its process is gone, or it is older than the stale
    limit. ``None`` while it runs."""
    started = datetime.strptime(started_at[:19], _STAMP).replace(tzinfo=UTC)
    dead = pid is not None and not _pid_alive(pid)
    if not dead and now - started <= timedelta(minutes=stale_minutes):
        return None
    return "stale lock recovered" + (" (process gone)" if dead else "")


def _recover_stale(conn: sqlite3.Connection, now: datetime, stale_minutes: int) -> None:
    """End a running pass whose process is gone, or that has run longer than the stale limit."""
    for row in conn.execute(
        "SELECT id, started_at, pid FROM review_passes WHERE finished_at IS NULL"
    ).fetchall():
        why = stale_why(row[1], row[2], now, stale_minutes)
        if why:
            with conn:
                conn.execute(
                    "UPDATE review_passes SET finished_at = ?, error = ?, stopped_early = 1 "
                    "WHERE id = ?",
                    (_stamp(now), why, row[0]),
                )


def claim_pass(
    store: Any,  # noqa: ANN401 — a RecordStore
    *,
    trigger: str,
    now: datetime | None = None,
    pid: int | None = None,
    milestone: int | None = None,
    at_decision: int | None = None,
    config_path: Path | None = None,
) -> str | None:
    """Take the store-wide ``review_pass`` lock by inserting the running row. ``None`` when a pass
    is already running (a stale one is recovered first)."""
    conn = store._conn  # noqa: SLF001
    now = now or _now()
    stale = _settings.read(_cfg(config_path), _settings.REVIEW_PASS_LOCK_STALE_MINUTES)
    _recover_stale(conn, now, stale)
    pass_id = f"rp_{uuid.uuid4().hex[:12]}"
    try:
        with conn:
            conn.execute(
                "INSERT INTO review_passes (id, started_at, trigger, pid, milestone, at_decision) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    pass_id,
                    _stamp(now),
                    trigger,
                    pid if pid is not None else os.getpid(),
                    milestone,
                    at_decision,
                ),
            )
    except sqlite3.IntegrityError:
        return None
    return pass_id


def finish_pass(
    store: Any,  # noqa: ANN401
    pass_id: str,
    *,
    judge_calls: int = 0,
    findings: int = 0,
    skipped: list[str] | None = None,
    scopes: list[str] | None = None,
    error: str | None = None,
    skip_reasons: dict[str, str] | None = None,
    stopped_early: bool = False,
    now: datetime | None = None,
) -> None:
    with store._conn:  # noqa: SLF001
        store._conn.execute(  # noqa: SLF001
            "UPDATE review_passes SET finished_at = ?, judge_calls = ?, findings = ?, "
            "skipped = ?, scopes = COALESCE(?, scopes), error = ?, skip_reasons_json = ?, "
            "stopped_early = ? WHERE id = ?",
            (
                _stamp(now or _now()),
                judge_calls,
                findings,
                json.dumps(skipped or []),
                json.dumps(scopes) if scopes is not None else None,
                error,
                json.dumps(skip_reasons) if skip_reasons is not None else None,
                int(stopped_early),
                pass_id,
            ),
        )


# -- the counter trigger ------------------------------------------------------------------------


def spawn_detached(
    pass_id: str,
    *,
    trigger: str = "counter",
    no_judge: bool = False,
) -> None:
    """Start ``strata review-pass`` for the already-claimed *pass_id* as a detached process (its own
    session, no shell, no inherited stdin or output)."""
    subprocess.Popen(  # noqa: S603 — a fixed argv list; nothing from the store is in it
        [
            sys.executable,
            "-m",
            "strata",
            "review-pass",
            "--trigger",
            trigger,
            "--pass-id",
            pass_id,
            "--json",
            *(["--no-judge"] if no_judge else []),
        ],  # fmt: skip
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        shell=False,
        start_new_session=True,
        close_fds=True,
    )


def _enable_milestone(conn: sqlite3.Connection, every: int) -> int:
    """The milestone already passed when the operator last ENABLED the pass: judgments recorded at
    or before that act, divided by *every*. Enabling starts no catch-up: only a milestone above
    this one (and above the last pass's) triggers. 0 when the pass was never enabled by an act."""
    act = conn.execute(
        "SELECT created_at FROM review_pass_acts WHERE action = 'enable' "
        "ORDER BY created_at DESC, rowid DESC LIMIT 1"
    ).fetchone()
    if act is None:
        return 0
    return (
        conn.execute(
            "SELECT COUNT(*) FROM judgments WHERE datetime(created_at) <= datetime(?)", (act[0],)
        ).fetchone()[0]
        // every
    )


def maybe_trigger(
    store: Any,  # noqa: ANN401
    *,
    config_path: Path | None = None,
    now: datetime | None = None,
) -> None:
    """Called AFTER a judgment is recorded and its answer is ready, never inside one: when the pass
    is enabled and the completed-judgment count has reached the next multiple of ``every``, claim
    the lock and start one detached pass. A trigger while a pass runs is skipped and counted. Never
    raises into the caller."""
    try:
        cfg = _cfg(config_path)
        if not _settings.read(cfg, _settings.REVIEW_PASS_ENABLED):
            return
        every = _settings.read(cfg, _settings.REVIEW_PASS_EVERY)
        conn = store._conn  # noqa: SLF001
        milestone = conn.execute("SELECT COUNT(*) FROM judgments").fetchone()[0] // every
        done = conn.execute("SELECT COALESCE(MAX(milestone), 0) FROM review_passes").fetchone()[0]
        done = max(done, _enable_milestone(conn, every))
        if milestone < 1 or milestone <= done:
            return
        pass_id = claim_pass(
            store,
            trigger="counter",
            milestone=milestone,
            at_decision=milestone * every,
            now=now,
            config_path=cfg,
        )
        if pass_id is None:
            store.record_metric_events(
                [_metrics.MetricEvent(_metrics.KIND_REVIEW_PASS_TRIGGER_SKIPPED, value=1)],
                retention_days=3650,
            )
            return
        try:
            spawn_detached(pass_id)
        except Exception as exc:  # noqa: BLE001
            finish_pass(
                store,
                pass_id,
                error=f"could not start: {type(exc).__name__}: {exc}",
                stopped_early=True,
            )
            _logger.warning("review pass: could not start", exc_info=True)
    except Exception:  # noqa: BLE001 — a pass never changes the work it rides on
        _logger.warning("review pass: the trigger could not be evaluated", exc_info=True)


# -- the operator switch ------------------------------------------------------------------------

_HEADER = re.compile(r"^\s*\[review_pass\]\s*(#.*)?$")
_ANY_HEADER = re.compile(r"^\s*\[")


def _edit_section(text: str, updates: dict[str, str]) -> str:
    """Set the keys of the ``[review_pass]`` section, touching no other byte of *text*."""
    lines = text.splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if _HEADER.match(line.rstrip("\r\n"))), None)
    if start is None:
        body = "".join(f"{k} = {v}\n" for k, v in updates.items())
        sep = "" if not text or text.endswith("\n\n") else ("\n" if text.endswith("\n") else "\n\n")
        return f"{text}{sep}[review_pass]\n{body}"
    end = next((i for i in range(start + 1, len(lines)) if _ANY_HEADER.match(lines[i])), len(lines))
    pending = dict(updates)
    for i in range(start + 1, end):
        for key in list(pending):
            found = re.match(
                rf"^(\s*{re.escape(key)}\s*=\s*)([^#\r\n]*?)(\s*(?:#.*)?)(\r?\n?)$", lines[i]
            )
            if found:
                lines[i] = f"{found.group(1)}{pending.pop(key)}{found.group(3)}{found.group(4)}"
    if pending:
        added = "".join(f"{k} = {v}\n" for k, v in pending.items())
        lines.insert(start + 1, added)
    return "".join(lines)


def set_switch(
    config_path: Path,
    *,
    enabled: bool,
    every: int | None = None,
) -> None:
    """Edit ONLY the ``[review_pass]`` section of *config_path* (created if missing): an atomic
    write that leaves the rest of the file byte-identical."""
    updates = {"enabled": "true" if enabled else "false"}
    if every is not None:
        updates["every"] = str(every)
    text = config_path.read_text(encoding="utf-8") if config_path.exists() else ""
    new = _edit_section(text, updates)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = config_path.with_name(f".{config_path.name}.{os.getpid()}.tmp")
    tmp.write_text(new, encoding="utf-8")
    if config_path.exists():
        tmp.chmod(config_path.stat().st_mode & 0o777)
    os.replace(tmp, config_path)


def record_act(store: Any, action: str, every: int | None) -> None:  # noqa: ANN401
    """The operator's enable or disable, append-only."""
    with store._conn:  # noqa: SLF001
        store._conn.execute(  # noqa: SLF001
            "INSERT INTO review_pass_acts (id, action, every) VALUES (?, ?, ?)",
            (f"ra_{uuid.uuid4().hex[:12]}", action, every),
        )


def switch_is_on(config_path: Path | None = None) -> bool:
    """Whether the counter is enabled now."""
    return bool(_settings.read(_cfg(config_path), _settings.REVIEW_PASS_ENABLED))


def record_switch_write(store: Any, *, was_on: bool) -> None:  # noqa: ANN401
    """The operator's act after a settings write (``config set``/``unset``, the Console) of
    ``[review_pass] enabled`` (#319), only when it changed the switch: setting it on while it is on
    records nothing, so a pass that is due is not put off."""
    on = switch_is_on()
    if on != was_on:
        record_act(store, "enable" if on else "disable", None)


def status(store: Any, *, config_path: Path | None = None) -> dict[str, Any]:  # noqa: ANN401
    cfg = _cfg(config_path)
    conn = store._conn  # noqa: SLF001
    every = _settings.read(cfg, _settings.REVIEW_PASS_EVERY)
    judgments = conn.execute("SELECT COUNT(*) FROM judgments").fetchone()[0]
    done = conn.execute("SELECT COALESCE(MAX(milestone), 0) FROM review_passes").fetchone()[0]
    done = max(done, _enable_milestone(conn, every))
    running = conn.execute(
        "SELECT id, started_at, pid FROM review_passes WHERE finished_at IS NULL"
    ).fetchone()
    last = conn.execute(
        "SELECT id, started_at, finished_at, trigger, judge_calls, findings, error "
        "FROM review_passes WHERE finished_at IS NOT NULL ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
    suppressed = dict(
        conn.execute(
            "SELECT pass_id, COUNT(*) FROM review_reports WHERE recipient_scope = 'operator' "
            "AND state = 'suppressed' GROUP BY pass_id"
        ).fetchall()
    )
    return {
        "enabled": _settings.read(cfg, _settings.REVIEW_PASS_ENABLED),
        "every": every,
        "max_judge_calls": _settings.read(cfg, _settings.REVIEW_PASS_MAX_JUDGE_CALLS),
        "judgments": judgments,
        "next_trigger_at_judgment": (max(judgments // every, done) + 1) * every,
        "running": dict(zip(("id", "started_at", "pid"), running, strict=True))
        if running
        else None,
        "last_pass": {**dict(last), "suppressed": suppressed.get(last["id"], 0)} if last else None,
        "suppressed": sum(suppressed.values()),
    }


# -- the SQL checks (no model) ------------------------------------------------------------------


#: Seconds before the one retry of a review call that hit a 429 or a 5xx.
_RETRY_BACKOFF_S = 2.0


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _transient(exc: BaseException) -> bool:
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    return isinstance(status, int) and (status == 429 or status >= 500)


def _review_call(judge: Any, scope_id: str, message: str) -> Any:  # noqa: ANN401
    """One review call, retried ONCE after a short backoff on a 429 or a 5xx."""
    try:
        return judge.review(scope_id=scope_id, user_message=message)
    except Exception as exc:  # noqa: BLE001
        if not _transient(exc):
            raise
        _logger.warning("review pass: the call for %s hit %s; retrying once", scope_id, exc)
        _sleep(_RETRY_BACKOFF_S)
        return judge.review(scope_id=scope_id, user_message=message)


def _directives(summary_store: Any, scope_id: str) -> list[Any]:  # noqa: ANN401
    """A scope's directives; a scope with no summary on disk yet has none."""
    summary = summary_store.read(scope_id)
    return list(summary.directives) if summary is not None else []


def _finding(kind: str, scope_id: str | None, item_ids: list[str], reason: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "scope_id": scope_id,
        "item_ids": item_ids,
        "reason": reason,
        "route": {"operator": True, "scope": scope_id, "parent": None},
    }


def lost_rules(store: Any, fleet: Any, summary_store: Any) -> list[dict[str, Any]]:  # noqa: ANN401
    """Every admitted directive is in its scope's summary, or has a retirement, supersede, lapse or
    restore row (or never took effect: held, or an admit that stored nothing). A finding whose
    directives left with an ``unexplained`` directive_drops row names those rows under
    ``unexplained_drop_ids`` (1.25 B3)."""
    conn = store._conn  # noqa: SLF001
    out = []
    rows = conn.execute(
        "SELECT c.id, c.scope_id, c.subject, c.content FROM contributions c "
        "JOIN judgments j ON j.contribution_id = c.id "
        "WHERE j.decision = 'accept_as_directive' "
        "AND (j.disposition IS NULL OR j.disposition = 'approved') "
        "AND NOT EXISTS (SELECT 1 FROM retirements r WHERE r.directive_id = c.id) "
        "AND NOT EXISTS (SELECT 1 FROM contributions s WHERE s.supersedes = c.id) "
        "AND NOT EXISTS (SELECT 1 FROM contribution_supersedes x WHERE x.superseded_id = c.id) "
        "AND NOT EXISTS (SELECT 1 FROM pending_notices p WHERE p.contribution_id = c.id "
        "                AND p.kind = 'not_stored') "
        "ORDER BY c.rowid"
    ).fetchall()
    present: dict[str, set[str]] = {}
    groups: dict[tuple[str, str | None, str], list[str]] = {}
    for contribution_id, scope_id, subject, content in rows:
        if fleet.get_scope(scope_id) is None:
            continue
        if scope_id not in present:
            present[scope_id] = {d.id for d in _directives(summary_store, scope_id)}
        if contribution_id not in present[scope_id]:
            key = (scope_id, subject, " ".join(content.lower().split()))
            groups.setdefault(key, []).append(contribution_id)
    for (scope_id, _subject, _text), ids in groups.items():
        reason = (
            "admitted by the record, but in no summary and with no retirement, "
            "supersede, lapse or restore row"
        )
        finding = _finding("lost_rule", scope_id, ids, reason)
        finding["count"] = len(ids)
        # 1.25 B3: the write that lost it left an unexplained directive_drops row; name it
        unexplained = _unexplained_drop_ids(conn, scope_id, ids)
        if unexplained:
            finding["unexplained_drop_ids"] = unexplained
        if len(ids) > 1:
            finding["reason"] = f"{reason} ({len(ids)} identical rows)"
        out.append(finding)
    return out


def _unexplained_drop_ids(conn: Any, scope_id: str, directive_ids: list[str]) -> list[str]:  # noqa: ANN401
    """The newest ``unexplained`` directive_drops row id of each of *directive_ids* that has one
    in *scope_id* (migration 0042), in the order of *directive_ids*."""
    out = []
    for directive_id in directive_ids:
        row = conn.execute(
            "SELECT id FROM directive_drops WHERE scope_id = ? AND directive_id = ? "
            "AND path = 'unexplained' ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (scope_id, directive_id),
        ).fetchone()
        if row is not None:
            out.append(row[0])
    return out


def stuck_items(
    store: Any,  # noqa: ANN401
    now: datetime,
    config_path: Path | None,
) -> list[dict[str, Any]]:
    conn = store._conn  # noqa: SLF001
    cfg = _cfg(config_path)
    days = _settings.read(cfg, _settings.REGISTRY["pending_escalate_days"])
    minutes = _settings.read(cfg, _settings.REVIEW_PASS_STUCK_AFTER_MINUTES)
    out = []
    from strata.health import fleet_scope_ids  # noqa: PLC0415
    from strata.record_store import judge_queue  # noqa: PLC0415

    stuck_before = _stamp(now - timedelta(minutes=minutes))
    for row in judge_queue(conn, scope_ids=fleet_scope_ids()):
        if row["error_class"] is not None or row["created_at"] > stuck_before:
            continue  # it has an attempt (a failure, not a stuck row), or it is not old enough
        out.append(
            _finding(
                "stuck_item",
                row["scope_id"],
                [row["id"]],
                f"contribution waiting with no attempt since {row['created_at']}",
            )
        )
    cutoff = _stamp(now - timedelta(days=days))
    for hid, scope_id, created in conn.execute(
        "SELECT id, scope_id, created_at FROM held_condenses WHERE disposition = 'held' "
        "AND created_at <= ? ORDER BY rowid",
        (cutoff,),
    ).fetchall():
        out.append(
            _finding("stuck_item", scope_id, [hid], f"held condense waiting since {created}")
        )
    for nid, scope_id, created in conn.execute(
        "SELECT id, scope_id, created_at FROM pending_notices WHERE state = 'open' "
        "AND created_at <= ? ORDER BY rowid",
        (cutoff,),
    ).fetchall():
        out.append(_finding("stuck_item", scope_id, [nid], f"pending item open since {created}"))
    return out


def passed_expiries(fleet: Any, summary_store: Any, now: datetime) -> list[dict[str, Any]]:  # noqa: ANN401
    """Any ``until`` end date that has passed and whose rule still stands (an author's date normally
    lapses by mechanism first; this catches the one the sweep has not yet processed)."""
    out = []
    today = now.astimezone(UTC).date()
    for scope in fleet.scopes:
        for d in _directives(summary_store, scope.id):
            end = d.end_condition
            if end is None or end.kind != "date" or not end.until:
                continue
            try:
                over = date.fromisoformat(end.until) < today
            except ValueError:
                continue
            if over:
                out.append(
                    _finding(
                        "expiry_passed",
                        scope.id,
                        [d.id],
                        f"the end date {end.until} has passed; the rule still binds",
                    )
                )
    return out


# -- the judge check ----------------------------------------------------------------------------


def _siblings(fleet: Any, scope_id: str) -> list[str]:  # noqa: ANN401
    parent = fleet.inter_stratum_parent(scope_id)
    if parent is None:
        return []
    return [
        s.id
        for s in fleet.scopes
        if s.id != scope_id
        and (p := fleet.inter_stratum_parent(s.id)) is not None
        and p.id == parent.id
    ]


def _directive_line(d: Any) -> str:  # noqa: ANN401
    ends = ""
    if d.end_condition is not None:
        end = d.end_condition
        ends = f" [ends {'until ' + str(end.until) if end.kind == 'date' else end.condition}]"
    return f"- [{d.id}] {collapse(d.content)}{ends} (issued {d.created_at[:10]})"


def _scope_view(
    scope_id: str,
    fleet: Any,  # noqa: ANN401
    store: Any,  # noqa: ANN401
    summary_store: Any,  # noqa: ANN401
) -> tuple[str, dict[str, dict[str, Any]]]:
    """The judge's input for one scope, and the id universe it may cite. Read unlocked."""
    scope = fleet.get_scope(scope_id)
    universe: dict[str, dict[str, Any]] = {}
    parts = [
        f"SCOPE: {scope.name} (id={scope_id})",
        "Audit this scope's memory. Report only real problems, by id.",
        "",
        "OWN DIRECTIVES:",
    ]
    own = _directives(summary_store, scope_id)
    parts += [_directive_line(d) for d in own] or ["- (none)"]
    for d in own:
        universe[d.id] = {"kind": "directive", "scope": scope_id, "text": d.content, "rel": "own"}
    for anc_id, directives in ancestor_directives(
        scope_id, fleet=fleet, summary_store=summary_store
    ):
        parts += ["", f"ANCESTOR DIRECTIVES (scope {anc_id}):"]
        parts += [_directive_line(d) for d in directives] or ["- (none)"]
        for d in directives:
            universe[d.id] = {
                "kind": "directive", "scope": anc_id, "text": d.content, "rel": "ancestor",
            }  # fmt: skip
    for sib in _siblings(fleet, scope_id):
        rules = _directives(summary_store, sib)
        parts += ["", f"SIBLING SCOPE RULES (scope {sib}; rules only):"]
        parts += [_directive_line(d) for d in rules] or ["- (none)"]
        for d in rules:
            universe[d.id] = {
                "kind": "directive",
                "scope": sib,
                "text": d.content,
                "rel": "sibling",
            }
    pubs = [
        scope_id,
        *[a for a, _d in ancestor_directives(scope_id, fleet=fleet, summary_store=summary_store)],
    ]
    shown = False
    for pub_scope in pubs:
        for item in read_publication(pub_scope, summaries_dir=summary_store.summaries_dir):
            if not shown:
                parts += ["", "PUBLICATIONS:"]
                shown = True
            parts.append(f"- [{item.id}] ({pub_scope}) {collapse(item.content)}")
            universe[item.id] = {
                "kind": "publication", "scope": pub_scope, "text": item.content, "rel": "pub",
            }  # fmt: skip
    notes = store._conn.execute(  # noqa: SLF001
        "SELECT c.id, c.content, c.created_at FROM contributions c JOIN judgments j "
        "ON j.contribution_id = c.id WHERE c.scope_id = ? AND j.decision = 'accept_as_context' "
        "ORDER BY c.created_at DESC, c.rowid DESC LIMIT ?",
        (scope_id, _NOTE_LIMIT),
    ).fetchall()
    if notes:
        parts += ["", "RECENT ADMITTED CONTEXT NOTES (newest first):"]
        for nid, content, created in notes:
            parts.append(f"- [{nid}] ({created[:10]}) {collapse(content)[:_NOTE_CHARS]}")
            universe[nid] = {"kind": "note", "scope": scope_id, "text": content, "rel": "note"}
    return "\n".join(parts), universe


def _clean(
    raw: Any,  # noqa: ANN401
    universe: dict[str, dict[str, Any]],
    scope_id: str,
) -> list[dict[str, Any]]:
    """The judge's findings with unknown kinds and unknown ids dropped (a warning each)."""
    out = []
    for entry in (raw or {}).get("findings") or []:
        if not isinstance(entry, dict):
            continue
        kind = entry.get("kind")
        if kind not in JUDGE_KINDS:
            _logger.warning(
                "review pass (%s): dropped a finding of unknown kind %r", scope_id, kind
            )
            continue
        ids = []
        for item_id in entry.get("item_ids") or []:
            if isinstance(item_id, str) and item_id in universe and item_id not in ids:
                ids.append(item_id)
            else:
                _logger.warning("review pass (%s): dropped unknown item id %r", scope_id, item_id)
        if not ids:
            _logger.warning(
                "review pass (%s): dropped a %s finding with no known ids", scope_id, kind
            )
            continue
        out.append(
            {"kind": kind, "item_ids": ids, "reason": collapse(str(entry.get("reason") or ""))}
        )
    return out


def _closest_common_parent(fleet: Any, scopes: list[str]) -> str | None:  # noqa: ANN401
    chains = [[a.id for a in fleet.inter_stratum_ancestors(s)] for s in scopes]
    common = None
    for depth in range(min(len(c) for c in chains)):
        if len({c[depth] for c in chains}) == 1:
            common = chains[0][depth]
        else:
            break
    return common


def _publications_relied_on(
    store: Any,  # noqa: ANN401
    rules: dict[str, str],
    fleet: Any,  # noqa: ANN401
    summary_store: Any,  # noqa: ANN401
) -> list[dict[str, str]]:
    """The publication items a rule relied on: id, scope, bytes. An item is relied on when the
    rule's contribution acted on it, its text cites the item's id, or the item is anchored to the
    rule (``rules`` maps rule id to its text)."""
    acted = {
        rid: row[0]
        for rid in rules
        for row in store._conn.execute(  # noqa: SLF001
            "SELECT acted_on FROM contributions WHERE id = ? AND acted_on IS NOT NULL", (rid,)
        )
    }
    found = []
    for scope in fleet.scopes:
        for item in read_publication(scope.id, summaries_dir=summary_store.summaries_dir):
            if any(
                item.id == acted.get(rid) or item.id in text or rid in item.anchors
                for rid, text in rules.items()
            ):
                found.append({"id": item.id, "scope_id": scope.id, "text": item.content})
    return found


#: A scope-facing reason that shares this many words in a row with a sibling's rule is a quote.
_SHINGLE = 6


def _norm_words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9 ]+", " ", text.lower()).split()


def _quotes_a_sibling(reason: str, universe: dict[str, dict[str, Any]]) -> bool:
    words = _norm_words(reason)
    grams = {tuple(words[i : i + _SHINGLE]) for i in range(len(words) - _SHINGLE + 1)}
    if not grams:
        return False
    for item in universe.values():
        if item["rel"] != "sibling":
            continue
        rule = _norm_words(item["text"])
        if grams & {tuple(rule[i : i + _SHINGLE]) for i in range(len(rule) - _SHINGLE + 1)}:
            return True
    return False


def _scope_facing_text(
    finding: dict[str, Any],
    kept: list[str],
    sibling_ids: list[str],
    universe: dict[str, dict[str, Any]],
) -> tuple[str, str]:
    """The reason and the candidate note a SCOPE is shown (ADR 0020 D5: it quotes only what its own
    perspective holds). The judge saw the siblings' rules, so its free text could carry them back:
    a finding that cited a sibling id, or whose reason shares a 6-word run with a sibling's rule,
    gets a fixed text instead. The operator's report keeps the full reason."""
    if sibling_ids or _quotes_a_sibling(finding["reason"], universe):
        fixed = f"review pass: {finding['kind']} on {', '.join(kept)}"
        return fixed, fixed
    return finding["reason"], f"Review pass ({finding['kind']}): {finding['reason']}"


def _classify(
    scope_id: str,
    finding: dict[str, Any],
    universe: dict[str, dict[str, Any]],
    fleet: Any,  # noqa: ANN401
    store: Any,  # noqa: ANN401
    summary_store: Any,  # noqa: ANN401
) -> dict[str, Any] | None:
    """Turn a cleaned judge finding into a routed one."""
    ids = finding["item_ids"]
    rel = {i: universe[i]["rel"] for i in ids}
    rules = [i for i in ids if universe[i]["kind"] == "directive" and rel[i] in ("own", "sibling")]
    owners = {universe[i]["scope"] for i in rules}
    if (
        finding["kind"] == "contradiction"
        and any(rel[i] == "sibling" for i in ids)
        and len(owners) > 1
    ):
        parent = _closest_common_parent(fleet, sorted(owners))
        ancestors = [i for i in ids if rel[i] == "ancestor"]
        payload = {
            "kind": "sibling_clash",
            "rules": [
                {"id": i, "scope_id": universe[i]["scope"], "text": universe[i]["text"]}
                for i in rules
            ],
            "ancestor": [
                {"id": i, "scope_id": universe[i]["scope"], "text": universe[i]["text"]}
                for i in ancestors
            ],
            "publications": _publications_relied_on(
                store, {i: universe[i]["text"] for i in rules}, fleet, summary_store
            ),
        }
        found = {
            **_finding("contradiction", parent, sorted(rules + ancestors), finding["reason"]),
            "payload": payload,
        }
        found["route"] = {"operator": True, "scope": None, "parent": parent}
        return found
    kept = [i for i in ids if rel[i] != "sibling"]
    if not kept:
        return None
    own = [i for i in kept if rel[i] == "own"]
    found = _finding(finding["kind"], scope_id, kept, finding["reason"])
    found["scope_reason"], found["scope_note"] = _scope_facing_text(
        finding, kept, [i for i in ids if rel[i] == "sibling"], universe
    )
    found["route"] = {"operator": True, "scope": scope_id if own else None, "parent": None}
    found["target"] = own[0] if own else None
    return found


def _cited_ancestors(
    store: Any,  # noqa: ANN401
    fleet: Any,  # noqa: ANN401
    summary_store: Any,  # noqa: ANN401
    rules: list[dict[str, str]],
) -> list[dict[str, str]]:
    """The directives of the closest common parent or above that BOTH rules' scopes inherit and that
    either rule's text or provenance (``acted_on``) cites. Bytes come from the store."""
    scopes = sorted({r["scope_id"] for r in rules})
    chains = [
        {
            anc: dirs
            for anc, dirs in ancestor_directives(s, fleet=fleet, summary_store=summary_store)
        }
        for s in scopes
    ]
    shared = [a for a in chains[0] if all(a in c for c in chains[1:])]
    acted = {
        row[0]
        for r in rules
        for row in store._conn.execute(  # noqa: SLF001
            "SELECT acted_on FROM contributions WHERE id = ? AND acted_on IS NOT NULL", (r["id"],)
        )
    }
    found = []
    for anc in shared:
        for d in chains[0][anc]:
            if d.id in acted or any(d.id in r["text"] for r in rules):
                found.append({"id": d.id, "scope_id": anc, "text": d.content})
    return found


def _merge_clashes(
    findings: list[dict[str, Any]],
    store: Any,  # noqa: ANN401
    fleet: Any,  # noqa: ANN401
    summary_store: Any,  # noqa: ANN401
) -> list[dict[str, Any]]:
    """ONE clash per rule pair per pass, whichever sibling's call found it. Its ancestors are the
    union of what the calls cited plus the ones selected mechanically (``_cited_ancestors``); none
    found means an empty list, and the operator's reason says so."""
    merged: dict[frozenset[str], dict[str, Any]] = {}
    out: list[dict[str, Any]] = []
    for f in findings:
        payload = f.get("payload")
        if payload is None:
            out.append(f)
            continue
        pair = frozenset(r["id"] for r in payload["rules"])
        first = merged.get(pair)
        if first is None:
            merged[pair] = f
            out.append(f)
            continue
        have = {a["id"] for a in first["payload"]["ancestor"]}
        first["payload"]["ancestor"] += [a for a in payload["ancestor"] if a["id"] not in have]
    for f in merged.values():
        payload = f["payload"]
        have = {a["id"] for a in payload["ancestor"]}
        payload["ancestor"] += [
            a
            for a in _cited_ancestors(store, fleet, summary_store, payload["rules"])
            if a["id"] not in have
        ]
        f["item_ids"] = sorted(r["id"] for r in payload["rules"]) + sorted(
            a["id"] for a in payload["ancestor"]
        )
        if not payload["ancestor"]:
            f["reason"] = f"{f['reason']} (no shared ancestor rule found)"
    return out


# -- filing -------------------------------------------------------------------------------------


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _add_report(
    conn: sqlite3.Connection,
    pass_id: str,
    recipient: str,
    kind: str,
    item_ids: list[str],
    *,
    finding_scope: str | None,
    reason: str | None,
    payload: dict[str, Any] | None,
    state: str = "open",
    fingerprint: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO review_reports (id, pass_id, recipient_scope, kind, item_ids_json, "
        "finding_scope, reason, payload_json, state, fingerprint) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            _new_id("rr"),
            pass_id,
            recipient,
            kind,
            json.dumps(item_ids),
            finding_scope,
            reason,
            json.dumps(payload) if payload is not None else None,
            state,
            fingerprint,
        ),
    )


def add_operator_report(
    store: Any,  # noqa: ANN401
    pass_id: str,
    kind: str,
    item_ids: list[str],
    scope_id: str,
    reason: str,
) -> None:
    """One open item in the operator's review reports, filed outside a pass."""
    conn = store._conn  # noqa: SLF001
    with conn:
        _add_report(
            conn, pass_id, "operator", kind, item_ids,
            finding_scope=scope_id, reason=reason, payload=None,
        )  # fmt: skip


def report_fingerprint(row: Any, texts: ItemTexts) -> str:  # noqa: ANN401
    """The fingerprint of the ``review_reports`` *row*: the stored one, or for a row filed before
    1.26 the one its ids give now (a clash report holds the texts it was filed with)."""
    if row["fingerprint"]:
        return row["fingerprint"]
    involved = texts.of(json.loads(row["item_ids_json"] or "[]"))
    kind = row["kind"]
    if row["payload_json"]:
        payload = json.loads(row["payload_json"])
        filed = [*payload.get("rules", []), *payload.get("ancestor", [])]
        involved.update({r["id"]: r["text"] for r in filed if r["id"] in involved})
        kind = "contradiction" if kind == "sibling_clash" else kind  # the parent's copy of one
    return fingerprint(kind, involved)


def dismissed_fingerprints(store: Any, texts: ItemTexts) -> set[tuple[str, str]]:  # noqa: ANN401
    """``(recipient, fingerprint)`` of every report the operator dismissed."""
    rows = store._conn.execute(  # noqa: SLF001
        "SELECT recipient_scope, kind, item_ids_json, payload_json, fingerprint "
        "FROM review_reports WHERE state = 'dismissed'"
    ).fetchall()
    return {(row["recipient_scope"], report_fingerprint(row, texts)) for row in rows}


def _backfill(conn: sqlite3.Connection, texts: ItemTexts, report_id: str | None = None) -> None:
    """Store the fingerprint of the rows filed before 1.26 (of one row, with *report_id*)."""
    only = "AND id = ?" if report_id else ""
    rows = conn.execute(
        "SELECT id, kind, item_ids_json, payload_json, fingerprint FROM review_reports "
        f"WHERE fingerprint IS NULL AND pass_id != 'list_hit' {only}",  # noqa: S608
        (report_id,) if report_id else (),
    ).fetchall()
    conn.executemany(
        "UPDATE review_reports SET fingerprint = ? WHERE id = ?",
        [(report_fingerprint(row, texts), row["id"]) for row in rows],
    )


def _file(
    store: Any,  # noqa: ANN401
    pass_id: str,
    findings: list[dict[str, Any]],
    texts: ItemTexts,
) -> int:
    """File every finding through the existing acts and record each report. No directive, summary
    or contribution is written. A finding the operator dismissed, about the same texts, is recorded
    as ``suppressed`` and leaves *findings*; the return value counts those."""
    conn = store._conn  # noqa: SLF001
    seen_clashes: set[frozenset[str]] = set()
    with conn:
        _backfill(conn, texts)
        dismissed = dismissed_fingerprints(store, texts)
        for f in findings:
            route = f["route"]
            payload = f.get("payload")
            if payload is not None:
                key = frozenset(r["id"] for r in payload["rules"])
                if key in seen_clashes:
                    f["duplicate"] = True
                    continue
                seen_clashes.add(key)
            mark = fingerprint(f["kind"], texts.of(f["item_ids"]))

            def state(recipient: str, mark: str = mark) -> str:
                known = {("operator", mark), (recipient, mark)} & dismissed
                return "suppressed" if known else "open"

            f["suppressed"] = state("operator") == "suppressed"
            _add_report(
                conn, pass_id, "operator", f["kind"], f["item_ids"],
                finding_scope=f["scope_id"], reason=f["reason"], payload=payload,
                state=state("operator"), fingerprint=mark,
            )  # fmt: skip
            if route["parent"]:
                _add_report(
                    conn, pass_id, route["parent"], "sibling_clash", f["item_ids"],
                    finding_scope=route["parent"], reason=None, payload=payload,
                    state=state(route["parent"]), fingerprint=mark,
                )  # fmt: skip
            elif f["scope_id"] is not None:
                _add_report(
                    conn, pass_id, f["scope_id"], f["kind"], f["item_ids"],
                    finding_scope=f["scope_id"], reason=f.get("scope_reason", f["reason"]),
                    payload=None, state=state(f["scope_id"]), fingerprint=mark,
                )  # fmt: skip
    for f in findings:
        if f.get("duplicate") or f["suppressed"]:
            continue
        target = f.get("target")
        if target and f["route"]["scope"]:
            store.open_retirement_candidate(
                directive_id=target,
                scope_id=f["route"]["scope"],
                ground="judge_proposal",
                evidence_ids=f["item_ids"],
                note=f.get("scope_note") or f"Review pass ({f['kind']}): {f['reason']}",
            )
    suppressed = sum(1 for f in findings if f.get("suppressed"))
    kept = [f for f in findings if not f.get("duplicate") and not f["suppressed"]]
    for f in kept:
        del f["suppressed"]
    findings[:] = kept
    return suppressed


# -- delivery: the report reaches its recipient (ADR 0020 D5) ------------------------------------


def open_review_reports(
    store: Any,  # noqa: ANN401
    scope_id: str,
    texts: ItemTexts | None = None,
) -> list[dict[str, Any]]:
    """The open reports for *scope_id*, oldest first: what its perspective and its Console panel
    both show. A report of two clashing rules has the rules filed with it, any other the reason
    and the ids. With *texts*, each also has ``items`` (``{id, text}``) and its ``fingerprint``."""
    rows = store._conn.execute(  # noqa: SLF001
        "SELECT id, kind, created_at, reason, payload_json, item_ids_json, fingerprint "
        "FROM review_reports WHERE recipient_scope = ? AND state = 'open' ORDER BY rowid",
        (scope_id,),
    ).fetchall()
    out = []
    for row in rows:
        report = {"id": row["id"], "kind": row["kind"], "created_at": row["created_at"]}
        if row["payload_json"]:
            payload = json.loads(row["payload_json"])
            for key in ("rules", "ancestor", "publications"):
                report[key] = payload.get(key, [])
        else:  # a finding about the scope's own memory: ids and the one-line reason
            report["reason"] = row["reason"]
            report["item_ids"] = json.loads(row["item_ids_json"] or "[]")
        if texts is not None:
            ids = json.loads(row["item_ids_json"] or "[]")
            report["items"] = [{"id": i, "text": t} for i, t in texts.of(ids).items()]
            report["fingerprint"] = report_fingerprint(row, texts)
        out.append(report)
    return out


def reports_block(
    store: Any,  # noqa: ANN401
    scope_id: str,
    *,
    deliver: bool = False,
) -> dict[str, Any] | None:
    """The ``review_reports`` block for *scope_id*'s perspective: its open reports with exactly the
    allowed fields, or ``None`` (no key at all) when it has none, so a quiet perspective is byte for
    byte what it was. ``deliver`` records the first delivery (the scope's own session reading)."""
    items = open_review_reports(store, scope_id)
    if not items:
        return None
    if deliver:
        with store._conn as conn:  # noqa: SLF001
            conn.execute(
                "UPDATE review_reports SET delivered_at = datetime('now') "
                "WHERE recipient_scope = ? AND state = 'open' AND delivered_at IS NULL",
                (scope_id,),
            )
    return {"count": len(items), "items": items}


def dismiss_report(
    store: Any,  # noqa: ANN401
    report_id: str,
    *,
    reason: str,
    texts: ItemTexts | None = None,
) -> bool:
    """The operator closes an open report, with a reason. ``False`` when there is no such open
    report or no reason. Its fingerprint stays, so a later pass does not raise the same finding
    again; *texts* lets a report filed before 1.26 get its fingerprint now."""
    reason = collapse(reason or "").strip()
    if not reason:
        return False
    conn = store._conn  # noqa: SLF001
    with conn:
        done = conn.execute(
            "UPDATE review_reports SET state = 'dismissed', dismissed_at = datetime('now'), "
            "dismissed_reason = ? WHERE id = ? AND state = 'open'",
            (reason, report_id),
        ).rowcount
        if done and texts is not None:
            _backfill(conn, texts, report_id)
    return done == 1


# -- the pass -----------------------------------------------------------------------------------


def _cost(store: Any, since: str) -> dict[str, int]:  # noqa: ANN401
    row = store._conn.execute(  # noqa: SLF001
        "SELECT COUNT(*), COALESCE(SUM(input_tokens), 0), COALESCE(SUM(output_tokens), 0) "
        "FROM judge_usage WHERE call_kind = 'review_pass' "
        "AND SUBSTR(REPLACE(created_at, 'T', ' '), 1, 19) >= ?",
        (since,),
    ).fetchone()
    return {"calls": row[0], "input_tokens": row[1], "output_tokens": row[2]}


def run(  # noqa: PLR0913
    store: Any,  # noqa: ANN401
    fleet: Any,  # noqa: ANN401
    summary_store: Any,  # noqa: ANN401
    *,
    judge: Any = None,  # noqa: ANN401 — an object with review(scope_id=, user_message=)
    scopes: list[str] | None = None,
    trigger: str = "manual",
    config_path: Path | None = None,
    now: datetime | None = None,
    pass_id: str | None = None,
    max_judge_calls: int | None = None,
) -> dict[str, Any]:
    """Run one review pass and return its report. The pass writes no directive and no summary."""
    now = now or _now()
    cfg = _cfg(config_path)
    if pass_id is None:
        pass_id = claim_pass(store, trigger=trigger, now=now, config_path=cfg)
        if pass_id is None:
            return {
                "pass_id": None, "trigger": trigger, "error": "another review pass is running",
                "findings": [], "suppressed": 0, "judge_calls": 0, "skipped": [], "scopes": [],
                "cost": {},
            }  # fmt: skip
    else:  # claimed by the process that started this one: it is now ours
        with store._conn:  # noqa: SLF001
            store._conn.execute(  # noqa: SLF001
                "UPDATE review_passes SET pid = ? WHERE id = ?", (os.getpid(), pass_id)
            )
    with store._conn:  # noqa: SLF001
        store._conn.execute(  # noqa: SLF001
            "UPDATE review_passes SET no_judge = ? WHERE id = ?", (int(judge is None), pass_id)
        )
    started = _stamp(now)
    chosen = [s.id for s in fleet.scopes if scopes is None or s.id in scopes]
    limit = (
        max_judge_calls
        if max_judge_calls is not None
        else _settings.read(cfg, _settings.REVIEW_PASS_MAX_JUDGE_CALLS)
    )
    findings: list[dict[str, Any]] = []
    calls, skipped, error, suppressed = 0, [], None, 0
    reasons: dict[str, str] = {}
    stopped = False
    try:
        findings += lost_rules(store, fleet, summary_store)
        findings += stuck_items(store, now, cfg)
        findings += passed_expiries(fleet, summary_store, now)
        findings = [f for f in findings if scopes is None or f["scope_id"] in scopes]
        if judge is None:
            reasons = dict.fromkeys(chosen, "none")
        else:
            for scope_id in chosen:
                if limit and calls >= limit:
                    skipped.append(scope_id)
                    reasons[scope_id] = "cap_reached"
                    continue
                message, universe = _scope_view(scope_id, fleet, store, summary_store)
                calls += 1
                try:
                    with _usage.review_pass_usage(pass_id):
                        answer = _review_call(judge, scope_id, message)
                except Exception as exc:  # noqa: BLE001 — one scope's failed call does not end the pass
                    _logger.warning("review pass: the call for %s failed: %s", scope_id, exc)
                    error = f"{scope_id}: {type(exc).__name__}: {exc}"
                    skipped.append(scope_id)
                    reasons[scope_id] = "judge_failed"
                    continue
                reasons[scope_id] = "none"
                for raw in _clean(answer, universe, scope_id):
                    routed = _classify(scope_id, raw, universe, fleet, store, summary_store)
                    if routed is not None:
                        findings.append(routed)
        findings = _merge_clashes(findings, store, fleet, summary_store)
        texts = ItemTexts(record_store=store, summary_store=summary_store, fleet=fleet)
        suppressed = _file(store, pass_id, findings, texts)
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
        stopped = True
        _logger.warning("review pass failed", exc_info=True)
    finish_pass(
        store, pass_id, judge_calls=calls, findings=len(findings), skipped=skipped,
        scopes=chosen, error=error, skip_reasons=reasons, stopped_early=stopped, now=now,
    )  # fmt: skip
    _alerts.on_review_findings(store, len(findings), pass_id, config_path=cfg)
    return {
        "pass_id": pass_id,
        "trigger": trigger,
        "started_at": started,
        "scopes": chosen,
        "judge_calls": calls,
        "skipped": skipped,
        "findings": findings,
        "suppressed": suppressed,
        "cost": _cost(store, started),
        "error": error,
    }
