"""Slice 2: migration 0033 (the metrics and size-state tables) on a fresh and a 1.23 store."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

from strata.migrator import run_migrations

PACKAGE_MIGRATIONS = Path(__file__).parent.parent / "src" / "strata" / "_migrations"
NEW_TABLES = {"metrics_events", "metrics_purge_state", "directive_size_state"}


def _tables(db: str) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _old_123_store(tmp_path: Path) -> str:
    """A 1.23 store: every migration before 0032 (1.24's first)."""
    old = tmp_path / "old_migrations"
    old.mkdir()
    for sql in sorted(PACKAGE_MIGRATIONS.glob("*.sql")):
        if sql.name < "0032":
            shutil.copy(sql, old / sql.name)
    db = str(tmp_path / "old.db")
    run_migrations(db, migrations_dir=old)
    return db


def test_0033_applies_on_a_fresh_store_and_twice_is_a_no_op(tmp_path):
    db = str(tmp_path / "fresh.db")
    applied = run_migrations(db)
    assert applied[-1] == "0054_keep_context.sql"
    assert _tables(db) >= NEW_TABLES
    assert run_migrations(db) == []


def test_0033_applies_on_a_123_store_and_keeps_every_row(tmp_path):
    db = _old_123_store(tmp_path)
    assert not (NEW_TABLES & _tables(db))
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
            "contributor_scope_id, contributor_session_id, contributor_ts) "
            "VALUES ('c_old', 'g_a', 'x', 'context', 'g_a', 's', 't')"
        )

    def _rows() -> list[tuple]:
        with sqlite3.connect(db) as conn:
            return conn.execute("SELECT id, scope_id, content FROM contributions").fetchall()

    before = _rows()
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
    assert _tables(db) >= NEW_TABLES
    assert _rows() == before
    assert run_migrations(db) == []
    with sqlite3.connect(db) as conn:  # the new tables accept rows
        conn.execute("INSERT INTO metrics_events (kind) VALUES ('k')")
        conn.execute(
            "INSERT INTO directive_size_state (scope_id, level, above) VALUES ('g_a', 'warn', 1)"
        )


def test_0033_is_the_only_slice_2_migration_in_the_package():
    names = sorted(p.name for p in PACKAGE_MIGRATIONS.glob("*.sql"))
    assert names[-1] == "0054_keep_context.sql"
    assert len([n for n in names if n >= "0033"]) == 22
