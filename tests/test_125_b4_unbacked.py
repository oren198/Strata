"""1.25 B4 (dev gate 2c, a7-005): the judge's own missing-citation decline of a note that claims
no operator backing is admitted by the engine; with a claim, or no answer, it stands."""

from __future__ import annotations

from dataclasses import replace

import pytest

from strata.scope_manager import ScopeManager, ungiven_operator_reason
from tests.test_125_b4_backing import OP, RESTATED, TWO_PEOPLE, _answer, _client, _memory
from tests.test_scope_manager import NEW_CONTRIBUTION, SCOPE, SECOND_CONTRIBUTION, STRATUM

A7_005 = "Deploy-tooling merges require two approvals, enforced by branch protection."
UNBACKED = "D14 decline without a claim of operator backing: admitted"


def _run(rule: str, note: str, *, kind: str = "directive", reason: str | None = None, **fields):  # noqa: ANN003, ANN202
    client = _client(
        _answer(
            decision="decline",
            reasoning=reason or ungiven_operator_reason([OP]),
            restates_operator=[OP],
            **fields,
        )
    )
    return ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=None,
        recent_contributions=[],
        new_contribution=replace(NEW_CONTRIBUTION, content=note, proposed_classification=kind),
        operator_memory=_memory(rule),
    )


@pytest.mark.parametrize("kind", ["directive", "context"])
def test_an_unbacked_missing_citation_decline_is_admitted(kind: str) -> None:
    judgment = _run(TWO_PEOPLE, A7_005, kind=kind, claims_operator_backing=False)
    assert judgment.decision == f"accept_as_{kind}"
    assert UNBACKED in judgment.protocol_notes
    kinds = [e.kind for e in judgment.metric_events]
    assert kinds.count("engine_unbacked_decline_admitted") == 1
    assert "engine_restatement_unbacked" not in kinds
    entered = judgment.new_summary
    assert A7_005 in entered.context + " ".join(d.content for d in entered.directives)


@pytest.mark.parametrize("item", sorted(RESTATED))
@pytest.mark.parametrize("backing", [True, None])
def test_with_a_claim_or_no_answer_the_decline_stands(item: str, backing: bool | None) -> None:
    rule, note = RESTATED[item]
    assert _run(rule, note, claims_operator_backing=backing).decision == "decline"


@pytest.mark.parametrize(
    "reason",
    [
        f"{ungiven_operator_reason([OP])} It also contradicts {OP}.",
        f"This contradicts operator directive {OP}.",
        ungiven_operator_reason(["op_nowhere"]),
    ],
)
def test_a_decline_on_another_ground_or_an_unshown_id_stands(reason: str) -> None:
    judgment = _run(TWO_PEOPLE, A7_005, reason=reason, claims_operator_backing=False)
    assert judgment.decision == "decline"


def test_a_decline_that_also_says_the_note_replaces_a_rule_stands() -> None:
    judgment = _run(TWO_PEOPLE, A7_005, claims_operator_backing=False, replaces=[OP])
    assert judgment.decision == "decline"
    assert UNBACKED not in judgment.protocol_notes


@pytest.mark.parametrize(
    ("backing", "expected"), [(False, "accept_as_context"), (True, "decline"), (None, "decline")]
)
def test_batch_applies_the_same_rule_per_member(backing: bool | None, expected: str) -> None:
    one = replace(NEW_CONTRIBUTION, content=A7_005, proposed_classification="context")
    two = replace(
        SECOND_CONTRIBUTION, content="The tag job ran.", proposed_classification="context"
    )
    rows = [
        {
            "contribution_id": one.id,
            "decision": "decline",
            "reasoning": ungiven_operator_reason([OP]),
            "restates_operator": [OP],
            "claims_operator_backing": backing,
        },
        {"contribution_id": two.id, "decision": "accept_as_context", "reasoning": "Fine."},
    ]
    client = _client({"verdicts": rows, "directive_ops": [], "new_context": "The tag job ran."})
    judgment = ScopeManager(client=client).judge_batch(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=None,
        recent_contributions=[],
        new_contributions=[one, two],
        operator_memory=_memory(TWO_PEOPLE),
    )
    assert [v.decision for v in judgment.verdicts] == [expected, "accept_as_context"]
    assert (A7_005 in judgment.new_summary.context) is (backing is False)
