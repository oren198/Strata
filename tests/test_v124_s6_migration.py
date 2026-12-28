"""Slice 5a: migration 0037 adds ``alerts`` and ``alert_eval_state``; nothing else changes."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from strata.migrator import run_migrations


def _tables(db: str) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_0037_applies_on_a_fresh_store_and_twice_is_a_no_op(tmp_path: Path) -> None:
    db = str(tmp_path / "fresh.db")
    assert run_migrations(db)[-1] == "0054_keep_context.sql"
    assert {"alerts", "alert_eval_state"} <= _tables(db)
    assert run_migrations(db) == []


def test_0037_adds_the_tables_over_a_0036_store_and_keeps_its_rows(tmp_path: Path) -> None:
    import shutil

    from strata import migrator

    package = Path(migrator.__file__).parent / "_migrations"
    old = tmp_path / "m"
    old.mkdir()
    for f in sorted(package.glob("*.sql")):
        if f.name < "0037":
            shutil.copy(f, old / f.name)
    db = str(tmp_path / "old.db")
    assert run_migrations(db, migrations_dir=old)[-1] == "0036_notice_deliveries.sql"
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO metrics_events (kind) VALUES ('keep_me')")
    assert run_migrations(db) == [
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
    with sqlite3.connect(db) as conn:
        assert (
            conn.execute("SELECT COUNT(*) FROM metrics_events WHERE kind='keep_me'").fetchone()[0]
            == 1
        )
        assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 0


def _insert(conn: sqlite3.Connection, ident: str, scope: str | None, trigger: str = "t") -> None:
    conn.execute(
        "INSERT INTO alerts (id, scope_id, trigger) VALUES (?, ?, ?)", (ident, scope, trigger)
    )


def test_one_open_alert_per_scope_and_trigger_including_fleet_wide(tmp_path: Path) -> None:
    db = str(tmp_path / "a.db")
    run_migrations(db)
    with sqlite3.connect(db) as conn:
        _insert(conn, "al_1", "g_a")
        with pytest.raises(sqlite3.IntegrityError):
            _insert(conn, "al_2", "g_a")
        _insert(conn, "al_3", None)
        with pytest.raises(sqlite3.IntegrityError):
            _insert(conn, "al_4", None)  # two OPEN fleet-wide alerts of one trigger
        conn.execute("UPDATE alerts SET state='closed' WHERE id='al_1'")
        _insert(conn, "al_5", "g_a")  # the old one is closed: a new opening is fine


def test_the_state_is_checked_and_the_defaults_are_set(tmp_path: Path) -> None:
    db = str(tmp_path / "s.db")
    run_migrations(db)
    with sqlite3.connect(db) as conn:
        _insert(conn, "al_1", "g_a")
        state, count, first, detail = conn.execute(
            "SELECT state, count, first_seen, detail_json FROM alerts"
        ).fetchone()
        assert (state, count, detail) == ("open", 1, "{}") and first
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE alerts SET state='weird'")
