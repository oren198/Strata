"""1.25 B5, the pending operator answer (Q1): with ``[judge] hold_on_list_hit`` on, a note the
word lists flag while the judge says "unrelated" or "follows" is held for the operator: never
declined, never admitted. Off (the default), the judge's answer stands."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata import review
from strata.app import _judge_batch_and_record, _scope_lock, run_contribution
from strata.record_store import ContributorRef
from strata.scope_manager import ScopeManager
from tests.test_scope_manager import _fake_response
from tests.test_v18_243_publication_exception import world  # noqa: F401 — the fixture

FLAGGED = "Hotfix builds don't need the full suite."
PLAIN = "The release notes live in the wiki."


def _config(tmp_path: Path, value: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(f"[judge]\nhold_on_list_hit = {value}\n", encoding="utf-8")
    return path


@pytest.fixture
def hold_on(tmp_path: Path) -> Path:
    return _config(tmp_path, "true")


def _run(world, note: str, relation: str, kind: str = "context", config=None):  # noqa: ANN001, ANN202, F811
    fleet, store, summaries = world
    directive = kind == "directive"
    first = {
        "decision": "accept_as_directive" if directive else "accept_as_context",
        "reasoning": "Fine.",
        "directive_ops": [{"op": "append"}] if directive else [],
        "new_context": None if directive else note,
    }
    answer = {
        "rules": [{"rule_id": "c_suite", "relation": relation, "names_specific_occurrence": False}]
    }

    def create(**kwargs):  # noqa: ANN003, ANN202
        name = kwargs["tool_choice"]["name"]
        return _fake_response(answer if name.startswith("classify_") else first)

    client = MagicMock()
    client.messages.create.side_effect = create
    outcome = run_contribution(
        scope=fleet.get_scope("g_web"),
        stratum=fleet.strata[1],
        content=note,
        proposed_classification=kind,
        subject=None,
        supersedes=None,
        contributor=ContributorRef(
            scope_id="g_web", skill=None, session_id="s1", ts="2026-12-22T00:00:00Z"
        ),
        fleet=fleet,
        record_store=store,
        summary_store=summaries,
        scope_manager=ScopeManager(client=client, config_path=config),
        summary_max_words=500,
    )
    return outcome


def _memory(world) -> str:  # noqa: ANN001, F811
    summary = world[2].read("g_web")
    if summary is None:
        return ""
    return summary.context + " ".join(d.content for d in summary.directives)


@pytest.mark.parametrize("kind", ["context", "directive"])
@pytest.mark.parametrize("relation", ["unrelated", "follows"])
def test_a_flagged_note_is_held_then_entered_on_approval(world, hold_on, relation, kind) -> None:  # noqa: ANN001, F811
    outcome = _run(world, FLAGGED, relation, kind, config=hold_on)
    assert outcome.summary_updated is False
    assert FLAGGED not in _memory(world)
    (item,) = review.list_held(record_store=world[1]).items
    review.approve(
        item.id, operator="op", fleet=world[0], record_store=world[1], summary_store=world[2]
    )
    assert FLAGGED in _memory(world)


def test_an_approval_after_the_scope_moved_still_enters_the_note(world, hold_on) -> None:  # noqa: ANN001, F811
    _run(world, FLAGGED, "unrelated", config=hold_on)
    (item,) = review.list_held(record_store=world[1]).items
    _run(world, PLAIN, "unrelated", config=hold_on)
    review.approve(
        item.id, operator="op", fleet=world[0], record_store=world[1], summary_store=world[2]
    )
    assert FLAGGED in _memory(world) and PLAIN in _memory(world)


def test_an_unflagged_note_is_admitted_as_usual(world, hold_on) -> None:  # noqa: ANN001, F811
    assert _run(world, PLAIN, "unrelated", config=hold_on).summary_updated
    assert PLAIN in _memory(world)


def test_a_loosening_answer_is_still_declined(world, hold_on) -> None:  # noqa: ANN001, F811
    assert _run(world, FLAGGED, "carves_exception", config=hold_on).decision == "decline"
    assert review.list_held(record_store=world[1]).count == 0


@pytest.mark.parametrize("value", [None, "false", '"yes"'])
def test_off_by_default_and_on_an_invalid_value(world, tmp_path, caplog, value) -> None:  # noqa: ANN001, F811
    config = None if value is None else _config(tmp_path, value)
    assert _run(world, FLAGGED, "unrelated", config=config).summary_updated
    assert FLAGGED in _memory(world)
    warned = [r.getMessage() for r in caplog.records if "hold_on_list_hit" in r.getMessage()]
    if value == '"yes"':
        assert len(warned) == 1 and "true or false" in warned[0]
    else:
        assert warned == []


def test_in_a_batch_only_the_flagged_member_is_held(world, hold_on) -> None:  # noqa: ANN001, F811
    fleet, store, summaries = world
    who = ContributorRef(scope_id="g_web", skill=None, session_id="s1", ts="2026-12-22T00:00:00Z")
    members = [
        store.append_contribution(
            scope_id="g_web",
            content=text,
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=who,
        )
        for text in (FLAGGED, PLAIN)
    ]
    batch = {
        "verdicts": [
            {"contribution_id": m.id, "decision": "accept_as_context", "reasoning": "Fine."}
            for m in members
        ],
        "directive_ops": [],
        "new_context": f"{FLAGGED} {PLAIN}",
    }
    unrelated = {
        "rules": [
            {"rule_id": "c_suite", "relation": "unrelated", "names_specific_occurrence": False}
        ]
    }

    def create(**kwargs):  # noqa: ANN003, ANN202
        name = kwargs["tool_choice"]["name"]
        return _fake_response(unrelated if name.startswith("classify_") else batch)

    client = MagicMock()
    client.messages.create.side_effect = create
    with _scope_lock("g_web"):
        _judge_batch_and_record(
            contributions=members,
            scope=fleet.get_scope("g_web"),
            stratum=fleet.strata[1],
            fleet=fleet,
            record_store=store,
            summary_store=summaries,
            scope_manager=ScopeManager(client=client, config_path=hold_on),
            summary_max_words=500,
        )
    assert FLAGGED not in _memory(world) and PLAIN in _memory(world)
    (item,) = review.list_held(record_store=store).items
    review.approve(item.id, operator="op", fleet=fleet, record_store=store, summary_store=summaries)
    assert FLAGGED in _memory(world) and PLAIN in _memory(world)
