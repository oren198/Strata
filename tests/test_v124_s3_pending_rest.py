"""Slice 3: escalation, the flagged marking, the cap and settings, the report and CLI surfaces, and
migration 0034."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from strata import memory_settings as ms
from strata import pending
from strata.migrator import run_migrations
from strata.perspective import compose_perspective
from strata.record_store import PendingNoticeInput, RecordStore

from .lost_directive_world import OLD_TEXT, World, contributor

T0 = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path):  # noqa: ANN001, ANN201
    db = str(tmp_path / "s.db")
    run_migrations(db)
    s = RecordStore(db)
    yield s
    s.close()


def _decline(store: RecordStore, scope: str = "g_a", reason: str = "no") -> str:
    c = store.append_contribution(
        scope_id=scope, content="a proposal", proposed_classification="context",
        subject=None, supersedes=None, contributor=contributor(scope),
    )  # fmt: skip
    store.record_judgment(
        contribution_id=c.id, decision="decline", judged_by="scope-manager",
        pending_notices=[PendingNoticeInput("declined", reason)],
    )  # fmt: skip
    return store.list_pending_notices(scope_id=scope)[0].id


def _age(store: RecordStore, notice_id: str, when: datetime) -> None:
    store._conn.execute(
        "UPDATE pending_notices SET created_at = ? WHERE id = ?",
        (when.strftime("%Y-%m-%d %H:%M:%S"), notice_id),
    )
    store._conn.commit()


def _cfg(tmp_path: Path, text: str) -> Path:
    path = tmp_path / ".strata" / "config.toml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)
    return path


def _read(store, scope="g_a", session="s1", cfg=None, now=T0):  # noqa: ANN001, ANN201
    return pending.build_pending(store, scope, session_id=session, config_path=cfg, now=now)


# -- escalation -----------------------------------------------------------------------------------


def test_an_item_shown_to_three_distinct_sessions_escalates_and_stays_listed(store):
    nid = _decline(store)
    for session in ("s1", "s1", "s2"):  # the same session twice counts once
        block = _read(store, session=session)
        assert "escalated_at" not in block["items"][0]
    assert store.list_pending_escalations() == []
    block = _read(store, session="s3")
    assert "escalated_at" in block["items"][0]
    (row,) = store.list_pending_escalations()
    assert (row["item_id"], row["reason"], row["scope_id"]) == (nid, "sessions", "g_a")
    assert _read(store, session="s4")["items"][0]["id"] == nid  # still listed
    assert len(store.list_pending_escalations()) == 1  # one row per item
    (metric,) = store.list_metric_events(kind="pending_escalation")
    assert metric["detail"]["item_id"] == nid and metric["detail"]["by"] == "sessions"


def test_an_item_open_seven_days_escalates_by_days_with_the_clock_pinned(store):
    nid = _decline(store)
    _age(store, nid, T0 - timedelta(days=6, hours=23))
    assert "escalated_at" not in _read(store)["items"][0]
    _age(store, nid, T0 - timedelta(days=7))
    assert "escalated_at" in _read(store, session="s2")["items"][0]
    assert store.list_pending_escalations()[0]["reason"] == "days"


def test_the_first_threshold_to_be_met_wins(store):
    nid = _decline(store)
    _age(store, nid, T0 - timedelta(days=8))
    for session in ("s1", "s2", "s3"):
        _read(store, session=session)
    (row,) = store.list_pending_escalations()
    assert row["item_id"] == nid and row["reason"] == "days"  # days met on the very first read


def test_an_escalated_item_is_listed_for_the_operator_until_it_is_handled(store):
    nid = _decline(store)
    _age(store, nid, T0 - timedelta(days=9))
    _read(store)
    (row,) = pending.operator_pending(store)
    assert row["item_id"] == nid and row["since"] and row["text"] == "no"
    store.resolve_pending_notice(nid, state="dismissed", note="done")
    assert pending.operator_pending(store) == []


def test_the_held_items_never_escalate_against_the_scope(store):
    c = store.append_contribution(
        scope_id="g_a", content="held", proposed_classification="directive",
        subject=None, supersedes=None, contributor=contributor("g_a"),
    )  # fmt: skip
    store.record_judgment(
        contribution_id=c.id, decision="accept_as_directive", judged_by="scope-manager",
        held_payload="{}",
    )  # fmt: skip
    store._conn.execute("UPDATE judgments SET created_at = '2026-01-01 00:00:00'")
    store._conn.commit()
    block = _read(store)
    assert block["items"][0]["kind"] == "held_review"
    assert "escalated_at" not in block["items"][0] and store.list_pending_escalations() == []


# -- the cap and the settings (two tests each) ----------------------------------------------------


def test_the_cap_shows_the_newest_first_and_counts_the_rest_in_more(store, tmp_path):
    ids = [_decline(store, reason=f"r{i}") for i in range(5)]
    for i, nid in enumerate(ids):
        _age(store, nid, T0 - timedelta(hours=10 - i))
    cfg = _cfg(tmp_path, "[pending]\npending_shown_max = 2\n")
    block = _read(store, cfg=cfg)
    assert (block["count"], block["shown"], block["more"]) == (5, 2, 3)
    assert [i["reason"] for i in block["items"]] == ["r4", "r3"]


def test_pending_shown_max_default_is_twenty_and_zero_shows_all(store, tmp_path):
    assert ms.read(None, ms.PENDING_SHOWN_MAX) == 20
    for i in range(23):
        _decline(store, reason=f"r{i}")
    assert _read(store)["more"] == 3
    block = _read(store, cfg=_cfg(tmp_path, "[pending]\npending_shown_max = 0\n"))
    assert (block["shown"], block["more"]) == (23, 0)


def test_pending_escalate_sessions_default_three_and_a_value_is_honoured(store, tmp_path):
    assert ms.read(None, ms.PENDING_ESCALATE_SESSIONS) == 3
    _decline(store)
    cfg = _cfg(tmp_path, "[pending]\npending_escalate_sessions = 1\n")
    assert "escalated_at" in _read(store, cfg=cfg)["items"][0]


def test_pending_escalate_sessions_zero_never_escalates_by_sessions(store, tmp_path):
    _decline(store)
    cfg = _cfg(tmp_path, "[pending]\npending_escalate_sessions = 0\n")
    for session in ("a", "b", "c", "d", "e"):
        assert "escalated_at" not in _read(store, session=session, cfg=cfg)["items"][0]


def test_pending_escalate_days_default_seven_and_a_value_is_honoured(store, tmp_path):
    assert ms.read(None, ms.PENDING_ESCALATE_DAYS) == 7
    nid = _decline(store)
    _age(store, nid, T0 - timedelta(days=2))
    cfg = _cfg(tmp_path, "[pending]\npending_escalate_days = 2\n")
    assert "escalated_at" in _read(store, cfg=cfg)["items"][0]


def test_pending_escalate_days_zero_never_escalates_by_days(store, tmp_path):
    nid = _decline(store)
    _age(store, nid, T0 - timedelta(days=400))
    cfg = _cfg(tmp_path, "[pending]\npending_escalate_days = 0\n")
    assert "escalated_at" not in _read(store, cfg=cfg)["items"][0]


def test_a_bad_pending_setting_falls_back_to_its_default(tmp_path):
    cfg = _cfg(tmp_path, '[pending]\npending_shown_max = -1\npending_escalate_days = "x"\n')
    assert ms.read(cfg, ms.PENDING_SHOWN_MAX) == 20
    assert ms.read(cfg, ms.PENDING_ESCALATE_DAYS) == 7


# -- the flagged directive -------------------------------------------------------------------------


def test_a_flagged_directive_shows_its_flag_and_still_binds_for_an_inherited_child(tmp_path):
    w = World(tmp_path / "w")
    w.seed()
    w.single([w.retire()])  # the judge's unapplied removal: a proposal, the directive stays
    marks = pending.flagged_marks(w.rs, w.scope_id)
    assert set(marks) == {w.old} and marks[w.old]["reason"] == "the source was wrong"
    assert set(marks[w.old]) == {"proposal_id", "reason", "since"}
    own = compose_perspective(w.scope_id, fleet=w.fleet, summary_store=w.summaries)
    pending.apply_flagged(own, marks)
    (row,) = [
        d
        for layer in own["layers"]
        if layer["relation"] == "self"
        for d in layer["summary"]["directives"]
        if d["id"] == w.old
    ]
    assert row["flagged"] == marks[w.old] and row["content"] == OLD_TEXT  # bytes unchanged
    kid = compose_perspective(f"{w.scope_id}_kid", fleet=w.fleet, summary_store=w.summaries)
    inherited = [
        d
        for layer in kid["layers"]
        if layer.get("binding") and layer["relation"] == "ancestor"
        for d in layer.get("directives", [])
    ]
    assert any(d["id"] == w.old and d["content"] == OLD_TEXT for d in inherited)
    w.close()


def test_a_directive_without_an_open_proposal_carries_no_flagged_key(tmp_path):
    w = World(tmp_path / "w")
    w.seed()
    perspective = compose_perspective(w.scope_id, fleet=w.fleet, summary_store=w.summaries)
    before = json.dumps(perspective, sort_keys=True)
    pending.apply_flagged(perspective, pending.flagged_marks(w.rs, w.scope_id))
    assert json.dumps(perspective, sort_keys=True) == before
    w.close()


# -- the nothing-pending shape --------------------------------------------------------------------


def test_nothing_pending_returns_the_very_same_perspective_object(store):
    perspective = {"layers": [], "scope_id": "g_a"}
    assert pending.build_pending(store, "g_a", session_id="s", config_path=None) is None
    assert pending.with_pending_first(perspective, None) is perspective


def test_a_handled_item_leaves_the_list_and_the_key_disappears(store):
    nid = _decline(store)
    assert pending.with_pending_first({"x": 1}, _read(store))["pending"]["count"] == 1
    store.resolve_pending_notice(nid, state="dismissed", note="r")
    assert _read(store) is None


# -- the stats section ----------------------------------------------------------------------------


def test_the_stats_report_counts_open_by_kind_the_median_age_and_escalations(store):
    a, b = _decline(store, reason="a"), _decline(store, reason="b")
    _age(store, a, T0 - timedelta(days=2))
    _age(store, b, T0 - timedelta(days=4))
    _read(store, now=T0)
    report = pending.pending_report(store, now=T0)
    assert report["open_by_kind"] == {"declined": 2} and report["open_total"] == 2
    assert report["median_open_age_days"] == 3.0 and report["escalated"] == 0
    from strata.metrics import format_memory_report, memory_report

    text = format_memory_report(memory_report(store, since_days=30))
    assert "Pending list" in text and "open 2 (declined 2)" in text


# -- migration 0034 --------------------------------------------------------------------------------


def _tables(db) -> set[str]:  # noqa: ANN001
    with sqlite3.connect(db) as conn:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


NEW_TABLES = {"pending_notices", "pending_shown", "pending_escalations"}


def test_a_fresh_store_ends_at_0034_and_a_second_run_is_a_no_op(tmp_path):
    db = str(tmp_path / "f.db")
    applied = run_migrations(db)
    assert applied[-1] == "0054_keep_context.sql" and _tables(db) >= NEW_TABLES
    assert run_migrations(db) == []


def test_a_123_store_applies_0032_0033_0034_and_keeps_every_row(tmp_path):
    from tests.test_v124_s2_migration import _old_123_store

    db = _old_123_store(tmp_path)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
            "contributor_scope_id, contributor_session_id, contributor_ts) "
            "VALUES ('c_old', 'g_a', 'x', 'context', 'g_a', 's', 't')"
        )
    assert not (NEW_TABLES & _tables(db))
    assert run_migrations(db) == [
        "0032_directive_proposals.sql",
        "0033_metrics_events.sql",
        "0034_pending_list.sql",
        "0035_held_condenses.sql",
        "0036_notice_deliveries.sql",
        "0037_alerts.sql",
        "0038_review_pass.sql",
        "0039_summary_snapshots.sql",
        "0040_restore_requests.sql",
        "0041_context_lines.sql",
        "0042_directive_drops.sql",
        "0043_context_line_drops.sql",
        "0044_contribution_supersedes.sql",
        "0045_review_fingerprints.sql",
        "0046_operator_approved_retire_provenance.sql",
        "0047_summary_scope_flags.sql",
        "0048_attention_settled.sql",
        "0049_note_dismissals.sql",
        "0050_fleet_structure_act_details.sql",
        "0051_engine_versions.sql",
        "0052_skill_edits.sql",
        "0053_review_pass_record.sql",
        "0054_keep_context.sql",
    ]
    assert _tables(db) >= NEW_TABLES and run_migrations(db) == []
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT id, content FROM contributions").fetchall() == [("c_old", "x")]
        conn.execute(
            "INSERT INTO pending_shown (item_id, session_id, scope_id) VALUES ('i','s','g')"
        )


def test_0034_is_one_migration_file_and_adds_only_its_three_tables(tmp_path):
    from strata import migrator

    sql = (migrator._default_migrations_dir() / "0034_pending_list.sql").read_text()
    assert sql.count("CREATE TABLE") == 3
    assert "DROP" not in sql and "ALTER" not in sql  # additive: no existing table is touched
