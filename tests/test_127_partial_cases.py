"""#321, after the first live run: fewer cases alone never demotes; "only these cases" does.

The two stricter restatements are shaped like the old refinement items j1r-002 and j1r-010.
The judge is scripted, so these pin the question asked and what the engine does with each
answer, not what a live judge answers.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from strata.scope_manager import COMPARE_RULE_STRENGTH_TOOL
from tests.weaker_rule_world import OWN, WeakerWorld, strength

EARLIER = "In house 3, seedlings must be watered at or before 06:30."
SHORTER = "In pastry, a cooled tray must be covered within 60 minutes."
ONLY = "The backup rule applies only to the billing database."


def test_the_question_asks_about_narrowing_not_about_fewer_cases() -> None:
    schema = COMPARE_RULE_STRENGTH_TOOL["input_schema"]

    assert schema["required"] == ["adds_requirement", "weaker_force", "only_some_cases"]
    assert "fewer_cases" not in schema["properties"]
    assert "earlier deadline" in schema["properties"]["weaker_force"]["description"]


@pytest.mark.parametrize("note", [EARLIER, SHORTER], ids=["j1r-002 shape", "j1r-010 shape"])
def test_a_stricter_value_for_one_case_stays_a_rule(tmp_path: Path, note: str) -> None:
    world = WeakerWorld(tmp_path)
    world.strength = [strength(None, weaker=False)]

    outcome = world.contribute(note)

    assert outcome.decision == "accept_as_directive"
    assert note in world.rules().values()


@pytest.mark.parametrize("adds", [False, True], ids=["plain", "with something added"])
def test_an_only_here_narrowing_is_context(tmp_path: Path, adds: bool) -> None:
    world = WeakerWorld(tmp_path)
    world.strength = [strength("only to the billing database", weaker=False, only=True, adds=adds)]

    outcome = world.contribute(ONLY)

    assert outcome.decision == "accept_as_context"
    assert world.rules() == {world.own: OWN}
    assert ONLY in world.context()


def test_a_weaker_requirement_that_adds_one_stays_a_rule(tmp_path: Path) -> None:
    world = WeakerWorld(tmp_path)
    world.strength = [strength(adds=True)]

    assert world.contribute().decision == "accept_as_directive"
