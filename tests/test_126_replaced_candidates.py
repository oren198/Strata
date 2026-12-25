"""A directive that was replaced is no longer asked about: its candidates close, and one already
left open in a store is offered nowhere."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from strata import attention
from strata.app import create_app
from strata.digest import build_digest
from strata.forgetting import operator_candidates, visible_candidates
from strata.operator import operator_publish, operator_supersede, operator_supersede_item
from strata.record_store import ContributorRef
from strata.settings import get_settings
from tests.test_126_s6a_attention import _note
from tests.test_126_s8_actions import _env
from tests.v121_126_support import World


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    w = World(tmp_path)
    # the standing directive has its contribution, as a real one does
    _note(w, "c_suite", "Run the suite.", scope="g_org", decision="accept_as_directive")
    _env(monkeypatch, tmp_path, tmp_path / "fleet.yaml", str(tmp_path / "strata.db"),
         str(tmp_path / "summaries"))  # fmt: skip
    yield w
    w.close()
    get_settings.cache_clear()


def _actor() -> ContributorRef:
    return ContributorRef(scope_id="g_org", skill=None, session_id="s", ts="t")


def _ask(w: World, directive_id: str) -> None:
    w.store.open_retirement_candidate(
        directive_id=directive_id, scope_id="g_org", ground="judge_proposal", note="Still needed?"
    )


def _rows(w: World) -> list[Any]:
    """The open ones this file asked; the engine may raise others of its own."""
    rows = w.store.list_retirement_candidates(scope_id="g_org")
    return [r for r in rows if r.ground == "judge_proposal"]


def _offered(w: World) -> dict[str, list[str]]:
    """The directive ids each list asks about."""
    with TestClient(create_app(settings=get_settings())) as http:
        mine = http.get("/scopes/g_org/retirement-candidates").json()["candidates"]
        operators = http.get("/operator/retirement-candidates").json()["candidates"]
        perspective = http.get("/scopes/g_org/perspective").json()
    items = attention.attention_items(w.store, w.summaries, w.fleet, config_path=None)
    digest = build_digest(w.store, w.fleet, w.summaries)
    block = perspective.get("pending") or {"items": []}
    asked = {r.directive_id for r in _rows(w)} | {"c_suite"}
    found = {
        "session": [
            c.directive_id
            for c in visible_candidates(
                "g_org", _actor(), record_store=w.store, summary_store=w.summaries
            )
        ],
        "scope route": [c["directive_id"] for c in mine],
        "pending": [
            i["about"]["directive_id"] for i in block["items"] if i["kind"] == "retire_proposal"
        ],
        "digest": [p["directive_id"] for p in digest["open"]["judge_proposals"]],
        "operator": [c.directive_id for c in operator_candidates(w.store)],
        "operator route": [c["directive_id"] for c in operators],
        "attention": [
            i for item in items if item["kind"] == "operator_candidate" for i in item["ids"]
            if i.startswith("op_")
        ],
    }  # fmt: skip
    return {
        key: [i for i in ids if i in asked or i.startswith("op_")] for key, ids in found.items()
    }


def _mine(w: World) -> str:
    return operator_publish(
        "g_org", "No deploys on Fridays.", record_store=w.store,
        summaries_dir=w.summaries.summaries_dir, fleet=w.fleet,
    ).id  # fmt: skip


def _replace_both(w: World, mine: str) -> None:
    operator_supersede(
        "g_org", "c_suite", "Run the fast suite before a merge.", fleet=w.fleet,
        record_store=w.store, summary_store=w.summaries,
    )  # fmt: skip
    operator_supersede_item(
        "g_org", mine, "Deploy any day.", record_store=w.store,
        summaries_dir=w.summaries.summaries_dir, fleet=w.fleet,
    )  # fmt: skip


def test_replacing_a_directive_closes_its_candidate(world: World) -> None:
    mine = _mine(world)
    _ask(world, "c_suite")
    _ask(world, mine)
    before = _offered(world)

    _replace_both(world, mine)

    assert all(before.values()), before
    assert _rows(world) == []


def test_a_candidate_left_open_on_a_replaced_directive_is_offered_nowhere(world: World) -> None:
    mine = _mine(world)
    _replace_both(world, mine)
    _ask(world, "c_suite")  # as an earlier version left them
    _ask(world, mine)

    offered = _offered(world)

    assert len(_rows(world)) == 2
    assert offered == {key: [] for key in offered}
