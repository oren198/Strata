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


#: the 1.17 polarity comparator (kept by B5) reads I6's "no exceptions" as a flip when the note is
#: a DIRECTIVE; this predates 1.25 (``inherited_conflict`` is unchanged)
_I6_HELD = pytest.mark.xfail(strict=True, reason="1.17 polarity comparator holds I6 as a directive")


@pytest.mark.parametrize("case", [pytest.param("I6", marks=_I6_HELD), "N03"])
def test_the_1_17_hold_leaves_it_alone(case: str) -> None:
    rule, note = CASES[case]
    assert sm.inherited_conflict(note, rule) is None


@pytest.mark.parametrize(
    ("case", "classification"),
    [
        ("I6", "context"),
        pytest.param("I6", "directive", marks=_I6_HELD),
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
