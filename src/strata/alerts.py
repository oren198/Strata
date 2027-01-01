"""Alerts (1.24.0 slice 5a, ADR 0020 D10): the operator's push and pull of "something is wrong".

One OPEN alert per (scope, trigger). A repeat updates ``count`` and ``last_seen`` and never
stacks. An alert closes when its condition clears, or the operator acknowledges it with a reason.

Triggers are evaluated where the underlying row is written (a judgment outcome, a hold, the daily
cap, a condense), except the one that is about the ABSENCE of rows, ``no_success_hours``: that is
evaluated at every engine event fleet-wide (rate limited to once per
``alert_eval_min_interval_s``) and at the operator's reads. There is no background daemon: if the
whole fleet is idle, nothing evaluates it.

The push command (``alert_command``) is an argv list from ``.strata/config.toml``, run with NO
shell, detached, once per alert OPENING. Alert data goes in the environment and as JSON on stdin,
never in argv. Nothing here raises into the judgment path.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import sqlite3
import subprocess
import threading
import time
import uuid
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from strata import health as _health
from strata import memory_settings as _settings
from strata import metrics as _metrics
from strata.record_store import judge_queue as _judge_queue

_logger = logging.getLogger(__name__)

FAILURES_IN_ROW = "failures_in_row"
NO_SUCCESS_HOURS = "no_success_hours"
CONTEXT_LOSS_HOLD = "context_loss_hold"
OVER_BUDGET_AFTER_REASK = "over_budget_after_reask"
DAILY_TOKEN_CAP = "daily_token_cap"
CONDENSE_PARTIAL_STREAK = "condense_partial_streak"
REVIEW_FINDINGS = "review_findings"
LIST_HIT = "list_hit"  # 1.25 B5: a word list flagged a note the judge passed
SET_ASIDE = "set_aside"  # 1.27 #322: the set-aside check marked a note, or declined it at auto
AUTOMATION_INVALID = "automation_invalid"  # 1.25 A3: fleet.yaml automation is not a level
WEAKER_UNVERIFIED = "weaker_unverified"  # 1.27 #321: stored as a rule, may be weaker than one

_COLUMNS = (
    "id, scope_id, trigger, first_seen, last_seen, count, detail_json, state, closed_at, ack_reason"
)
_STAMP = "%Y-%m-%d %H:%M:%S"

_threads: list[threading.Thread] = []
_threads_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(UTC)


def _cfg(config_path: Path | None) -> Path | None:
    if config_path is not None:
        return config_path
    return _found_cfg()


def _found_cfg() -> Path | None:
    """The config found from the working directory; None when that directory is gone."""
    try:
        return _settings.project_config_path()
    except (OSError, RuntimeError):  # the working directory is gone or cannot be resolved
        return None


def _same_file(a: Path, b: Path) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except (OSError, RuntimeError):  # RuntimeError: a symlink loop
        return False


def _push_cfg(config_path: Path | None, db_path: str | None) -> Path | None:
    """The config whose ``alert_command`` may run for an alert in the store at *db_path*.

    The config found from the working directory is refused only when its project names a
    DIFFERENT store file than this one, however it reached here (the triggers resolve it first and
    pass it on): a script run inside one project against another store must never run the first
    project's push command. Anything else behaves as in 1.26: any other explicit *config_path*,
    a config without storage fields, and a store that is not a file (in memory)."""
    found = _found_cfg()
    target = config_path if config_path is not None else found
    if target is None or found is None or not _same_file(target, found):
        return target
    if not db_path:
        return target
    from strata.project_config import ProjectConfigError, load_project_config  # noqa: PLC0415

    try:
        project = load_project_config(found.parent.parent)
    except ProjectConfigError:
        return target
    except Exception:  # noqa: BLE001 — opening an alert never fails on this check
        _logger.warning("alert_command in %s not run: its store could not be checked", found)
        return None
    if project is None or _same_file(Path(project.db), Path(db_path)):
        return target
    _logger.warning(
        "alert_command in %s not run: that project's store is %s, not this store (%s)",
        found,
        project.db,
        db_path,
    )
    return None


def _text(scope_id: str | None, trigger: str, detail: dict[str, Any]) -> str:
    who = scope_id or "the fleet"
    if trigger == FAILURES_IN_ROW:
        return f"{who}: {detail.get('failures', '?')} judgment attempts in a row failed."
    if trigger == NO_SUCCESS_HOURS:
        return (
            f"{who}: the oldest of {detail.get('waiting', '?')} contribution(s) waiting for a "
            f"judge has waited {detail.get('hours', '?')} hours."
        )
    if trigger == CONTEXT_LOSS_HOLD:
        return f"{who}: a rewrite of the scope's context was held (rule {detail.get('rule', '?')})."
    if trigger == OVER_BUDGET_AFTER_REASK:
        return (
            f"{who}: the context is still over its budget after {detail.get('streak', '?')} "
            "writes in a row."
        )
    if trigger == DAILY_TOKEN_CAP:
        return f"{who}: the daily token cap was reached ({detail.get('used')}/{detail.get('cap')})."
    if trigger == AUTOMATION_INVALID:
        return (
            f"{who}: fleet.yaml automation is {detail.get('value', '?')!r}, which is not one of "
            "auto, supervised, manual. The fleet runs as 'auto' (nothing is held). Fix the value."
        )
    if trigger == LIST_HIT:
        what = "is held for review" if detail.get("held") else "was admitted; please check it"
        return f"{who}: {detail.get('item', '?')} {what}: {detail.get('reason', '?')}."
    if trigger == WEAKER_UNVERIFIED:
        return (
            f"{who}: {detail.get('item', '?')} was stored as a rule. The judge said it is weaker "
            f"than the inherited rule {detail.get('rule', '?')} but could not quote the words; "
            "please check it."
        )
    if trigger == SET_ASIDE:
        return f"{who}: {detail.get('item', '?')} {detail.get('reason', '?')}."
    if trigger == REVIEW_FINDINGS:
        found = detail.get("findings", "?")
        things = "thing" if found == 1 else "things"
        return f"The last review pass found {found} {things} to check in the fleet's memory."
    if trigger == CONDENSE_PARTIAL_STREAK:
        return (
            f"{who}: {detail.get('streak', '?')} condenses in a row made progress but left the "
            "context over budget."
        )
    return f"{who}: {trigger}."


def _row(raw: Any) -> dict[str, Any]:  # noqa: ANN401
    ident, scope_id, trigger, first, last, count, detail_json, state, closed, reason = tuple(raw)
    try:
        detail = json.loads(detail_json or "{}")
    except ValueError:
        detail = {}
    return {
        "id": ident,
        "scope_id": scope_id,
        "trigger": trigger,
        "first_seen": first,
        "last_seen": last,
        "count": count,
        "detail": detail,
        "state": state,
        "closed_at": closed,
        "ack_reason": reason,
        "text": _text(scope_id, trigger, detail),
    }


def _db_path(conn: sqlite3.Connection) -> str | None:
    for row in conn.execute("PRAGMA database_list"):
        if row[1] == "main":
            return row[2] or None
    return None


def raise_alert(
    store: Any,  # noqa: ANN401 — a RecordStore
    scope_id: str | None,
    trigger: str,
    detail: dict[str, Any],
    *,
    config_path: Path | None = None,
) -> dict[str, Any]:
    """Open the alert for (scope, trigger), or update the open one. Opening runs ``alert_command``.
    Returns the alert row (``opened`` says whether this call opened it)."""
    return raise_alert_conn(store._conn, scope_id, trigger, detail, config_path=config_path)  # noqa: SLF001


def raise_alert_conn(
    conn: sqlite3.Connection,
    scope_id: str | None,
    trigger: str,
    detail: dict[str, Any],
    *,
    config_path: Path | None = None,
) -> dict[str, Any]:
    payload = json.dumps(detail, default=str, sort_keys=True)
    with conn:
        found = conn.execute(
            f"SELECT {_COLUMNS} FROM alerts WHERE state = 'open' "  # noqa: S608
            "AND COALESCE(scope_id, '') = COALESCE(?, '') AND trigger = ?",
            (scope_id, trigger),
        ).fetchone()
        if found is not None:
            conn.execute(
                "UPDATE alerts SET count = count + 1, last_seen = datetime('now'), "
                "detail_json = ? WHERE id = ?",
                (payload, found[0]),
            )
            opened = False
            ident = found[0]
        else:
            ident = f"al_{uuid.uuid4().hex[:12]}"
            conn.execute(
                "INSERT INTO alerts (id, scope_id, trigger, detail_json) VALUES (?, ?, ?, ?)",
                (ident, scope_id, trigger, payload),
            )
            opened = True
        alert = _row(
            conn.execute(f"SELECT {_COLUMNS} FROM alerts WHERE id = ?", (ident,)).fetchone()
        )  # noqa: S608
    alert["opened"] = opened
    if opened:
        db = _db_path(conn)
        _push(alert, db, _push_cfg(config_path, db))
    return alert


def close_alert(
    store: Any,  # noqa: ANN401
    scope_id: str | None,
    trigger: str,
) -> int:
    """Close the open alert for (scope, trigger) because its condition cleared."""
    return _close_conn(store._conn, scope_id, trigger)  # noqa: SLF001


def _close_conn(
    conn: sqlite3.Connection, scope_id: str | None, trigger: str, *, reason: str | None = None
) -> int:
    with conn:
        return conn.execute(
            "UPDATE alerts SET state = 'closed', closed_at = datetime('now'), "
            "ack_reason = COALESCE(?, ack_reason) "
            "WHERE state = 'open' AND COALESCE(scope_id, '') = COALESCE(?, '') AND trigger = ?",
            (reason, scope_id, trigger),
        ).rowcount


def list_alerts(
    store: Any,  # noqa: ANN401
    *,
    include_closed: bool = False,
) -> list[dict[str, Any]]:
    """The alerts, newest first: the open ones, or every one with ``include_closed``."""
    where = "" if include_closed else "WHERE state = 'open'"
    rows = store._conn.execute(  # noqa: SLF001
        f"SELECT {_COLUMNS} FROM alerts {where} ORDER BY rowid DESC"  # noqa: S608
    ).fetchall()
    return [_row(r) for r in rows]


def ack(
    store: Any,  # noqa: ANN401
    alert_id: str,
    *,
    reason: str,
) -> dict[str, Any]:
    """The operator acknowledges an open alert, with a reason. A condition that persists opens a
    NEW alert at the next evaluation."""
    if not reason or not reason.strip():
        raise ValueError("An acknowledgement needs a reason.")
    conn = store._conn  # noqa: SLF001
    found = conn.execute(f"SELECT {_COLUMNS} FROM alerts WHERE id = ?", (alert_id,)).fetchone()  # noqa: S608
    if found is None:
        raise ValueError(f"There is no such alert: {alert_id}")
    if found[7] != "open":
        raise ValueError(f"Alert {alert_id} is not open (it is {found[7]}).")
    with conn:
        conn.execute(
            "UPDATE alerts SET state = 'acked', closed_at = datetime('now'), ack_reason = ? "
            "WHERE id = ?",
            (reason.strip(), alert_id),
        )
    return _row(conn.execute(f"SELECT {_COLUMNS} FROM alerts WHERE id = ?", (alert_id,)).fetchone())  # noqa: S608


# -- triggers: evaluated where the row is written --------------------------------------------------


def _guarded(name: str, fn: Any, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
    try:
        fn(*args, **kwargs)
    except Exception:  # noqa: BLE001 — an alert never changes the work it rides on
        _logger.warning("alerts: %s could not be evaluated", name, exc_info=True)


def on_outcomes(store: Any, scope_id: str, *, config_path: Path | None = None) -> None:  # noqa: ANN401
    """After a judgment outcome row: failures in a row. A verdict clears the scope's failure and
    hold alerts."""
    _guarded("the outcome triggers", _on_outcomes, store, scope_id, _cfg(config_path))


def _on_outcomes(store: Any, scope_id: str, cfg: Path | None) -> None:  # noqa: ANN401
    leading = 0
    for row in store.list_metric_events(
        kind=_metrics.KIND_JUDGMENT_OUTCOME, scope_id=scope_id, descending=True, limit=200
    ):
        detail = row["detail"] or {}
        if detail.get("outcome") != "failed":
            break
        if detail.get("error_class") == _health.FLEET_WIDE_CLASS:
            continue  # the daily cap is the fleet's, not this scope's
        leading += 1
    if leading == 0:
        close_alert(store, scope_id, FAILURES_IN_ROW)
        close_alert(store, scope_id, CONTEXT_LOSS_HOLD)
        return
    if leading >= _settings.read(cfg, _settings.ALERT_FAILURES_IN_ROW):
        raise_alert(store, scope_id, FAILURES_IN_ROW, {"failures": leading}, config_path=cfg)


def on_hold(
    store: Any,  # noqa: ANN401
    scope_id: str,
    detail: dict[str, Any],
    *,
    config_path: Path | None = None,
) -> None:
    """A context-loss hold (or a notice hold) was written."""
    cfg = _cfg(config_path)

    def run() -> None:
        if _settings.read(cfg, _settings.ALERT_CONTEXT_LOSS_HOLD):
            raise_alert(store, scope_id, CONTEXT_LOSS_HOLD, detail, config_path=cfg)

    _guarded("the hold trigger", run)


def on_context(
    store: Any,  # noqa: ANN401
    scope_id: str,
    *,
    over: bool,
    config_path: Path | None = None,
) -> None:
    """After a context size row: over budget after the re-ask, N writes in a row. A write that
    fits closes the over-budget and the partial-condense alerts."""
    cfg = _cfg(config_path)

    def run() -> None:
        if not over:
            close_alert(store, scope_id, OVER_BUDGET_AFTER_REASK)
            close_alert(store, scope_id, CONDENSE_PARTIAL_STREAK)
            return
        streak = 0
        words = None
        for row in store.list_metric_events(
            kind=_metrics.KIND_CONTEXT_SIZE, scope_id=scope_id, descending=True, limit=200
        ):
            detail = row["detail"] or {}
            if not detail.get("over"):
                break
            streak += 1
            words = words if words is not None else detail.get("words")
        if streak >= _settings.read(cfg, _settings.ALERT_OVER_BUDGET_AFTER_REASK):
            raise_alert(
                store,
                scope_id,
                OVER_BUDGET_AFTER_REASK,
                {"streak": streak, "words": words},
                config_path=cfg,
            )

    _guarded("the over-budget trigger", run)


def on_partial(store: Any, scope_id: str, *, config_path: Path | None = None) -> None:  # noqa: ANN401
    """After a partial condense row: N partial condenses in a row."""
    cfg = _cfg(config_path)

    def run() -> None:
        streak, last = _health.partial_streak(store, scope_id)
        if streak >= _settings.read(cfg, _settings.ALERT_CONDENSE_PARTIAL_STREAK):
            raise_alert(
                store,
                scope_id,
                CONDENSE_PARTIAL_STREAK,
                {"streak": streak, "last": last},
                config_path=cfg,
            )

    _guarded("the partial-condense trigger", run)


def on_daily_cap(
    conn: sqlite3.Connection, used: int, cap: int, *, config_path: Path | None = None
) -> None:
    """The daily token cap refused a call: ONE fleet-wide alert (scope NULL)."""
    cfg = _cfg(config_path)

    def run() -> None:
        if _settings.read(cfg, _settings.ALERT_DAILY_TOKEN_CAP):
            raise_alert_conn(
                conn, None, DAILY_TOKEN_CAP, {"used": used, "cap": cap}, config_path=cfg
            )

    _guarded("the daily-cap trigger", run)


def on_list_hit(
    store: Any,  # noqa: ANN401
    scope_id: str,
    item_id: str,
    reason: str,
    *,
    held: bool,
    config_path: Path | None = None,
) -> None:
    """A word list flagged an item the judge passed: one alert per scope, updated per item."""
    cfg = _cfg(config_path)

    def run() -> None:
        if _settings.read(cfg, _settings.ALERT_LIST_HIT):
            raise_alert(
                store,
                scope_id,
                LIST_HIT,
                {"item": item_id, "reason": reason, "held": held},
                config_path=cfg,
            )

    _guarded("the list-hit trigger", run)


def on_weaker_unverified(
    store: Any,  # noqa: ANN401
    scope_id: str,
    item_id: str,
    rule_id: str,
    *,
    config_path: Path | None = None,
) -> None:
    """A note stored as a rule although the judge claimed, without a checkable quote, that it is
    weaker than an inherited one (#321): one alert per scope. It holds nothing."""
    cfg = _cfg(config_path)

    def run() -> None:
        if _settings.read(cfg, _settings.ALERT_WEAKER_UNVERIFIED):
            raise_alert(
                store,
                scope_id,
                WEAKER_UNVERIFIED,
                {"item": item_id, "rule": rule_id},
                config_path=cfg,
            )

    _guarded("the weaker-rule trigger", run)


def on_set_aside(
    store: Any,  # noqa: ANN401
    scope_id: str,
    item_id: str,
    reason: str,
    *,
    config_path: Path | None = None,
) -> None:
    """The set-aside check stored a note with a mark, or declined it at ``auto`` (#322): one
    alert per scope, updated per item. ``alert_list_hit`` switches it, as the word lists' alert:
    both say a note may set aside a rule from above."""
    cfg = _cfg(config_path)

    def run() -> None:
        if _settings.read(cfg, _settings.ALERT_LIST_HIT):
            raise_alert(
                store, scope_id, SET_ASIDE, {"item": item_id, "reason": reason}, config_path=cfg
            )

    _guarded("the set-aside trigger", run)


def on_review_findings(
    store: Any,  # noqa: ANN401
    findings: int,
    pass_id: str,
    *,
    config_path: Path | None = None,
) -> None:
    """After a review pass: a finding opens ONE fleet-wide alert; a clean pass closes it."""
    cfg = _cfg(config_path)

    def run() -> None:
        if findings and _settings.read(cfg, _settings.ALERT_REVIEW_FINDINGS):
            raise_alert(
                store,
                None,
                REVIEW_FINDINGS,
                {"findings": findings, "pass_id": pass_id},
                config_path=cfg,
            )
        elif not findings:
            close_alert(store, None, REVIEW_FINDINGS)

    _guarded("the review-findings trigger", run)


# -- time-based triggers: evaluated at engine events and at operator reads -------------------------


def on_engine_event(
    store: Any,  # noqa: ANN401
    *,
    now: datetime | None = None,
    config_path: Path | None = None,
) -> None:
    """Any engine event (a judgment attempt, a perspective read, a contribution): evaluate the time
    triggers, at most once per ``alert_eval_min_interval_s``. Never raises."""
    try:
        cfg = _cfg(config_path)
        now = now or _now()
        interval = _settings.read(cfg, _settings.ALERT_EVAL_MIN_INTERVAL_S)
        conn = store._conn  # noqa: SLF001
        if interval > 0:
            row = conn.execute("SELECT last_eval_at FROM alert_eval_state WHERE id = 1").fetchone()
            if row is not None:
                last = _health.parse_at(row[0])
                if (now - last).total_seconds() < interval:
                    return
        with conn:
            conn.execute(
                "INSERT INTO alert_eval_state (id, last_eval_at) VALUES (1, ?) "
                "ON CONFLICT(id) DO UPDATE SET last_eval_at = excluded.last_eval_at",
                (now.strftime(_STAMP),),
            )
        evaluate_time_triggers(store, now=now, config_path=cfg)
    except Exception:  # noqa: BLE001 — an alert evaluation never changes the work it rides on
        _logger.warning("alerts: the time triggers could not be evaluated", exc_info=True)


def evaluate_for_operator(
    store: Any,  # noqa: ANN401
    *,
    now: datetime | None = None,
    fleet: Any = None,  # noqa: ANN401
) -> None:
    """The operator's read (``operator alerts``, ``digest``): evaluate now, whatever the rate
    limit. Never raises."""
    try:
        evaluate_time_triggers(store, now=now or _now(), fleet=fleet)
    except Exception:  # noqa: BLE001
        _logger.warning("alerts: the time triggers could not be evaluated", exc_info=True)


def evaluate_time_triggers(
    store: Any,  # noqa: ANN401
    *,
    now: datetime | None = None,
    config_path: Path | None = None,
    fleet: Any = None,  # noqa: ANN401
) -> None:
    """``no_success_hours`` and the end of a daily-cap alert.

    ``no_success_hours`` counts only ``judge_queue`` rows of scopes in fleet.yaml and fires when the
    OLDEST such row has waited ``alert_no_success_hours``, from its own ``created_at``: quiet time
    alone never fires, and an empty queue closes the alert. An alert of a scope that is not in
    fleet.yaml closes with the reason "scope not in fleet"; when the fleet cannot be loaded
    nothing is skipped or closed for that reason."""
    cfg = _cfg(config_path)
    now = now or _now()
    conn = store._conn  # noqa: SLF001
    hours = _settings.read(cfg, _settings.ALERT_NO_SUCCESS_HOURS)
    loaded = _health.load_fleet(fleet)
    in_fleet = _health.fleet_scope_ids(loaded) if loaded is not None else None
    waiting: dict[str, dict[str, Any]] = {}
    for row in _judge_queue(conn, scope_ids=in_fleet):
        entry = waiting.setdefault(
            row["scope_id"], {"waiting": 0, "oldest": row["created_at"], "failed": None}
        )
        entry["waiting"] += 1
        entry["oldest"] = min(entry["oldest"], row["created_at"])
        entry["failed"] = entry["failed"] or row["error_class"]
    firing: set[str] = set()
    for scope_id, info in waiting.items():
        age_hours = (now - _health.parse_at(info["oldest"])).total_seconds() / 3600
        if age_hours >= hours:
            firing.add(scope_id)
            raise_alert(
                store,
                scope_id,
                NO_SUCCESS_HOURS,
                {
                    "hours": int(age_hours),
                    "waiting": info["waiting"],
                    "oldest_at": info["oldest"],
                    "last_error_class": info["failed"],
                },
                config_path=cfg,
            )
    for (scope_id,) in conn.execute(
        "SELECT scope_id FROM alerts WHERE state = 'open' AND trigger = ?", (NO_SUCCESS_HOURS,)
    ).fetchall():
        if scope_id in firing:
            continue
        gone = in_fleet is not None and scope_id not in in_fleet
        _close_conn(conn, scope_id, NO_SUCCESS_HOURS, reason="scope not in fleet" if gone else None)
    typo = getattr(loaded, "automation_invalid", None) if loaded is not None else None
    if typo:
        raise_alert(store, None, AUTOMATION_INVALID, {"value": typo}, config_path=cfg)
    elif loaded is not None:
        _close_conn(conn, None, AUTOMATION_INVALID)
    day = now.strftime("%Y-%m-%d")
    hit = conn.execute(
        "SELECT 1 FROM metrics_events WHERE kind = ? AND at >= ? LIMIT 1",
        (_metrics.KIND_DAILY_CAP, day),
    ).fetchone()
    if hit is None:
        _close_conn(conn, None, DAILY_TOKEN_CAP)


# -- the banner -----------------------------------------------------------------------------------


def banner_scopes(fleet: Any, config_path: Path | None) -> set[str]:  # noqa: ANN401
    """The scopes whose sessions see the banner: ``alert_banner_scopes``, or the scopes of the top
    stratum (the lowest ordinal) when it is unset."""
    configured = _settings.read(config_path, _settings.ALERT_BANNER_SCOPES)
    if configured:
        return set(configured)
    if not fleet.strata:
        return set()
    top = min(fleet.strata, key=lambda s: s.ordinal)
    return {s.id for s in fleet.scopes if s.stratum_id == top.id}


def banner_block(
    store: Any,  # noqa: ANN401
    fleet: Any,  # noqa: ANN401
    scope_id: str,
    *,
    config_path: Path | None = None,
) -> dict[str, Any] | None:
    """The ``alerts`` block for a session bound to *scope_id*, or ``None`` (no key at all) when the
    scope is not a banner scope or nothing is open."""
    try:
        cfg = _cfg(config_path)
        if scope_id not in banner_scopes(fleet, cfg):
            return None
        rows = list_alerts(store)
        if not rows:
            return None
        keys = ("id", "scope_id", "trigger", "first_seen", "last_seen", "count", "text")
        return {"count": len(rows), "items": [{k: r[k] for k in keys} for r in rows]}
    except Exception:  # noqa: BLE001
        _logger.warning("alerts: the banner could not be built", exc_info=True)
        return None


def with_alerts_first(perspective: dict[str, Any], block: dict[str, Any] | None) -> dict[str, Any]:
    """*perspective* with ``alerts`` as its FIRST key; the same dict when there is nothing to say,
    so a quiet fleet's perspective is byte for byte what it always was."""
    if block is None:
        return perspective
    return {"alerts": block, **perspective}


# -- the push command -----------------------------------------------------------------------------


#: What the push command always gets of the engine's environment, when it is set.
_ENV_ALWAYS = ("PATH", "HOME", "LANG", "LC_ALL", "TZ")


def _base_env(passed: list[str]) -> dict[str, str]:
    """A MINIMAL environment for ``alert_command``: never the engine's own, which holds the judge
    API keys. The always-list plus the operator's ``alert_command_env_pass`` names."""
    return {
        name: os.environ[name]
        for name in (*_ENV_ALWAYS, *passed)
        if name in os.environ and not name.startswith("STRATA_ALERT_")
    }


def _push(alert: dict[str, Any], db_path: str | None, cfg: Path | None) -> None:
    """Run ``alert_command`` for a newly OPENED alert: detached, no shell, never raising."""
    try:
        argv = _settings.read(cfg, _settings.ALERT_COMMAND)
        if not argv:
            return
        timeout = _settings.read(cfg, _settings.ALERT_COMMAND_TIMEOUT_S)
        stdin = json.dumps({k: v for k, v in alert.items() if k != "opened"}, default=str)
        env = {
            **_base_env(_settings.read(cfg, _settings.ALERT_COMMAND_ENV_PASS)),
            "STRATA_ALERT_ID": str(alert["id"]),
            "STRATA_ALERT_SCOPE": alert["scope_id"] or "",
            "STRATA_ALERT_TRIGGER": alert["trigger"],
            "STRATA_ALERT_TEXT": alert["text"],
            "STRATA_ALERT_COUNT": str(alert["count"]),
        }
        thread = threading.Thread(
            target=_run_command,
            args=(list(argv), stdin, env, int(timeout), db_path, alert["id"], alert["scope_id"]),
            name=f"strata-alert-{alert['id']}",
            daemon=True,
        )
        with _threads_lock:
            _threads[:] = [t for t in _threads if t.is_alive()]
            _threads.append(thread)
        thread.start()
    except Exception:  # noqa: BLE001
        _logger.warning("alerts: alert_command could not be started", exc_info=True)


def _run_command(
    argv: list[str],
    stdin: str,
    env: dict[str, str],
    timeout: int,
    db_path: str | None,
    alert_id: str,
    scope_id: str | None,
) -> None:
    started = time.monotonic()
    exit_code: int | None = None
    failure: dict[str, Any] | None = None
    try:
        proc = subprocess.Popen(  # noqa: S603 — an argv list the operator chose; no shell
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            shell=False,
            start_new_session=True,
        )
        try:
            proc.communicate(input=stdin.encode("utf-8"), timeout=timeout)
            exit_code = proc.returncode
            if exit_code != 0:
                failure = {"reason": "exit", "exit_code": exit_code}
        except subprocess.TimeoutExpired:
            with suppress(OSError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.kill()
            proc.communicate()
            failure = {"reason": "timeout", "timeout_s": timeout}
    except Exception as exc:  # noqa: BLE001 — a failed command is recorded, never raised
        failure = {"reason": "error", "error": f"{type(exc).__name__}: {exc}"}
    _record_run(db_path, scope_id, alert_id, exit_code, started, failure)


def _record_run(
    db_path: str | None,
    scope_id: str | None,
    alert_id: str,
    exit_code: int | None,
    started: float,
    failure: dict[str, Any] | None,
) -> None:
    if not db_path:
        return
    run = {
        "alert_id": alert_id,
        "exit_code": exit_code,
        "duration_ms": int((time.monotonic() - started) * 1000),
    }
    rows = [(_metrics.KIND_ALERT_COMMAND_RUN, scope_id, json.dumps(run))]
    if failure is not None:
        rows.append(
            (
                _metrics.KIND_ALERT_COMMAND_FAILED,
                scope_id,
                json.dumps({"alert_id": alert_id, **failure}),
            )
        )
    try:
        conn = sqlite3.connect(db_path, timeout=5)
        try:
            with conn:
                conn.executemany(
                    "INSERT INTO metrics_events (kind, scope_id, value, detail) "
                    "VALUES (?, ?, 1, ?)",
                    rows,
                )
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        _logger.warning("alerts: the alert_command run could not be recorded", exc_info=True)


def wait_for_commands(timeout: float = 60.0) -> None:
    """Wait for the alert commands in flight (a short-lived CLI calls this before it exits)."""
    deadline = time.monotonic() + timeout
    with _threads_lock:
        pending = list(_threads)
    for thread in pending:
        thread.join(max(0.0, deadline - time.monotonic()))
