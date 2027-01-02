"""Migration 0031 and the 'judge_proposal' ground of ``retirement_candidates`` (ADR 0020 D1).

A removal the judge proposed and the authority did not ask for is filed as a candidate row. It
shows through the same surfaces as every other candidate, and the SQL recompute never touches it.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

import strata
from strata.fleet_config import FleetConfig
from strata.forgetting import compute_retirement_candidates, dismiss_candidate
from strata.forgetting_surface import present_candidate
from strata.migrator import run_migrations
from strata.record_store import ContributorRef, RecordStore
from strata.summary_store import Directive, ScopeSummary, SummaryStore

PACKAGE_MIGRATIONS = Path(strata.__file__).parent / "_migrations"


def _old_db(tmp_path: Path) -> str:
    """A store at migration 0030, the version before judge proposals."""
    old = tmp_path / "old_migrations"
    old.mkdir()
    for sql in sorted(PACKAGE_MIGRATIONS.glob("*.sql")):
        if sql.name < "0031":
            shutil.copy(sql, old / sql.name)
    db = str(tmp_path / "old.db")
    run_migrations(db, migrations_dir=old)
    return db


def _insert(conn: sqlite3.Connection, ident: str, ground: str, state: str = "open") -> None:
    conn.execute(
        "INSERT INTO retirement_candidates (id, directive_id, scope_id, ground, evidence_ids, "
        "state, note) VALUES (?, ?, 'g_a', ?, '[\"c_e1\"]', ?, 'a note')",
        (ident, f"c_{ident}", ground, state),
    )


# -- the migration -----------------------------------------------------------------------------


def test_an_old_store_opens_with_its_candidate_rows_intact_and_accepts_the_new_ground(
    tmp_path,
) -> None:  # noqa: ANN001
    db = _old_db(tmp_path)
    with sqlite3.connect(db) as conn:
        _insert(conn, "r1", "age")
        _insert(conn, "r2", "date_near", state="dismissed")
        with pytest.raises(sqlite3.IntegrityError):  # the old CHECK refuses the new ground
            _insert(conn, "r3", "judge_proposal")
    before = _rows(db)
    assert run_migrations(db) == [
        "0031_judge_proposal.sql",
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
    assert _rows(db) == before  # every old row carried across verbatim
    with sqlite3.connect(db) as conn:
        _insert(conn, "r3", "judge_proposal")  # accepted now
        with pytest.raises(sqlite3.IntegrityError):
            _insert(conn, "r4", "not_a_ground")  # an unknown ground is still refused
        with pytest.raises(sqlite3.IntegrityError):  # one OPEN row per (directive, ground)
            conn.execute(
                "INSERT INTO retirement_candidates (id, directive_id, scope_id, ground) "
                "VALUES ('dup', 'c_r3', 'g_a', 'judge_proposal')"
            )


def test_the_two_indexes_survive_the_rewrite(tmp_path) -> None:  # noqa: ANN001
    db = str(tmp_path / "s.db")
    run_migrations(db)
    with sqlite3.connect(db) as conn:
        names = {r[1] for r in conn.execute("PRAGMA index_list(retirement_candidates)")}
    assert {"idx_retirement_candidates_scope", "idx_retirement_candidates_open"} <= names


def _rows(db: str) -> list[tuple]:
    with sqlite3.connect(db) as conn:
        return conn.execute(
            "SELECT id, directive_id, scope_id, ground, evidence_ids, opened_at, state, "
            "dismissed_until, note FROM retirement_candidates ORDER BY id"
        ).fetchall()


# -- the row ------------------------------------------------------------------------------------


@pytest.fixture
def store(tmp_path) -> RecordStore:  # noqa: ANN001
    db = str(tmp_path / "s.db")
    run_migrations(db)
    return RecordStore(db)


def test_a_proposal_row_carries_the_contribution_and_the_judges_reason(store) -> None:  # noqa: ANN001
    row = store.open_retirement_candidate(
        directive_id="c_old",
        scope_id="g_a",
        ground="judge_proposal",
        evidence_ids=["c_new"],
        note="The release moved to Fridays.",
    )
    assert row is not None
    assert row.ground == "judge_proposal" and row.state == "open"
    assert json.loads(row.evidence_ids) == ["c_new"]
    assert row.note == "The release moved to Fridays."


def test_a_second_proposal_on_the_same_open_directive_is_not_a_second_row(store) -> None:  # noqa: ANN001
    kwargs = {"directive_id": "c_old", "scope_id": "g_a", "ground": "judge_proposal"}
    assert store.open_retirement_candidate(**kwargs, evidence_ids=["c_1"], note="a") is not None
    assert store.open_retirement_candidate(**kwargs, evidence_ids=["c_2"], note="b") is None
    assert len(store.list_retirement_candidates(scope_id="g_a")) == 1


def test_the_note_is_optional_for_the_other_grounds(store) -> None:  # noqa: ANN001
    row = store.open_retirement_candidate(directive_id="c_x", scope_id="g_a", ground="age")
    assert row is not None and row.note is None


def test_a_proposal_shows_with_its_note_and_is_not_labelled_prompt_only(store) -> None:  # noqa: ANN001
    row = store.open_retirement_candidate(
        directive_id="c_old", scope_id="g_a", ground="judge_proposal", note="why"
    )
    shown = present_candidate(row)
    assert shown["ground"] == "judge_proposal" and shown["display"] == "why"


def test_the_authority_can_dismiss_a_proposal_like_any_candidate(store) -> None:  # noqa: ANN001
    row = store.open_retirement_candidate(
        directive_id="c_old", scope_id="g_a", ground="judge_proposal", note="why"
    )
    actor = ContributorRef(scope_id="g_a", skill=None, session_id="sess_a", ts="t")
    dismiss_candidate(row.id, reason="still right", days=30, actor=actor, record_store=store)
    assert store.get_retirement_candidate(row.id).state == "dismissed"


# -- the SQL recompute leaves it alone ------------------------------------------------------------


def test_the_recompute_never_touches_a_proposal_row(tmp_path, store) -> None:  # noqa: ANN001
    summaries = SummaryStore(str(tmp_path / "summaries"))
    summaries.write(
        "g_a",
        ScopeSummary(
            scope_id="g_a",
            directives=[
                Directive(
                    id="c_old",
                    content="old rule",
                    subject=None,
                    source_scope_id="g_a",
                    source_skill=None,
                    created_at="2020-01-01T00:00:00+00:00",  # old enough for age and disuse
                )
            ],
            context="",
            updated_at=datetime.now(UTC).isoformat(),
        ),
    )
    proposal = store.open_retirement_candidate(
        directive_id="c_old",
        scope_id="g_a",
        ground="judge_proposal",
        evidence_ids=["c_new"],
        note="proposed",
    )
    opened = compute_retirement_candidates(
        "g_a", record_store=store, summary_store=summaries, force=True
    )
    assert {c.ground for c in opened} == {"age", "disuse"}  # its own grounds, nothing else
    after = store.get_retirement_candidate(proposal.id)
    assert after == proposal  # byte for byte: not changed, not closed
    compute_retirement_candidates("g_a", record_store=store, summary_store=summaries, force=True)
    assert store.get_retirement_candidate(proposal.id) == proposal


_ = FleetConfig  # (kept importable for the fleet-bound tests in the gate file)
