"""1.24.0 slice 4: migration 0036 keeps every row (change_events is REBUILT), adds the new
columns as NULL, admits directive_restored; a judged retirement restores to identical bytes; a
declared-notice hold is escalated by being read, with no retry."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from strata.migrator import run_migrations

_MIGRATIONS = Path(__file__).resolve().parents[1] / "src" / "strata" / "_migrations"

OLD_KINDS = (
    "published",
    "amended",
    "withdrawn",
    "directive_appended",
    "directive_superseded",
    "directive_retired",
    "directive_unspliced",
    "operator_directive_changed",
    "claim_corrected",
    "claim_superseded",
    "claim_restored",
    "channel_removed",
    "chain_changed",
)


def _db_at_0035(tmp_path: Path) -> str:
    scratch = tmp_path / "through_0035"
    scratch.mkdir()
    for f in sorted(_MIGRATIONS.glob("*.sql")):
        if f.name < "0036":
            (scratch / f.name).write_bytes(f.read_bytes())
    db = str(tmp_path / "strata.db")
    run_migrations(db, migrations_dir=scratch)
    return db


def _seed(db: str) -> None:
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(
        "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
        "contributor_scope_id, contributor_skill, contributor_session_id, contributor_ts) "
        "VALUES ('c_1', 'g_a', 'x', 'context', 'g_a', 'eng', 's1', '2026-01-01T00:00:00Z')"
    )
    for n, kind in enumerate(OLD_KINDS):
        conn.execute(
            "INSERT INTO change_events (id, change_id, contribution_id, scope_id, source_scope_id, "
            "item_id, kind, before, after, hop, processed_at, created_at, self_notice, shown_at, "
            "claim_id) VALUES (?, ?, 'c_1', ?, 'g_src', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"ce_{n:02d}",
                f"ch_{n}",
                f"g_{n % 3}",
                f"item_{n}",
                kind,
                f"before {n}",
                f"after {n}",
                n % 4,
                None if n % 2 else f"2026-02-{n + 1:02d} 10:00:00",
                f"2026-01-{n + 1:02d} 09:00:00",
                n % 2,
                f"2026-03-{n + 1:02d} 11:00:00" if n % 3 == 0 else None,
                f"claim_{n}" if kind.startswith("claim_") else None,
            ),
        )
    for n in range(3):
        conn.execute(
            "INSERT INTO retirements (id, scope_id, directive_id, retired_by, reason, "
            "changed_circumstance, kind, notice, actor_session_id, cause) "
            "VALUES (?, 'g_a', ?, 'scope-manager', 'r', 'circ', 'currency', 'a notice', 's1', "
            "'act')",
            (f"ret_{n}", f"c_dir_{n}"),
        )
    conn.commit()
    conn.close()


def _snapshot(db: str, table: str, columns: list[str]) -> list[tuple]:
    conn = sqlite3.connect(db)
    try:
        return conn.execute(f"SELECT {', '.join(columns)} FROM {table} ORDER BY id").fetchall()
    finally:
        conn.close()


def _columns(db: str, table: str) -> list[str]:
    conn = sqlite3.connect(db)
    try:
        return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    finally:
        conn.close()


def test_0036_keeps_every_change_event_and_retirement_and_adds_null_columns(tmp_path: Path) -> None:
    db = _db_at_0035(tmp_path)
    _seed(db)
    ev_cols = _columns(db, "change_events")
    ret_cols = _columns(db, "retirements")
    events_before = _snapshot(db, "change_events", ev_cols)
    retirements_before = _snapshot(db, "retirements", ret_cols)
    assert len(events_before) == len(OLD_KINDS) and len(retirements_before) == 3

    assert run_migrations(db) == [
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

    assert _columns(db, "change_events") == ev_cols  # same columns, same order
    assert _snapshot(db, "change_events", ev_cols) == events_before  # every cell identical
    assert _snapshot(db, "retirements", ret_cols) == retirements_before
    new_cols = ["directive_json", "restored_at", "restored_by"]
    assert _columns(db, "retirements") == [*ret_cols, *new_cols]
    assert _snapshot(db, "retirements", new_cols) == [(None, None, None)] * 3

    conn = sqlite3.connect(db)
    conn.execute("PRAGMA foreign_keys = ON")
    indexes = {r[1] for r in conn.execute("PRAGMA index_list(change_events)")}
    assert {"idx_change_events_scope_pending", "idx_change_events_change"} <= indexes
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    for n, kind in enumerate((*OLD_KINDS, "directive_restored")):
        conn.execute(  # every old kind and the new one are accepted
            "INSERT INTO change_events (id, change_id, contribution_id, scope_id, item_id, kind) "
            "VALUES (?, 'ch_x', 'c_1', 'g_a', 'i', ?)",
            (f"ce_new_{n}", kind),
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO change_events (id, change_id, contribution_id, scope_id, item_id, kind) "
            "VALUES ('ce_bad', 'ch_x', 'c_1', 'g_a', 'i', 'not_a_kind')"
        )
    conn.execute(
        "INSERT INTO notice_deliveries (change_event_id, session_id) VALUES ('ce_00', 's')"
    )
    with pytest.raises(sqlite3.IntegrityError):  # one row per (event, session)
        conn.execute(
            "INSERT INTO notice_deliveries (change_event_id, session_id) VALUES ('ce_00', 's')"
        )
    conn.close()


# -- a judged retirement keeps the bytes -------------------------------------------------------


def test_a_judged_retirement_restores_to_identical_bytes() -> None:
    import tempfile

    from strata.forgetting import restore_directive
    from tests.lost_directive_world import World, contributor

    world = World(Path(tempfile.mkdtemp()) / "w")
    try:
        directive_id = world.seed()
        before = next(d for d in world._directives() if d.id == directive_id)
        world.single([world.retire()], name_removal=True)
        assert directive_id not in [d.id for d in world._directives()]
        retirement = world.rs.retirement_for_directive(directive_id)
        assert retirement is not None and retirement.retired_by == "scope-manager"
        assert world.rs.retired_directive_json(retirement.id) is not None  # the snapshot is stored
        actor = contributor(world.scope_id)
        restore_directive(
            directive_id,
            "The retirement was wrong.",
            actor,
            fleet=world.fleet,
            record_store=world.rs,
            summary_store=world.summaries,
        )
        after = next(d for d in world._directives() if d.id == directive_id)
        assert after.model_dump() == before.model_dump()
    finally:
        world.close()


# -- escalation is derived at read time ---------------------------------------------------------


def test_an_overdue_hold_is_escalated_by_reading_it_with_no_retry() -> None:
    import tempfile
    from datetime import UTC, datetime, timedelta

    from strata import notices, pending, review
    from strata.app import JudgeUnavailable
    from tests.test_v124_s4_declared import NOTE, _context_with_note, _declare
    from tests.v124_2c_support import CondenseWorld, condensed, resp

    w = CondenseWorld(Path(tempfile.mkdtemp()) / "w")
    try:
        w.directive_id = w.seed()
        note = _declare(w, content=NOTE)
        _context_with_note(w)
        w.condense_script = [resp(condensed(400, dropped=(note.id,)))]
        with pytest.raises(JudgeUnavailable):
            w.contribute()  # the hold; this is the ONLY attempt
        (held,) = w.rs.list_held_condenses(scope_id=w.scope_id, disposition="held")
        now = datetime.now(tz=UTC)
        young = notices.overdue_holds(w.rs, now=now + timedelta(days=6))
        assert young == []
        overdue = notices.overdue_holds(w.rs, now=now + timedelta(days=8))
        assert [r["item_id"] for r in overdue] == [held.id]
        assert overdue[0]["reason"] == "days" and overdue[0]["kind"] == "held_condense"
        # the three read surfaces
        listed = review.list_held(
            record_store=w.rs, scope_id=w.scope_id, now=now + timedelta(days=8)
        )
        assert "ESCALATED" in listed.items[0].summary
        young_list = review.list_held(
            record_store=w.rs, scope_id=w.scope_id, now=now + timedelta(days=6)
        )
        assert "ESCALATED" not in young_list.items[0].summary
        later = now + timedelta(days=8)
        rows = pending.operator_pending(w.rs, scope_id=w.scope_id, now=later)
        assert [r["item_id"] for r in rows] == [held.id]
        report = pending.pending_report(w.rs, scope_id=w.scope_id, now=later)
        assert report["escalated"] == 1
        # once the readers are acked the hold is no longer escalated
        from tests.test_v124_s4_declared import _ack

        _ack(w)
        assert notices.overdue_holds(w.rs, now=now + timedelta(days=30)) == []
    finally:
        w.close()
