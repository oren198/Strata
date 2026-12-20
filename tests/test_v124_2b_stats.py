"""Slice 2b: `strata stats memory` per-scope section, --json fields, derived pending ages."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from strata.metrics import format_memory_report, memory_report

from .lost_directive_world import contributor
from .v124_2b_support import OutcomeWorld, answer, resp

NOW = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def w(tmp_path):  # noqa: ANN001, ANN201
    world = OutcomeWorld(tmp_path / "w")  # no seed: the record starts empty
    yield world
    world.close()


def _row(w, kind, at, detail, scope=None):  # noqa: ANN001, ANN202
    conn = sqlite3.connect(w.db)
    conn.execute(
        "INSERT INTO metrics_events (kind, scope_id, value, detail, at) VALUES (?, ?, 1, ?, ?)",
        (kind, scope or w.scope_id, json.dumps(detail), at),
    )
    conn.commit()
    conn.close()


def _stamp_of(delta: timedelta) -> str:
    return (NOW - delta).strftime("%Y-%m-%d %H:%M:%S")


def _record(w, what, age, scope=None):  # noqa: ANN001, ANN202
    """One contribution with a verdict (``what`` a decision) or a failed attempt (an error class),
    its record rows stamped *age* before NOW."""
    owner = scope or w.scope_id
    c = w.rs.append_contribution(
        scope_id=owner, content=f"c {what} {age}", proposed_classification="context",
        subject=None, supersedes=None, contributor=contributor(owner),
    )  # fmt: skip
    at = _stamp_of(age)
    if what in ("accept_as_context", "decline"):
        w.rs.record_judgment(contribution_id=c.id, decision=what, judged_by="scope-manager")
    else:
        w.rs.record_judgment_attempt(
            contribution_id=c.id, error_class=what, message="m", outcome="judge_failed"
        )
    conn = w.rs._conn  # noqa: SLF001
    conn.execute("UPDATE contributions SET created_at = ? WHERE id = ?", (at, c.id))
    conn.execute("UPDATE judgments SET created_at = ? WHERE contribution_id = ?", (at, c.id))
    conn.execute(
        "UPDATE judgment_attempts SET attempted_at = ? WHERE contribution_id = ?", (at, c.id)
    )
    conn.commit()
    return c


def _clear(w):  # noqa: ANN001, ANN202
    conn = sqlite3.connect(w.db)
    conn.execute("DELETE FROM metrics_events")
    conn.commit()
    conn.close()


def _stamp(delta: timedelta) -> str:
    return (NOW - delta).strftime("%Y-%m-%d %H:%M:%S")


def test_the_per_scope_section_has_last_success_failures_waiting_and_context(w):
    _clear(w)
    _record(w, "accept_as_context", timedelta(days=3))
    _record(w, "JudgeOutputTruncated", timedelta(days=2))
    _record(w, "JudgeOutputTruncated", timedelta(days=1))
    _record(w, "RuntimeError", timedelta(hours=1))
    _row(w, "context_size", _stamp(timedelta(days=3)), {"words": 480, "budget": 500, "over": False})
    _row(w, "context_size", _stamp(timedelta(days=2)), {"words": 520, "budget": 500, "over": True})
    _row(w, "context_size", _stamp(timedelta(days=1)), {"words": 530, "budget": 500, "over": True})
    scope = memory_report(w.rs, since_days=30, now=NOW)["scopes"][w.scope_id]
    assert scope["last_success_age_seconds"] == 3 * 86400
    assert scope["failures_since_success"] == {"JudgeOutputTruncated": 2, "RuntimeError": 1}
    assert (scope["context_words"], scope["context_budget"]) == (530, 500)
    assert scope["over_budget_streak"] == 2
    assert "waiting" in scope


def test_the_streak_resets_on_a_fitting_write(w):
    _clear(w)
    for days, over in ((3, True), (2, False), (1, True)):
        _row(
            w,
            "context_size",
            _stamp(timedelta(days=days)),
            {"words": 1, "budget": 500, "over": over},
        )
    assert (
        memory_report(w.rs, since_days=30, now=NOW)["scopes"][w.scope_id]["over_budget_streak"] == 1
    )


def test_json_carries_the_same_fields_and_text_names_the_scope(w):
    _record(w, "X", timedelta(days=1))
    report = memory_report(w.rs, since_days=30, now=NOW)
    assert json.loads(json.dumps(report))["scopes"][w.scope_id]["failures_since_success"] == {
        "X": 1
    }
    out = format_memory_report(report)
    assert w.scope_id in out and "last success" in out and "X 1" in out


def test_a_scope_that_never_succeeded_says_so(w):
    _clear(w)
    _row(
        w, "judgment_outcome", _stamp(timedelta(days=1)), {"outcome": "failed", "error_class": "X"}
    )
    scope = memory_report(w.rs, since_days=30, now=NOW)["scopes"][w.scope_id]
    assert scope["last_success_at"] is None and scope["last_success_age_seconds"] is None


def test_waiting_contributions_are_bucketed_by_age_with_the_clock_pinned(w):
    ages = {"<1h": 30, "<1d": 5 * 3600, "<7d": 3 * 86400, "older": 20 * 86400}
    conn = w.rs._conn  # noqa: SLF001 — one connection: the store holds the write lock
    for i, (_, seconds) in enumerate(ages.items()):
        c = w.rs.append_contribution(
            scope_id=w.scope_id, content=f"wait {i}", proposed_classification="context",
            subject=None, supersedes=None, contributor=contributor(w.scope_id),
        )  # fmt: skip
        conn.execute(
            "UPDATE contributions SET created_at = ? WHERE id = ?",
            ((NOW - timedelta(seconds=seconds)).strftime("%Y-%m-%d %H:%M:%S"), c.id),
        )
    conn.commit()
    report = memory_report(w.rs, since_days=30, scope_id=w.scope_id, now=NOW)
    assert report["pending_ages"]["waiting"] == {"<1h": 1, "<1d": 1, "<7d": 1, "older": 1}
    assert report["scopes"][w.scope_id]["waiting"] == 4


def test_failed_contributions_are_counted_by_error_class(w):
    w.fail(2)
    w.script = [resp(answer("accept_as_context"))]
    w.contribute()
    report = memory_report(w.rs, since_days=30, now=datetime.now(UTC))
    assert report["pending_ages"]["failed_by_class"] == {"RuntimeError": 2}


def test_the_scope_filter_limits_the_section(w):
    _record(w, "X", timedelta(days=1))
    _record(w, "Y", timedelta(days=1), scope="g_other")
    only = memory_report(w.rs, since_days=30, scope_id=w.scope_id, now=NOW)["scopes"]
    assert set(only) == {w.scope_id}
