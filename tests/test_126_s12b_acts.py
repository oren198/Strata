"""S12b: "Applied changes" says what changed. The act's snapshots carry the touched scope's
details, in the JSON column they already have."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from strata import change_events
from strata import fleet_changes as fc
from tests.test_fleet_changes import _world
from tests.test_fleet_structure_emission import _deep

DETAILS = {"name", "stratum_id", "permitted_skills", "default_skill", "description"}


def _apply(fleet: Any, store: Any, change_type: str, **payload: Any) -> str:  # noqa: ANN401
    return fc.apply_as_operator(fleet, store, fc.parse_change(change_type, payload)).act_id


@pytest.mark.parametrize(
    ("change_type", "payload", "sentence"),
    [
        ("add_scope", {"id": "g_n", "name": "New", "stratum_id": "s1", "parent_id": "g_root"},
         "New added below Root"),
        ("remove_scope", {"scope_id": "g_a1"}, "A1 removed"),
        ("reparent", {"scope_id": "g_a1", "new_parent_id": "g_b"}, "A1 moved below B"),
        ("add_edge", {"from": "g_b", "to": "g_a"}, "B now reads A"),
        ("remove_edge", {"from": "g_a", "to": "g_b"}, "A no longer reads B"),
        ("describe", {"scope_id": "g_a", "description": "Trucks."}, "A: purpose set to “Trucks.”"),
        ("describe", {"scope_id": "g_a", "description": None}, "A: purpose removed"),
        ("rename", {"scope_id": "g_a", "name": "A team"}, "A renamed to A team"),
        ("set_skills", {"scope_id": "g_a", "permitted_skills": ["reviewer", "ghost"],
                        "default_skill": "reviewer"},
         "A may use reviewer and ghost, default reviewer"),
        ("set_skills", {"scope_id": "g_a", "permitted_skills": None, "default_skill": None},
         "A may use any skill, no default"),
        ("set_layer", {"scope_id": "g_other", "stratum_id": "s3", "stratum_name": "Deep",
                       "stratum_ordinal": 3}, "Other moved to layer Deep"),
        ("set_setting", {"scope_id": "g_a", "key": "summary_max_words", "value": 900},
         "A: word budget set to 900"),
        ("set_setting", {"scope_id": "g_a", "key": "summary_max_words", "value": None},
         "A: word budget back to the fleet's"),
        ("set_automation", {"level": "supervised"},
         "Operator changed who decides directive changes: from Auto to Supervised (a retire or a "
         "supersede is held for you; an addition still applies)."),
    ],
)  # fmt: skip
def test_each_change_has_its_sentence(
    tmp_path: Path, change_type: str, payload: dict, sentence: str
) -> None:
    fleet, store = _world(tmp_path)

    _apply(fleet, store, change_type, **payload)

    (view,) = fc.structure_act_views(store, fleet)
    assert view["summary"] == sentence
    assert view["created_at"] and view["proposer_position"] == "operator"
    store.close()


def test_an_older_act_says_its_details_were_not_recorded(tmp_path: Path) -> None:
    fleet, store = _world(tmp_path)
    from strata.operator import record_fleet_structure_act  # noqa: PLC0415

    record_fleet_structure_act(
        record_store=store,
        change_type="describe",
        proposer_position="operator",
        approver_position="operator",
        widens_proposer_reach=False,
        changes_proposer_binding=False,
        owner_scope_id=None,
        before_topology={"g_a": {"parent": "g_root", "references": []}},
        after_topology={"g_a": {"parent": "g_root", "references": []}},
    )

    (view,) = fc.structure_act_views(store, fleet)

    assert view["summary"] == "Describe by operator, details not recorded"
    store.close()


def test_the_details_are_stored_for_the_scope_the_change_is_on(tmp_path: Path) -> None:
    fleet, store = _world(tmp_path)

    act = store.get_fleet_structure_act(
        _apply(fleet, store, "set_setting", scope_id="g_a", key="summary_max_words", value=900)
    )

    assert set(act.after_topology) == {"g_a"}
    assert set(act.after_topology["g_a"]) == {"parent", "references", "setting", *DETAILS}
    assert act.before_topology["g_a"]["setting"] == {"key": "summary_max_words", "value": None}
    assert act.after_topology["g_a"]["setting"] == {"key": "summary_max_words", "value": 900}
    store.close()


def test_a_reparent_emits_exactly_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def emitted(where: Path) -> list[tuple]:
        where.mkdir()
        fleet, store = _deep(where)
        act_id = _apply(fleet, store, "reparent", scope_id="g_a", new_parent_id="g_other")
        rows = [(e["kind"], e["scope_id"]) for e in change_events.events_for_act(store, act_id)]
        store.close()
        return sorted(rows)

    with_details = emitted(tmp_path / "now")
    monkeypatch.setattr(fc, "_details", lambda *_: {})

    assert with_details == emitted(tmp_path / "before") and with_details


def test_each_event_is_said_in_words(tmp_path: Path) -> None:
    fleet, store = _world(tmp_path)

    _apply(fleet, store, "remove_edge", **{"from": "g_a", "to": "g_b"})

    (view,) = fc.structure_act_views(store, fleet)
    assert [e["summary"] for e in view["events"]] == ["A was told it no longer reads a source"]
    store.close()
