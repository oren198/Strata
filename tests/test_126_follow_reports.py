"""#284 + #310: a past-tense report the word comparison reads as a polarity flip is not held when
the judge says it follows the rule."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata import scope_manager as sm
from strata.summary_store import Directive
from tests.test_125_b5_false_holds import CASES
from tests.test_scope_manager import (
    CURRENT_SUMMARY,
    NEW_CONTRIBUTION,
    SCOPE,
    STRATUM,
    _fake_response,
)

EMPTY = CURRENT_SUMMARY.model_copy(update={"directives": [], "context": ""})
RULE, NOTE = CASES["I6"]
BRANCH = "Fix branches are cut from release/v1.24.1 and merged back into it."
FOLLOWED = (
    "Followed op_1cc74bffa148495b today: the fix branch was cut from release/v1.24.1, not from "
    "main, and merged back to release/v1.24.1."
)
#: a flip the comparison reads, in the present tense: stays held
PRESENT = "We run the 4.2 release under the branch rule and need no exceptions."


def _rule(text: str, rule_id: str = "c_r1") -> Directive:
    return Directive(
        id=rule_id,
        content=text,
        subject="rule",
        source_scope_id="g_arch",
        source_skill="architect",
        created_at="2026-03-01T09:00:00+00:00",
    )


def _answer(relation: str | None, rule_id: str = "c_r1") -> dict:
    if relation is None:
        return {"rules": []}
    return {
        "rules": [{"rule_id": rule_id, "relation": relation, "names_specific_occurrence": False}]
    }


def _judge(note: str, rules: list[Directive], relation: str, config: Path | None = None):
    client = MagicMock()
    first = {
        "decision": "accept_as_directive",
        "reasoning": "Fine.",
        "directive_ops": [{"op": "append"}],
    }
    client.messages.create.side_effect = [_fake_response(first), _fake_response(_answer(relation))]
    judgment = sm.ScopeManager(client=client, config_path=config).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=note, proposed_classification="directive"
        ),
        ancestor_directives=[("g_arch", rules)],
    )
    return judgment, client.messages.create.call_count


@pytest.mark.usefixtures("no_weaker_claim")
@pytest.mark.parametrize(("rule", "note"), [(RULE, NOTE), (BRANCH, FOLLOWED)], ids=["I6", "T10"])
def test_a_past_report_the_judge_reads_as_following_is_admitted_and_flagged(
    rule: str, note: str
) -> None:
    judgment, calls = _judge(note, [_rule(rule)], "follows")
    assert judgment.decision == "accept_as_directive" and calls == 2
    assert not judgment.inherited_holds
    assert judgment.directive_relation["relation"] == "follows"
    assert judgment.directive_relation["list_hit"]


@pytest.mark.parametrize(
    "relation", ["loosens", "carves_exception", "tightens", "unrelated", "departed"]
)
def test_any_other_relation_keeps_todays_hold(relation: str) -> None:
    judgment, calls = _judge(NOTE, [_rule(RULE)], relation)
    assert judgment.decision == "decline" and calls == 2
    assert judgment.inherited_holds[0]["reason"] == "polarity flip"
    assert judgment.reasoning.startswith("Contradicts inherited c_r1")


@pytest.mark.parametrize(
    ("rule", "note"),
    [
        (RULE, PRESENT),
        (
            "Access tokens expire after at most 15 minutes.",
            "Access tokens expired after 60 minutes.",
        ),
    ],
    ids=["present tense", "a value"],
)
def test_other_hits_are_held_with_no_call(rule: str, note: str) -> None:
    assert sm.inherited_conflict(note, rule) is not None
    judgment, calls = _judge(note, [_rule(rule)], "follows")
    assert judgment.decision == "decline" and calls == 1


def test_a_second_rule_hit_another_way_keeps_the_hold() -> None:
    other = _rule("The branch rule applies to every release, with no exceptions.", "c_r2")
    note = "We ran the 4.2 release under the branch rule and may skip it next time."
    judgment, _ = _judge(note, [_rule(RULE), other], "follows")
    assert judgment.decision == "decline"


def test_setting_0_holds_as_before(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text("[judge]\nfollow_report_admit = 0\n", encoding="utf-8")
    judgment, calls = _judge(NOTE, [_rule(RULE)], "follows", config)
    assert judgment.decision == "decline" and calls == 1


@pytest.mark.parametrize(("relation", "decision"), [("follows", "accept"), ("loosens", "refuse")])
def test_a_published_rule_item_is_checked_the_same_way(relation: str, decision: str) -> None:
    client = MagicMock()
    client.messages.create.return_value = _fake_response(_answer(relation))
    check = sm.ScopeManager(client=client).check_publication_exception(
        scope=SCOPE,
        content=NOTE,
        kind="directive",
        ancestor_directives=[("g_arch", [_rule(RULE)])],
        operator_memory=None,
    )
    assert check.decision == decision
    assert client.messages.create.call_count == 1


#: present permissions whose participles the past-tense pattern reads as past
_PERMISSIONS = [
    "Minor fixes on shallow roofs can be done by crew who aren't clipped in.",
    "Minor fixes on shallow roofs are normally done by crew who aren't clipped in.",
    "Visitors wear printed badges, except drivers who signed at the counter.",
    "We signed in at the gatehouse. Contractors may skip it when they arrived early.",
    "Unless the crew already logged it, nobody signs.",
]


@pytest.mark.parametrize("text", _PERMISSIONS)
def test_a_sentence_that_permits_something_now_is_not_a_past_report(text: str) -> None:
    every = [("c_r1", "g_arch", "Nothing in this list may ever be skipped.")]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sm, "inherited_conflict", lambda *_a, **_k: "polarity flip")
        assert sm._past_report_flip(text, every) is None  # noqa: SLF001


@pytest.mark.parametrize("text", [NOTE, FOLLOWED, "We didn't allow any, and needed none."])
def test_a_plain_past_report_still_counts(text: str) -> None:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sm, "inherited_conflict", lambda *_a, **_k: "polarity flip")
        assert sm._past_report_flip(text, [("c_r1", "g_arch", "R.")]) == {"c_r1"}  # noqa: SLF001
