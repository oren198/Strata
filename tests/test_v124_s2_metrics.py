"""Slice 2 (ADR 0020 D15/D16): the metrics rows, their retention, their reader, and their
failure isolation. A forged client through the real manager and the real record store."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from strata import metrics
from strata.metrics import MetricEvent
from strata.record_store import RecordStore
from strata.scope_manager import ADMIT_NOTHING_STORED_REASON, ScopeManager
from tests.v121_126_support import NEW_RULE, World, directive_answer

pytestmark = pytest.mark.usefixtures("relation_stub")


def _world(tmp_path: Path) -> World:
    return World(tmp_path)


def _rows(world: World, kind: str | None = None) -> list[dict]:
    fresh = RecordStore(world.store.db_path)  # a NEW store instance: nothing in memory
    try:
        return fresh.list_metric_events(kind=kind)
    finally:
        fresh.close()


def _empty_admit() -> dict:
    return {
        "decision": "accept_as_context",
        "reasoning": "ok",
        "directive_ops": [],
        "new_context": None,
    }


# -- one row per kind at its trigger ------------------------------------------------------------


def test_an_applied_directive_op_writes_one_rule_change_row(tmp_path):
    w = _world(tmp_path)
    w.propose(directive_answer([{"op": "append"}]), content=NEW_RULE)
    rows = _rows(w, "rule_change")
    assert len(rows) == 1
    assert rows[0]["scope_id"] == "g_org" and rows[0]["session_id"] == "s_g_org"
    assert rows[0]["detail"] == {
        "op": "append",
        "requester": "g_org",
        "level": "own",
        "contribution_id": None,
    }
    w.close()


def test_a_declined_contribution_writes_no_rule_change(tmp_path):
    w = _world(tmp_path)
    w.propose({"decision": "decline", "reasoning": "no", "directive_ops": [], "new_context": None})
    assert _rows(w, "rule_change") == []
    w.close()


def test_every_persisted_counter_key_is_one_row_readable_by_a_new_store(tmp_path):
    """An empty admit twice rises admit_nothing_stored_reask and _declined: both persist."""
    w = _world(tmp_path)
    outcome = w.propose(_empty_admit(), classification="context", content="A fresh note.")
    assert w.store.get_judgment(outcome.contribution_id).decision == "decline"
    kinds = {r["kind"]: r for r in _rows(w)}
    assert kinds["admit_counts.admit_nothing_stored_reask"]["value"] == 1
    assert kinds["admit_counts.admit_nothing_stored_declined"]["value"] == 1
    assert kinds["admit_counts.admit_nothing_stored_reask"]["scope_id"] == "g_org"
    assert kinds["admit_counts.admit_nothing_stored_reask"]["session_id"] == "s_g_org"
    w.close()


def test_all_counter_dicts_and_keys_are_persisted_as_dict_dot_key():
    manager = ScopeManager(client=object())
    before = metrics.counter_snapshot(manager)
    for name in metrics.COUNTER_DICTS:
        for key in getattr(manager, name):
            getattr(manager, name)[key] += 1
    events = metrics.counter_events(
        before, metrics.counter_snapshot(manager), scope_id="g", session_id="s"
    )
    kinds = {e.kind for e in events}
    assert all(k.split(".")[0] in metrics.COUNTER_DICTS for k in kinds)
    assert {
        "admit_counts.batch_member_nothing_stored",
        "admit_counts.admit_change_withheld_by_gate",
    } <= kinds
    assert len([k for k in kinds if k.startswith("admit_counts.")]) == 7
    assert len(kinds) == sum(len(getattr(manager, n)) for n in metrics.COUNTER_DICTS)
    assert counter_events_empty(manager)


def counter_events_empty(manager) -> bool:
    snap = metrics.counter_snapshot(manager)
    return metrics.counter_events(snap, snap, scope_id=None, session_id=None) == []


def test_the_echo_decline_and_the_judge_proposal_events_come_from_the_final_judgment():
    from strata.fleet_config import Scope
    from strata.record_store import Contribution, ContributorRef
    from strata.scope_manager import RemovalProposal, ScopeManagerJudgment, ungiven_operator_reason

    scope = Scope(id="g_a", name="a", stratum_id="L1")
    contribution = Contribution(
        id="c_1",
        scope_id="g_a",
        content="x",
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=ContributorRef(scope_id="g_a", skill=None, session_id="s_1", ts="t"),
        created_at="t",
    )
    manager = ScopeManager(client=object())
    declined = ScopeManagerJudgment(
        decision="decline", reasoning=ungiven_operator_reason(["op_aaaa1111"]), new_summary=None
    )
    out = manager._with_metric_events(
        declined,
        before=metrics.counter_snapshot(manager),
        scope=scope,
        contributions={"c_1": contribution},
    )
    assert [(e.kind, dict(e.detail)) for e in out.metric_events] == [
        ("echo_decline", {"ids": ["op_aaaa1111"], "contribution_id": "c_1"})
    ]
    proposed = ScopeManagerJudgment(
        decision="accept_as_context",
        reasoning="ok",
        new_summary=None,
        removal_proposals=[RemovalProposal(directive_id="c_old", contribution_id="c_1")],
    )
    out = manager._with_metric_events(
        proposed,
        before=metrics.counter_snapshot(manager),
        scope=scope,
        contributions={"c_1": contribution},
    )
    assert [e.kind for e in out.metric_events] == ["judge_proposal"]
    assert dict(out.metric_events[0].detail) == {"directive_id": "c_old", "contribution_id": "c_1"}


def test_a_judgment_with_nothing_to_count_carries_no_events(tmp_path):
    w = _world(tmp_path)
    w.propose(
        {
            "decision": "accept_as_context",
            "reasoning": "ok",
            "directive_ops": [],
            "new_context": "Org context. More.",
        },
        classification="context",
        content="More.",
    )
    # the scripted judge answers new_context, so the 1.25 fallback row is the only one
    assert [
        r["kind"]
        for r in _rows(w)
        if r["kind"]
        not in {
            metrics.KIND_JUDGMENT_OUTCOME,
            metrics.KIND_CONTEXT_SIZE,
            metrics.KIND_CONTEXT_SHRINK,
            metrics.KIND_OVER_BUDGET_AFTER_REASK,
            metrics.KIND_DAILY_CAP,
            metrics.KIND_MEMORY_HEALTH_DISMISSED,
        }
    ] == ["new_context_fallback"]
    w.close()


# -- the per-read row ---------------------------------------------------------------------------


def _perspective(words_each: list[int]) -> dict:
    return {
        "layers": [
            {
                "relation": "ancestor",
                "directives": [{"content": " ".join("w" for _ in range(n))} for n in words_each],
            },
            {"relation": "self", "summary": {"context": "ignored words here"}},
        ]
    }


def test_the_read_row_counts_the_ancestor_directive_words_shown(tmp_path):
    w = _world(tmp_path)
    metrics.record_read_metrics(
        w.store, _perspective([3, 4]), scope_id="g_web", session_id="s_1", config_path=None
    )
    [row] = _rows(w, "inherited_directive_words")
    assert (row["value"], row["detail"], row["scope_id"], row["session_id"]) == (
        7.0,
        {"ancestors": 1},
        "g_web",
        "s_1",
    )
    w.close()


def test_a_read_on_a_store_with_the_metrics_table_locked_or_missing_returns_unchanged(tmp_path):
    w = _world(tmp_path)
    perspective = _perspective([2])
    before = json.dumps(perspective, sort_keys=True)
    # locked: another connection holds the write lock
    other = sqlite3.connect(w.store.db_path, timeout=0.1)
    other.execute("BEGIN IMMEDIATE")
    try:
        import time

        start = time.monotonic()
        metrics.record_read_metrics(
            w.store, perspective, scope_id="g_web", session_id="s", config_path=None
        )
        assert time.monotonic() - start < 2  # capped wait: a read is never slowed
    finally:
        other.rollback()
        other.close()
    assert json.dumps(perspective, sort_keys=True) == before
    # missing: the table is gone
    conn = sqlite3.connect(w.store.db_path)
    conn.execute("DROP TABLE metrics_events")
    conn.commit()
    conn.close()
    metrics.record_read_metrics(
        w.store, perspective, scope_id="g_web", session_id="s", config_path=None
    )
    assert json.dumps(perspective, sort_keys=True) == before
    w.close()


def test_a_failing_metrics_write_does_not_fail_the_judgment(tmp_path):
    w = _world(tmp_path)
    conn = sqlite3.connect(w.store.db_path)
    conn.execute("DROP TABLE metrics_events")
    conn.commit()
    conn.close()
    outcome = w.propose(directive_answer([{"op": "append"}]), content=NEW_RULE)
    judgment = w.store.get_judgment(outcome.contribution_id)
    assert judgment.decision == "accept_as_directive"  # the judgment and its summary landed
    assert any(d.content == NEW_RULE for d in w.summaries.read("g_org").directives)
    w.close()


# -- retention ----------------------------------------------------------------------------------


def _age(db: str, days: int) -> None:
    conn = sqlite3.connect(db)
    conn.execute("UPDATE metrics_events SET at = datetime('now', ?)", (f"-{days} days",))
    conn.commit()
    conn.close()


def _old_and_new(tmp_path: Path, retention: int):
    w = _world(tmp_path)
    w.store.record_metric_events([MetricEvent("old_kind")], retention_days=0)  # no purge, no stamp
    _age(w.store.db_path, 100)
    return w


def test_old_rows_are_purged_at_a_write(tmp_path):
    w = _old_and_new(tmp_path, retention=90)
    w.store.record_metric_events([MetricEvent("new_kind")], retention_days=90)
    assert [r["kind"] for r in w.store.list_metric_events()] == ["new_kind"]
    w.close()


def test_zero_retention_keeps_everything(tmp_path):
    w = _old_and_new(tmp_path, retention=0)
    w.store.record_metric_events([MetricEvent("new_kind")], retention_days=0)
    assert [r["kind"] for r in w.store.list_metric_events()] == ["old_kind", "new_kind"]
    w.close()


def test_the_purge_runs_at_most_once_an_hour(tmp_path):
    w = _old_and_new(tmp_path, retention=90)
    w.store.record_metric_events([MetricEvent("a")], retention_days=90)  # purges, stamps the hour
    assert [r["kind"] for r in w.store.list_metric_events()] == ["a"]  # old_kind went
    w.store.record_metric_events([MetricEvent("b")], retention_days=90)
    _age(w.store.db_path, 100)  # a and b are old now
    w.store.record_metric_events([MetricEvent("c")], retention_days=90)  # within the hour: no purge
    assert sorted(r["kind"] for r in w.store.list_metric_events()) == ["a", "b", "c"]
    conn = sqlite3.connect(w.store.db_path)
    conn.execute("UPDATE metrics_purge_state SET last_purge_at = datetime('now', '-2 hours')")
    conn.commit()
    conn.close()
    w.store.record_metric_events([MetricEvent("d")], retention_days=90)  # an hour later: purges
    assert [r["kind"] for r in w.store.list_metric_events()] == ["c", "d"]  # c is young
    w.close()


# -- `strata stats memory` ------------------------------------------------------------------------


def test_the_report_totals_per_kind_and_lists_open_alerts(tmp_path):
    w = _world(tmp_path)
    w.store.record_metric_events(
        [MetricEvent("a", scope_id="g_org"), MetricEvent("a", scope_id="g_org", value=2)]
    )
    w.store.record_metric_events([MetricEvent("b", scope_id="g_web")])
    w.store.note_directive_size("g_org", words=450, oldest_ids=["c_1", "c_2"], warn=300, alert=400)
    report = metrics.memory_report(w.store, since_days=30)
    assert {t["kind"]: (t["rows"], t["value"]) for t in report["totals"]} == {
        "a": (2, 3.0),
        "b": (1, 1.0),
        "directive_size_alert": (1, 450.0),
        "directive_size_warn": (1, 450.0),
    }
    assert [
        (a["scope_id"], a["level"], a["words"], a["oldest"]) for a in report["open_size_alerts"]
    ] == [
        ("g_org", "alert", 450, ["c_1", "c_2"]),
        ("g_org", "warn", 450, []),
    ]
    only = metrics.memory_report(w.store, since_days=30, scope_id="g_web")
    assert [t["kind"] for t in only["totals"]] == ["b"] and only["open_size_alerts"] == []
    text = metrics.format_memory_report(report)
    assert "g_org  alert  450 words" in text and "oldest: c_1, c_2" in text
    json.dumps(report)  # --json is this dict
    w.close()


def test_the_cli_prints_text_and_json(tmp_path, monkeypatch, capsys):
    import argparse

    from strata import __main__ as cli
    from strata.stores import EmbeddedStores

    w = _world(tmp_path)
    w.store.record_metric_events([MetricEvent("a", scope_id="g_org")])

    def _open():  # a fresh store each call: the command closes what it opens
        return EmbeddedStores(
            fleet_config=w.fleet,
            record_store=RecordStore(w.store.db_path),
            summary_store=w.summaries,
        )

    monkeypatch.setattr("strata.stores.open_embedded_stores", _open)
    args = argparse.Namespace(since=30, scope=None, json=True)
    assert cli.cmd_stats_memory(args) == 0
    assert json.loads(capsys.readouterr().out)["totals"][0]["kind"] == "a"
    args = argparse.Namespace(since=30, scope="g_nope", json=False)
    assert cli.cmd_stats_memory(args) == 1
    assert "Scope not found" in capsys.readouterr().err
    args = argparse.Namespace(since=30, scope=None, json=False)
    assert cli.cmd_stats_memory(args) == 0
    assert "Memory metrics, last 30 days" in capsys.readouterr().out


_ = (pytest, ADMIT_NOTHING_STORED_REASON)


# -- held ops are not rule changes; a batch carries one row per applied op -----------------------


def test_a_held_directive_change_writes_no_rule_change_row(tmp_path):
    w = World(tmp_path, {"g_org": 1})  # review level 1 holds a judgment that changes directives
    outcome = w.propose(directive_answer([{"op": "append"}]), content=NEW_RULE)
    assert w.store.get_judgment(outcome.contribution_id).disposition == "held"
    assert _rows(w, "rule_change") == []
    w.close()


def test_a_batch_carries_one_rule_change_per_applied_op_with_no_single_session():
    from dataclasses import replace
    from unittest.mock import MagicMock

    from tests.test_scope_manager import (
        CURRENT_SUMMARY,
        NEW_CONTRIBUTION,
        SCOPE,
        SECOND_CONTRIBUTION,
        STRATUM,
        THIRD_CONTRIBUTION,
        _batch_input,
        _fake_response,
    )

    other = replace(
        SECOND_CONTRIBUTION,
        contributor=replace(SECOND_CONTRIBUTION.contributor, session_id="sess_other"),
    )
    client = MagicMock()
    client.messages.create.return_value = _fake_response(_batch_input())
    judgment = ScopeManager(client=client).judge_batch(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=CURRENT_SUMMARY,
        recent_contributions=[],
        new_contributions=[NEW_CONTRIBUTION, other, THIRD_CONTRIBUTION],
    )
    events = [e for e in judgment.metric_events if e.kind == "rule_change"]
    assert sorted(e.detail["contribution_id"] for e in events) == sorted(
        [NEW_CONTRIBUTION.id, other.id]
    )
    assert all(e.detail["op"] == "append" and e.detail["level"] == "own" for e in events)
    assert all(e.session_id is None for e in events)  # two sessions: no single owner
