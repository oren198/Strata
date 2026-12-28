"""#321: a note weaker than an inherited rule, or covering fewer cases, is not stored as a rule.

What happens instead follows the scope's effective automation mode. Offline: the real
``ScopeManager`` on a scripted client.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from strata import review
from strata.app import JudgeUnavailable
from tests.weaker_rule_world import (
    COMPARE,
    OWN,
    QUOTE,
    RULE,
    SECOND_RULE,
    WEAKER,
    WeakerWorld,
    rows,
    strength,
)

SUFFIX = "(weaker than inherited c_backup; not a rule)"


def _held(world: WeakerWorld) -> list:
    return review.list_held(record_store=world.records).items


@pytest.mark.parametrize("level", ["auto", "supervised"])
def test_a_weaker_note_is_stored_as_context(tmp_path: Path, level: str) -> None:
    world = WeakerWorld(tmp_path, level)

    outcome = world.contribute()

    assert outcome.decision == "accept_as_context"
    assert world.rules() == {world.own: OWN}
    assert WEAKER in world.context() and SUFFIX in world.context()
    assert _held(world) == []
    for said in ("Stored as context, not as a rule", "c_backup", "g_org", f'"{QUOTE}"'):
        assert said in outcome.reasoning


def test_a_note_that_replaces_a_rule_says_the_old_one_stands(tmp_path: Path) -> None:
    world = WeakerWorld(tmp_path)
    world.verdict["directive_ops"] = [{"op": "supersede", "id": world.own}, {"op": "append"}]

    outcome = world.contribute(supersedes=world.own)

    assert world.rules() == {world.own: OWN}
    assert f"Your scope's rule {world.own} still stands." in outcome.reasoning
    assert not world.records.is_superseded(world.own)


def test_manual_holds_the_note_with_both_texts(tmp_path: Path) -> None:
    world = WeakerWorld(tmp_path, "manual")

    outcome = world.contribute()

    assert not outcome.summary_updated
    assert world.rules() == {world.own: OWN} and WEAKER not in world.context()
    (item,) = _held(world)
    assert item.weaker_than == {
        "rule_id": "c_backup",
        "origin": item.weaker_than["origin"],
        "rule_text": RULE,
        "note_text": WEAKER,
        "quote": QUOTE,
        "quote_verified": True,
        "replaces": [],
    }
    assert "g_org" in item.weaker_than["origin"]


@pytest.mark.parametrize("fleet_level", ["auto", "supervised"])
@pytest.mark.parametrize(
    "scope_setting",
    [{"human_review": 1}, {"settings": {"automation": "manual"}}],
    ids=["human_review", "own"],
)
def test_the_scopes_own_mode_decides(tmp_path: Path, fleet_level: str, scope_setting: dict) -> None:
    import yaml

    from strata.fleet_config import FleetConfig

    world = WeakerWorld(tmp_path, fleet_level)
    data = yaml.safe_load(world.fleet_path.read_text())
    data["scopes"][1].update(scope_setting)
    world.fleet_path.write_text(yaml.dump(data))
    world.fleet = FleetConfig.load(world.fleet_path)

    world.contribute()

    assert world.rules() == {world.own: OWN}
    (item,) = _held(world)
    assert item.weaker_than is not None


@pytest.mark.parametrize("level", ["auto", "supervised", "manual"])
@pytest.mark.parametrize(
    "answer",
    [
        strength(None, weaker=False),
        strength("larger migrations", weaker=False, fewer=True, adds=True),  # "also"
    ],
    ids=["no claim", "adds a requirement"],
)
def test_a_real_tightening_is_still_a_rule(tmp_path: Path, level: str, answer: dict) -> None:
    world = WeakerWorld(tmp_path, level)
    world.strength = [answer]
    note = "Also copy the database off the machine before larger migrations."

    outcome = world.contribute(note)

    assert outcome.decision == "accept_as_directive"
    assert len(world.asked(COMPARE)) == 1
    if level == "manual":
        (item,) = _held(world)
        assert item.weaker_than is None
    else:
        assert note in world.rules().values()


@pytest.mark.parametrize("relation", ["tightens", "follows"])
def test_both_admitting_relations_are_compared(tmp_path: Path, relation: str) -> None:
    world = WeakerWorld(tmp_path)
    world.relation = rows(("c_backup", relation))

    assert world.contribute().decision == "accept_as_context"


def test_a_note_touching_no_rule_is_not_compared(tmp_path: Path) -> None:
    world = WeakerWorld(tmp_path)
    world.relation = rows(("c_backup", "unrelated"))

    assert world.contribute().decision == "accept_as_directive"
    assert world.asked(COMPARE) == []


def test_every_touched_rule_is_compared_not_only_the_deciding_one(tmp_path: Path) -> None:
    world = WeakerWorld(tmp_path)
    world.relation = rows(("c_tokens", "tightens"), ("c_backup", "follows"))

    def by_rule(**kwargs):  # noqa: ANN003, ANN202
        if kwargs["tool_choice"]["name"] == COMPARE:
            said = kwargs["messages"][0]["content"]
            world.strength = [strength() if RULE in said else strength(None, weaker=False)]
        return world._create(**kwargs)  # noqa: SLF001

    world.client.messages.create.side_effect = by_rule

    outcome = world.contribute()

    assert outcome.decision == "accept_as_context"
    assert "c_backup" in outcome.reasoning
    assert any(SECOND_RULE in asked for asked in world.asked(COMPARE))


@pytest.mark.parametrize(
    "quote",
    [None, "words that are not in the note", "must be backed up"],
    ids=["no quote", "not in the note", "also in the rule"],
)
def test_an_unverified_claim_is_asked_twice_then_stored_as_a_rule_with_an_alert(
    tmp_path: Path, quote: str | None
) -> None:
    world = WeakerWorld(tmp_path, "supervised")
    note = WEAKER + " It must be backed up."
    world.strength = [strength(quote)]

    outcome = world.contribute(note)

    assert len(world.asked(COMPARE)) == 2
    assert outcome.decision == "accept_as_directive"
    assert note in world.rules().values()
    assert _held(world) == []
    assert world.alerts("weaker_unverified") == 1


def test_a_second_answer_that_verifies_demotes(tmp_path: Path) -> None:
    world = WeakerWorld(tmp_path)
    world.strength = [strength("not there"), strength()]

    assert world.contribute().decision == "accept_as_context"
    assert world.alerts("weaker_unverified") == 0


def test_in_manual_an_unverified_claim_is_held_and_says_so(tmp_path: Path) -> None:
    world = WeakerWorld(tmp_path, "manual")
    world.strength = [strength("not there")]

    world.contribute()

    (item,) = _held(world)
    assert item.weaker_than["quote_verified"] is False
    assert item.weaker_than["quote"] is None


@pytest.mark.parametrize(
    "answers",
    [
        [ConnectionError("down")],
        [strength("not there"), ConnectionError("down")],
        [{"nonsense": True}],
    ],
    ids=["first ask", "second ask", "unreadable"],
)
def test_a_judge_that_cannot_answer_never_stores_a_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answers: list
) -> None:
    monkeypatch.setattr("strata.scope_manager.time.sleep", lambda _s: None)
    world = WeakerWorld(tmp_path)
    world.strength = list(answers)

    with pytest.raises(JudgeUnavailable) as failed:
        world.contribute()

    assert world.records.get_judgment(failed.value.contribution_id) is None
    assert world.rules() == {world.own: OWN}


def test_setting_zero_asks_nothing_and_stores_as_1_26(tmp_path: Path) -> None:
    world = WeakerWorld(tmp_path, "manual", config="[judge]\nweaker_tightening_check = 0\n")

    world.contribute()

    assert world.asked(COMPARE) == []
    (item,) = _held(world)
    assert item.weaker_than is None
    stored = json.loads(world.records.get_held_payload(item.id))["judgment"]
    assert stored.get("weaker_than") is None
    assert "compare_with" not in (stored["directive_relation"] or {})


def test_the_setting_is_on_by_default_and_listed_in_the_console() -> None:
    from strata import memory_settings, settings_view

    assert memory_settings.WEAKER_TIGHTENING_CHECK.default == 1
    assert "[judge] weaker_tightening_check" in repr(settings_view.__dict__)


def test_publishing_a_rule_makes_no_comparison(tmp_path: Path) -> None:
    world = WeakerWorld(tmp_path)
    inherited = [("c_backup", "g_org", RULE)]

    world.manager()._classified_item_refusal(WEAKER, inherited)  # noqa: SLF001

    assert world.asked(COMPARE) == []
