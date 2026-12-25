"""1.26 S9 (#291): a scope that no fleet change added starts at its oldest note."""

from __future__ import annotations

from pathlib import Path

from strata import history
from strata.record_store import RecordStore
from tests import v126_s9_support as bakery


def test_a_scope_with_several_notes_started_at_the_oldest_one(tmp_path: Path) -> None:
    bakery.build(tmp_path)
    fleet = bakery.fleet_of(tmp_path)
    with RecordStore(str(tmp_path / "strata.db")) as store:
        dates = {s.id: [c.created_at for c in store.list_contributions(scope_id=s.id)]
                 for s in fleet.scopes}  # fmt: skip
        assert min(dates["g_oven"]) < max(dates["g_oven"])
        asked: list[str] = []
        store._conn.set_trace_callback(asked.append)
        starts = history.scope_starts(store, fleet)
        store._conn.set_trace_callback(None)
    assert starts == [
        {"scope_id": scope, "started_at": min(of_one), "source": "first note"}
        for scope, of_one in dates.items()
    ]
    # one row for each scope, not its whole record
    read = [sql for sql in asked if "FROM contributions" in sql]
    assert len(read) == len(dates) and all(sql.endswith("LIMIT 1") for sql in read)
