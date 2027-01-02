"""#321 on the unstubbed path: a judge that cannot answer ``compare_rule_strength``."""

from __future__ import annotations

from pathlib import Path

import pytest

from strata.app import JudgeUnavailable, rejudge_contribution
from tests.weaker_rule_world import OWN, SCOPE, WeakerWorld, strength

UNUSABLE = {"rules": []}  # what a stand-in that answers every relation question alike gives


def _rejudge(world: WeakerWorld, contribution_id: str):  # noqa: ANN202
    return rejudge_contribution(
        contribution_id,
        fleet=world.fleet,
        record_store=world.records,
        summary_store=world.summaries,
        scope_manager=world.manager(),
        summary_max_words=500,
    )


def _left_pending(world: WeakerWorld) -> str:
    world.strength = [UNUSABLE]
    with pytest.raises(JudgeUnavailable) as failed:
        world.contribute()
    return failed.value.contribution_id


def test_an_unusable_answer_leaves_the_note_pending_with_a_reason(tmp_path: Path) -> None:
    world = WeakerWorld(tmp_path)

    note = _left_pending(world)

    (state,) = [
        s
        for s in world.records.list_contribution_states(scope_id=SCOPE)
        if s.contribution_id == note
    ]
    assert state.state == "judge_failed" and "rule comparison unreadable" in state.error_message
    assert world.records.get_judgment(note) is None
    assert world.rules() == {world.own: OWN}


def test_a_rejudge_with_a_good_answer_stores_it(tmp_path: Path) -> None:
    world = WeakerWorld(tmp_path)
    note = _left_pending(world)
    world.strength = [strength()]

    outcome = _rejudge(world, note)

    assert outcome.decision == "accept_as_context"
    assert "weaker than inherited c_backup" in world.context()


def test_with_the_check_off_the_same_judge_gives_the_1_26_result(tmp_path: Path) -> None:
    world = WeakerWorld(tmp_path, config="[judge]\nweaker_tightening_check = 0\n")
    world.strength = [UNUSABLE]

    outcome = world.contribute()

    assert outcome.decision == "accept_as_directive"
    assert outcome.contribution_id in world.rules()
