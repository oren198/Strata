"""The whole chain for an id that escapes, and the lifecycle of every odd id that works today.

Fake judge, no key. The chain is the one the hole used: add a scope, bind to it, contribute, let the
summary be written. On the unfixed tree a file appears outside the store; on the fix the add is
refused, nothing is written outside, and the same id put into fleet.yaml by hand is refused at load.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from strata.fleet_changes import (
    Actor,
    FleetChangeError,
    apply_as_operator,
    approve,
    parse_change,
)
from strata.fleet_config import FleetConfig, FleetConfigError
from strata.migrator import run_migrations
from strata.record_store import RecordStore
from strata.scope_manager import ScopeManagerJudgment
from strata.summary_store import ScopeSummary, SummaryStore
from tests.test_fleet_changes import _FLEET, _world

ODD_BUT_FINE = ["a/b", "team a", "team.a", "équipe", "operator", "x.pub"]


def _tree(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*")}


def test_the_chain_with_an_id_that_escapes_writes_nothing_outside_the_store(tmp_path: Path) -> None:
    store_dir = tmp_path / "project" / "summaries"
    store_dir.mkdir(parents=True)
    outside_before = _tree(tmp_path)
    fleet, record = _world(tmp_path / "project")
    escape = "../../escaped"

    with pytest.raises(FleetChangeError) as refused:  # 1. the add is refused
        apply_as_operator(
            fleet,
            record,
            parse_change(
                "add_scope",
                {"id": escape, "name": "E", "stratum_id": "s1", "parent_id": "g_root"},
            ),
        )
    assert refused.value.kind == "invalid_id"

    document = yaml.safe_load(
        fleet._path.read_text(encoding="utf-8")
    )  # 2. by hand: refused at load
    document["scopes"].append({"id": escape, "name": "E", "stratum_id": "s1"})
    document["edges"].append({"from": escape, "to": "g_root", "kind": "chain"})
    handwritten = tmp_path / "project" / "handwritten.yaml"
    handwritten.write_text(yaml.safe_dump(document), encoding="utf-8")
    with pytest.raises(FleetConfigError) as load:
        FleetConfig.load(handwritten)
    assert load.value.kind == "unsafe_scope_id"

    summary = ScopeSummary(
        scope_id=escape, directives=[], context="c", updated_at="2026-12-12T00:00:00+00:00"
    )
    with pytest.raises(ValueError):  # noqa: PT011  3. and the store itself refuses the write
        SummaryStore(str(store_dir)).write(escape, summary)
    assert [p for p in _tree(tmp_path) if "escaped" in p] == []
    assert not (tmp_path / "escaped.md").exists()
    assert outside_before <= _tree(tmp_path)


@pytest.mark.parametrize("odd", ODD_BUT_FINE)
async def test_an_odd_id_that_works_today_still_loads_binds_contributes_reads_and_edits(
    tmp_path: Path, odd: str
) -> None:
    from tests.test_mcp_server import _load_mcp_module, _make_db

    document = yaml.safe_load(_FLEET)
    document["scopes"].append({"id": odd, "name": "Odd", "stratum_id": "s1"})
    document["edges"].append({"from": odd, "to": "g_root", "kind": "chain"})
    fleet_path = tmp_path / "fleet.yaml"
    fleet_path.write_text(yaml.safe_dump(document, allow_unicode=True), encoding="utf-8")
    db_path = _make_db(tmp_path)
    fleet = FleetConfig.load(fleet_path)  # load
    mod = _load_mcp_module(db_path, str(tmp_path / "sum"), str(fleet_path))
    judgment = ScopeManagerJudgment(
        decision="accept_as_context",
        reasoning="ok",
        new_summary=ScopeSummary(
            scope_id=odd,
            directives=[],
            context="a fact about the odd scope",
            updated_at="2026-12-12T00:00:00+00:00",
        ),
    )
    with (
        patch.object(mod, "_AGENT_SCOPE", odd),  # bind
        patch.object(mod, "_AGENT_SKILL", "tester"),
        patch.object(mod, "_AGENT_SESSION_ID", "sess_odd"),
        patch.object(mod, "_load_fleet", return_value=fleet),
        patch("strata.scope_manager.ScopeManager.judge", return_value=judgment),
        patch("anthropic.Anthropic"),
    ):
        done = await mod.strata_contribute(  # contribute
            scope_id=odd,
            content="a fact about the odd scope",
            proposed_classification="context",
            subject=None,
            supersedes=None,
        )
        read = await mod.strata_read_perspective(odd)  # read back
    assert done["judgment"]["decision"] == "accept_as_context"
    assert read["scope_id"] == odd
    assert "a fact about the odd scope" in SummaryStore(str(tmp_path / "sum")).read(odd).context
    record_store = RecordStore(db_path)
    result = apply_as_operator(  # edit through a write path
        fleet,
        record_store,
        parse_change("describe", {"scope_id": odd, "description": "still editable"}),
    )
    assert result.status == "applied"


async def test_a_pending_proposal_from_a_scope_called_operator_is_approved_as_that_scopes(
    tmp_path: Path,
) -> None:
    """Stored before the fix under the bare position "operator": never the operator's own."""
    fleet_path = tmp_path / "fleet.yaml"
    document = yaml.safe_load(_FLEET)
    document["scopes"].append({"id": "operator", "name": "Op", "stratum_id": "s2"})
    document["edges"].append({"from": "operator", "to": "g_a", "kind": "chain"})
    fleet_path.write_text(yaml.safe_dump(document), encoding="utf-8")
    db_path = str(tmp_path / "strata.db")
    run_migrations(db_path)
    fleet, store = FleetConfig.load(fleet_path), RecordStore(db_path)
    store.insert_fleet_change_proposal(
        change_type="describe",
        payload={"scope_id": "g_a1", "description": "from the scope called operator"},
        proposer_position="operator",
        owner_scope_id="g_a",
        widens_proposer_reach=False,
        changes_proposer_binding=False,
    )
    pending = store.list_fleet_change_proposals(status="pending")
    result = approve(fleet, store, pending[0].id, approver=Actor("g_a"))
    assert result.status == "applied"
    assert result.proposer_position == "operator"  # recorded as it was; read as the scope's
    # and the operator itself may still approve it: the proposal never was the operator's own
    store.insert_fleet_change_proposal(
        change_type="describe",
        payload={"scope_id": "g_a1", "description": "second"},
        proposer_position="operator",
        owner_scope_id="g_a",
        widens_proposer_reach=False,
        changes_proposer_binding=False,
    )
    second = store.list_fleet_change_proposals(status="pending")[0]
    assert approve(fleet, store, second.id, approver=Actor(None)).status == "applied"
