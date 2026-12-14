"""A new scope name or description in a fleet change is put on one line (spec 03a, section 2).

Descriptions already in fleet.yaml are not touched, and neither is how they render.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from strata.fleet_changes import (
    Actor,
    FleetConfig,
    approve,
    parse_change,
    propose,
)

from .test_fleet_changes import _world

BREAKS = ["\n", "\r\n", "\x85", "\u2028", "\x00"]


def _raw(fleet: FleetConfig) -> dict:
    return yaml.safe_load(Path(fleet._path).read_text(encoding="utf-8"))


def _scope(fleet: FleetConfig, scope_id: str) -> dict:
    return next(s for s in _raw(fleet)["scopes"] if s["id"] == scope_id)


@pytest.mark.parametrize("br", BREAKS)
def test_a_new_scope_name_and_description_are_written_on_one_line(tmp_path, br):
    fleet, store = _world(tmp_path)
    change = parse_change(
        "add_scope",
        {
            "id": "g_a2",
            "name": f"Team{br}Two",
            "stratum_id": "s2",
            "parent_id": "g_a",
            "description": f"Owns the{br}checkout flow.",
        },
    )
    result = propose(fleet, store, change, proposer=Actor("g_a"))
    assert result.status == "applied"
    entry = _scope(fleet, "g_a2")
    assert entry["name"] == "Team Two"
    assert entry["description"] == "Owns the checkout flow."
    assert "The name was put on one line." in result.notices
    assert "The description was put on one line." in result.notices


def test_an_ordinary_add_scope_has_no_notice(tmp_path):
    fleet, store = _world(tmp_path)
    change = parse_change(
        "add_scope", {"id": "g_a2", "name": "A2", "stratum_id": "s2", "parent_id": "g_a"}
    )
    assert propose(fleet, store, change, proposer=Actor("g_a")).notices == ()


@pytest.mark.parametrize("br", BREAKS)
def test_describe_writes_the_description_on_one_line(tmp_path, br):
    fleet, store = _world(tmp_path)
    change = parse_change("describe", {"scope_id": "g_a", "description": f"Runs{br}the desk."})
    result = propose(fleet, store, change, proposer=Actor("g_root"))
    assert result.status == "applied"
    assert _scope(fleet, "g_a")["description"] == "Runs the desk."
    assert result.notices == ("The description was put on one line.",)


def test_a_pending_change_is_put_on_one_line_when_it_is_approved(tmp_path):
    fleet, store = _world(tmp_path)
    change = parse_change(
        "add_scope",
        {"id": "g_x", "name": "Ex\nPand", "stratum_id": "s1", "parent_id": "g_root"},
    )
    pending = propose(fleet, store, change, proposer=Actor("g_a"))
    assert pending.status == "pending"
    assert pending.notices == ("The name was put on one line.",)
    approved = approve(fleet, store, pending.proposal_id, approver=Actor("g_root"))
    assert approved.status == "applied"
    assert _scope(fleet, "g_x")["name"] == "Ex Pand"


def test_a_multi_line_description_already_in_the_fleet_loads_and_is_not_rewritten(tmp_path):
    fleet, store = _world(tmp_path)
    raw = _raw(fleet)
    raw["scopes"][1]["description"] = "line one\nline two"
    Path(fleet._path).write_text(yaml.dump(raw), encoding="utf-8")
    reloaded = FleetConfig.load(fleet._path)
    assert reloaded.get_scope("g_a").description == "line one\nline two"
    change = parse_change("describe", {"scope_id": "g_b", "description": "Another."})
    propose(reloaded, store, change, proposer=Actor("g_root"))
    assert _scope(reloaded, "g_a")["description"] == "line one\nline two"
