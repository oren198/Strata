"""1.25 release gate: an uncited restatement of an operator rule is declined, whatever the judge
answers for ``claims_operator_backing`` (i5/i5b: the 1.24 incident class)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from strata.scope_manager import ScopeManager, ungiven_operator_reason
from tests.test_125_b4_backing import OP, _answer, _client, _memory
from tests.test_scope_manager import NEW_CONTRIBUTION, SCOPE, STRATUM

RULE = "Every production deploy must have two approvals before it ships."
ECHO = "Production deploys here need two approvals before they ship."


def _run(decision: str, kind: str, ops: list[dict] | None = None):  # noqa: ANN202
    fields = {
        "decision": decision,
        "reasoning": ungiven_operator_reason([OP]) if decision == "decline" else "Fine.",
        "restates_operator": [OP],
        "claims_operator_backing": False,
    }
    if ops is not None:
        fields["directive_ops"] = ops
    return ScopeManager(client=_client(_answer(**fields))).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=None,
        recent_contributions=[],
        new_contribution=replace(NEW_CONTRIBUTION, content=ECHO, proposed_classification=kind),
        operator_memory=_memory(RULE),
    )


@pytest.mark.parametrize("kind", ["directive", "context"])
def test_the_judges_own_decline_of_an_uncited_echo_stands(kind: str) -> None:
    judgment = _run("decline", kind)
    assert judgment.decision == "decline"
    assert not judgment.directive_ops


def test_an_admitted_uncited_echo_is_declined_by_the_engine() -> None:
    judgment = _run("accept_as_directive", "directive", [{"op": "append"}])  # i5b: bare append
    assert judgment.decision == "decline"
    assert not judgment.directive_ops and judgment.new_summary is None
