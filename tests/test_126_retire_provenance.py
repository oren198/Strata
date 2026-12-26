"""1.26: a retirement that enacted an approved retirement request records ``operator-approved``,
also when it was written before that value existed. No other retirement changes."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from strata.migrator import run_migrations
from tests.test_upgrade_from_1241 import IDS, MIGRATIONS, unpack

APPROVED = IDS["ovens_approved_retire"]


def _provenance(db: str) -> dict[str, str]:
    with sqlite3.connect(db) as conn:
        return dict(conn.execute("SELECT id, retired_by FROM retirements"))


def _table(db: str) -> list[tuple]:
    """Every retirement row, every column."""
    with sqlite3.connect(db) as conn:
        return conn.execute("SELECT * FROM retirements ORDER BY id").fetchall()


def _enacted(db: str) -> str:
    """The one retirement the fixture's approved request wrote."""
    with sqlite3.connect(db) as conn:
        (row,) = conn.execute(
            "SELECT id FROM retirements WHERE directive_id = ?", (APPROVED,)
        ).fetchall()
    return row[0]


def _before_this_migration(root: Path) -> str:
    """The 1.24.1 store, migrated up to but not including this migration."""
    db = unpack(root)
    upto = root / "upto"
    upto.mkdir()
    for path in MIGRATIONS.glob("*.sql"):
        if path.name < "0046":
            shutil.copy(path, upto)
    run_migrations(db, migrations_dir=upto)
    return db


def _edit(db: str, sql: str, *args: object) -> None:
    with sqlite3.connect(db) as conn:
        conn.execute(sql, args)


def _another_retirement(db: str, *, at: str) -> str:
    """A second retirement of the same directive by the same session with the same words."""
    with sqlite3.connect(db) as conn:
        columns = [r[1] for r in conn.execute("PRAGMA table_info(retirements)")]
        picked = ", ".join(
            {"id": "'ret_own'", "created_at": "?", "intent_id": "NULL"}.get(c, c) for c in columns
        )
        conn.execute(
            f"INSERT INTO retirements ({', '.join(columns)}) "  # noqa: S608
            f"SELECT {picked} FROM retirements WHERE directive_id = ?",
            (at, APPROVED),
        )
    return "ret_own"


def test_the_approved_retirement_of_a_1241_store_is_the_only_row_that_changes(
    tmp_path: Path,
) -> None:
    db = unpack(tmp_path)
    before = _provenance(db)
    row = _enacted(db)
    assert before[row] == "scope-session"
    assert list(before.values()).count("scope-session") > 1  # the session's own retires too
    run_migrations(db)
    assert _provenance(db) == {**before, row: "operator-approved"}
    assert run_migrations(db) == []


@pytest.mark.parametrize(
    "change",
    [
        "DELETE FROM review_acts WHERE item_id LIKE 'rr_%'",
        "UPDATE review_acts SET action = 'reject' WHERE item_id LIKE 'rr_%'",
        "UPDATE review_acts SET reason = 'already enacted; recorded the approval' "
        "WHERE item_id LIKE 'rr_%'",
        "UPDATE retirement_requests SET disposition = 'rejected' WHERE disposition = 'approved'",
        "UPDATE retirement_requests SET actor_session_id = 's-other' "
        "WHERE disposition = 'approved'",
        "UPDATE retirement_requests SET notice = 'Other words.' WHERE disposition = 'approved'",
        "UPDATE retirements SET created_at = '2026-11-11 14:05:54' "
        "WHERE directive_id = (SELECT directive_id FROM retirement_requests "
        "WHERE disposition = 'approved')",
        "UPDATE retirements SET created_at = '2026-11-11 14:05:58' "
        "WHERE directive_id = (SELECT directive_id FROM retirement_requests "
        "WHERE disposition = 'approved')",
    ],
    ids=[
        "no approval",
        "rejected act",
        "the session had already retired it",
        "request not approved",
        "another session",
        "other words",
        "retired before it was asked",
        "retired after the approval",
    ],
)
def test_a_retirement_the_approval_did_not_write_is_left_alone(tmp_path: Path, change: str) -> None:
    db = _before_this_migration(tmp_path)
    _edit(db, change)
    before = _table(db)
    run_migrations(db)
    assert _table(db) == before


def test_a_store_with_no_approved_request_is_unchanged(tmp_path: Path) -> None:
    db = _before_this_migration(tmp_path)
    _edit(db, "DELETE FROM retirements WHERE directive_id = ?", APPROVED)
    _edit(db, "DELETE FROM retirement_requests WHERE disposition = 'approved'")
    before = _table(db)
    assert before  # the session's own retirements are still there
    run_migrations(db)
    assert _table(db) == before


def test_the_sessions_own_later_retire_keeps_its_provenance(tmp_path: Path) -> None:
    db = _before_this_migration(tmp_path)
    row = _enacted(db)
    own = _another_retirement(db, at="2026-11-12 09:00:00")
    run_migrations(db)
    after = _provenance(db)
    assert (after[row], after[own]) == ("operator-approved", "scope-session")


def test_two_rows_that_could_be_the_approved_one_are_both_left_alone(tmp_path: Path) -> None:
    db = _before_this_migration(tmp_path)
    _another_retirement(db, at="2026-11-11 14:05:56")
    before = _table(db)
    run_migrations(db)
    assert _table(db) == before
