"""The applied-changes line for ``set_automation`` says the old level and the new one."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from strata import fleet_changes as fc
from strata.operator import record_fleet_structure_act
from tests.test_fleet_changes import _world

SAID = "Operator changed who decides directive changes"


def _set(fleet, store, level: str) -> str:  # noqa: ANN001
    change = fc.parse_change("set_automation", {"level": level})
    return fc.apply_as_operator(fleet, store, change).act_id


@pytest.mark.parametrize(
    ("levels", "line"),
    [
        (["manual"], f"{SAID}: from Auto to Manual (every directive change is held for you)."),
        (["supervised"], f"{SAID}: from Auto to Supervised (a retire or a supersede is held for "
                         "you; an addition still applies)."),
        (["manual", "auto"], f"{SAID}: from Manual to Auto (nothing is held)."),
    ],
)  # fmt: skip
def test_the_line_says_the_old_and_the_new_level(
    tmp_path: Path, levels: list[str], line: str
) -> None:
    fleet, store = _world(tmp_path)

    for level in levels:
        act_id = _set(fleet, store, level)

    views = {v["id"]: v["summary"] for v in fc.structure_act_views(store, fleet)}
    assert views[act_id] == line
    stored = store.get_fleet_structure_act(act_id).details["automation"]
    assert stored["to"] == levels[-1]
    store.close()


def test_an_act_from_before_the_column_says_its_details_were_not_recorded(tmp_path: Path) -> None:
    fleet, store = _world(tmp_path)
    record_fleet_structure_act(
        record_store=store, change_type="set_automation", proposer_position="operator",
        approver_position="operator", widens_proposer_reach=False, changes_proposer_binding=False,
        owner_scope_id=None, before_topology={}, after_topology={},
    )  # fmt: skip

    (view,) = fc.structure_act_views(store, fleet)

    assert view["summary"] == f"{SAID}, details not recorded"
    store.close()


def test_the_column_is_added_by_its_own_migration_and_is_nullable(tmp_path: Path) -> None:
    fleet, store = _world(tmp_path)
    db = store.db_path
    store.close()

    with sqlite3.connect(db) as conn:
        columns = {r[1]: r[3] for r in conn.execute("PRAGMA table_info(fleet_structure_acts)")}
        names = [r[0] for r in conn.execute("SELECT name FROM _migrations")]

    assert columns["details_json"] == 0  # not NOT NULL
    assert "0050_fleet_structure_act_details.sql" in names
