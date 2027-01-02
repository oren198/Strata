"""1.25 B5: the I6 and N03 false holds must stay gone when the word lists are deleted. Both notes
report or restate a rule being kept; each must be admitted by the 1.17 hold and by the judge's
relation path."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from strata import scope_manager as sm
from strata.summary_store import Directive
from tests.test_scope_manager import NEW_CONTRIBUTION, SCOPE, STRATUM, _fake_response
from tests.test_v18_context_exception import NO_OWN_DIRECTIVE

CASES = {
    "I6": (
        "Releases follow the branch rule.",
        "We ran the 4.2 release under the branch rule and needed no exceptions.",
    ),
    "N03": (
        "Every deploy goes through canary first.",
        "Skipping canary is never permitted, per operator directive op_abc12345.",
    ),
}


@pytest.mark.parametrize("case", ["N03"])
def test_the_1_17_hold_leaves_it_alone(case: str) -> None:
    rule, note = CASES[case]
    assert sm.inherited_conflict(note, rule) is None


@pytest.mark.usefixtures("no_weaker_claim")
@pytest.mark.weaker_cases("I6-directive", "N03-directive")
@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize(
    ("case", "classification"),
    [
        ("I6", "context"),
        ("I6", "directive"),
        ("N03", "context"),
        ("N03", "directive"),
    ],
)
def test_it_is_admitted_end_to_end(case: str, classification: str) -> None:
    rule, note = CASES[case]
    directive = classification == "directive"
    first = {
        "decision": "accept_as_directive" if directive else "accept_as_context",
        "reasoning": "Fine.",
        "directive_ops": [{"op": "append"}] if directive else [],
        "new_context": None if directive else note,
    }
    answer = {
        "rules": [{"rule_id": "c_r1", "relation": "follows", "names_specific_occurrence": False}]
    }
    client = MagicMock()
    client.messages.create.side_effect = [_fake_response(first), _fake_response(answer)]
    parent = Directive(
        id="c_r1",
        content=rule,
        subject="rule",
        source_scope_id="g_arch",
        source_skill="architect",
        created_at="2026-03-01T09:00:00+00:00",
    )
    judgment = sm.ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=NO_OWN_DIRECTIVE,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=note, proposed_classification=classification
        ),
        ancestor_directives=[("g_arch", [parent])],
    )
    assert judgment.decision == first["decision"]


@pytest.mark.usefixtures("no_weaker_claim")
@pytest.mark.weaker_cases("follows")
@pytest.mark.parametrize(
    "relation",
    ["follows", "tightens", "unrelated", "departed", "loosens", "carves_exception", None],
)
def test_i6_as_a_directive_is_admitted_only_when_the_judge_says_it_follows(
    relation: str | None,
) -> None:
    # the word comparison still reads I6 as a flip; the relation answer decides (#284, #310)
    rule, note = CASES["I6"]
    answer = {"rules": []}
    if relation is not None:
        row = {"rule_id": "c_r1", "relation": relation, "names_specific_occurrence": False}
        answer["rules"].append(row)
    client = MagicMock()
    first = {
        "decision": "accept_as_directive",
        "reasoning": "Fine.",
        "directive_ops": [{"op": "append"}],
    }
    client.messages.create.side_effect = [_fake_response(first), _fake_response(answer)]
    parent = Directive(
        id="c_r1",
        content=rule,
        subject="rule",
        source_scope_id="g_arch",
        source_skill="architect",
        created_at="2026-03-01T09:00:00+00:00",
    )
    judgment = sm.ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=NO_OWN_DIRECTIVE,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=note, proposed_classification="directive"
        ),
        ancestor_directives=[("g_arch", [parent])],
    )
    expected = "accept_as_directive" if relation == "follows" else "decline"
    assert judgment.decision == expected
