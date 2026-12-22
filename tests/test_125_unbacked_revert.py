"""1.25 release gate: the judge's own missing-citation decline stands, also for a note it says
claims no operator backing (i5/i5b: the 1.24 incident class)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from strata.scope_manager import ScopeManager, ungiven_operator_reason
from tests.test_125_b4_backing import OP, _answer, _client, _memory
from tests.test_scope_manager import NEW_CONTRIBUTION, SCOPE, STRATUM

RULE = "Every production deploy must have two approvals before it ships."
ECHO = "Production deploys here need two approvals before they ship."


@pytest.mark.parametrize("kind", ["directive", "context"])  # i5 and i5b
def test_the_judges_own_decline_of_an_uncited_echo_stands(kind: str) -> None:
    client = _client(
        _answer(
            decision="decline",
            reasoning=ungiven_operator_reason([OP]),
            restates_operator=[OP],
            claims_operator_backing=False,
        )
    )
    judgment = ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=None,
        recent_contributions=[],
        new_contribution=replace(NEW_CONTRIBUTION, content=ECHO, proposed_classification=kind),
        operator_memory=_memory(RULE),
    )
    assert judgment.decision == "decline"
    assert not judgment.directive_ops and judgment.new_summary is None
