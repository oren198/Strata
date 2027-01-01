"""Slice 6: migration 0038 adds ``review_reports``, ``review_passes`` and ``review_pass_acts``;
nothing else changes."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from strata import migrator
from strata.migrator import run_migrations

TABLES = {"review_reports", "review_passes", "review_pass_acts"}


def _tables(db: str) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_0038_applies_on_a_fresh_store_and_twice_is_a_no_op(tmp_path: Path) -> None:
    db = str(tmp_path / "fresh.db")
    assert run_migrations(db)[-1] == "0054_keep_context.sql"
    assert _tables(db) >= TABLES and run_migrations(db) == []


def test_0038_adds_the_tables_over_a_0037_store_and_keeps_its_rows(tmp_path: Path) -> None:
    package = Path(migrator.__file__).parent / "_migrations"
    old = tmp_path / "m"
    old.mkdir()
    for f in sorted(package.glob("*.sql")):
        if f.name < "0038":
            shutil.copy(f, old / f.name)
    db = str(tmp_path / "old.db")
    assert run_migrations(db, migrations_dir=old)[-1] == "0037_alerts.sql"
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO metrics_events (kind) VALUES ('keep_me')")
        conn.execute("INSERT INTO alerts (id, scope_id, trigger) VALUES ('al_1', 'g_a', 't')")
    assert run_migrations(db) == [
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
        assert conn.execute("SELECT COUNT(*) FROM metrics_events").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM review_passes").fetchone()[0] == 0


def test_only_one_pass_can_be_running(tmp_path: Path) -> None:
    db = str(tmp_path / "a.db")
    run_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO review_passes (id, started_at, trigger) VALUES ('p1', 't', 'manual')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO review_passes (id, started_at, trigger) VALUES ('p2', 't', 'manual')"
            )
        conn.execute("UPDATE review_passes SET finished_at = 'x' WHERE id = 'p1'")
        conn.execute(
            "INSERT INTO review_passes (id, started_at, trigger) VALUES ('p2', 't', 'manual')"
        )


def test_the_trigger_is_checked(tmp_path: Path) -> None:
    db = str(tmp_path / "b.db")
    run_migrations(db)
    with sqlite3.connect(db) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO review_passes (id, started_at, trigger) VALUES ('p', 't', 'cron')"
        )


def test_the_report_and_act_tables_take_rows(tmp_path: Path) -> None:
    db = str(tmp_path / "c.db")
    run_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO review_reports (id, pass_id, recipient_scope, kind, item_ids_json) "
            "VALUES ('rr1', 'p', 'g_org', 'sibling_clash', '[]')"
        )
        conn.execute("INSERT INTO review_pass_acts (id, action, every) VALUES ('a1', 'enable', 5)")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO review_pass_acts (id, action) VALUES ('a2', 'explode')")
