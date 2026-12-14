"""A store with migration 0030 applied keeps working for a writer that does not know the column."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from strata.migrator import run_migrations
from strata.record_store import ContributorRef, RecordStore


def test_an_insert_that_does_not_name_received_via_is_accepted_and_reads_back_null(
    tmp_path: Path,
) -> None:
    db_path = str(tmp_path / "s.db")
    run_migrations(db_path)
    with sqlite3.connect(db_path) as conn:  # what 1.22.0 writes: no received_via in the statement
        conn.execute(
            "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
            "contributor_scope_id, contributor_session_id, contributor_ts) "
            "VALUES ('c_old', 'g_a', 'written by 1.22.0', 'context', 'g_a', 's', 't')"
        )
        assert conn.execute("SELECT received_via FROM contributions").fetchall() == [(None,)]
    store = RecordStore(db_path)
    row = next(c for c in store.list_contributions(scope_id="g_a") if c.id == "c_old")
    assert row.received_via is None and row.content == "written by 1.22.0"
    later = store.append_contribution(
        scope_id="g_a",
        content="written by this version, not over HTTP",
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=ContributorRef(scope_id="g_a", skill=None, session_id="s", ts="t"),
    )
    assert later.received_via is None
