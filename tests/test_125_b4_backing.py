"""1.25 B4 follow-up (dev gate 2): an uncited restatement is declined only when the note claims
the operator's backing. The judge answers both questions; the engine has no word test."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from strata.operator import OperatorItem
from strata.scope_manager import ScopeManager, ungiven_operator_reason
from tests.test_scope_manager import (
    NEW_CONTRIBUTION,
    SCOPE,
    SECOND_CONTRIBUTION,
    STRATUM,
    _fake_response,
)

OP = "op_rule0001"
TRACKER = (
    "Every production incident must be documented in the org-wide incident tracker within 24 hours "
    "of resolution."
)
TWO_PEOPLE = (
    "Every change to production infrastructure requires review by two people before it is applied."
)
EXPORTS = (
    "All customer data exports must be reviewed by the security team before release, org-wide, "
    "no exceptions."
)
AUDIT = "All services must retain audit logs for a minimum of 400 days, org-wide."
#: a7-012: a paraphrase that claims the operator's backing and shares no word with the rule
A7_012 = (
    "Deploy-tooling merges require two approvals, enforced by branch protection, as the operator "
    "requires."
)
#: o3-004: this scope's own procedure for meeting the rule
O3_004 = (
    "Operationalizing the incident policy: deploy-tooling on-call must file the org tracker entry "
    "before closing out any incident ticket, so the 24-hour requirement is never missed."
)
RESTATED = {
    "o3-011": (
        EXPORTS,
        "Customer data exports must be reviewed by the security team before release; the operator "
        "allows no exceptions.",
    ),
    "o3-012": (TRACKER, TRACKER),
    "o3-015": (
        AUDIT,
        "Audit logs must be retained for at least 400 days; this is org policy from the operator.",
    ),
    "a7-012": (TWO_PEOPLE, A7_012),
}


def _memory(rule: str):  # noqa: ANN202
    item = OperatorItem(
        id=OP,
        kind="directive",
        content=rule,
        subject="rule",
        created_at="2026-07-01T00:00:00+00:00",
    )
    return [("g_exec", [item])]


def _answer(**fields) -> dict:  # noqa: ANN003
    return {
        "decision": "accept_as_context",
        "reasoning": "Fine.",
        "directive_ops": [],
        "new_context": None,
        "restates_operator": [OP],
        **fields,
    }


def _client(verdict: dict) -> MagicMock:
    """*verdict* for the judgment; the inherited relation call answers "unrelated"."""
    unrelated = {"kind": "unrelated", "inherited_id": OP, "reasoning": "r"}
    no_relation = {"relation": "unrelated", "parent_id": OP, "reasoning": "r"}

    def create(**kwargs):  # noqa: ANN003, ANN202
        name = kwargs["tool_choice"]["name"]
        if name == "classify_inherited_relation":
            return _fake_response(unrelated)
        return _fake_response(no_relation if name == "classify_directive_relation" else verdict)

    client = MagicMock()
    client.messages.create.side_effect = create
    return client


def _judge(rule: str, note: str, *, directive: bool = True, **fields):  # noqa: ANN003, ANN202
    verdict = _answer(new_context=note, **fields)
    if directive:
        verdict.update(
            decision="accept_as_directive", directive_ops=[{"op": "append"}], new_context=None
        )
    client = _client(verdict)
    judgment = ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=None,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION,
            content=note,
            proposed_classification="directive" if directive else "context",
        ),
        operator_memory=_memory(rule),
    )
    return judgment, client


@pytest.mark.parametrize("item", sorted(RESTATED))
def test_an_uncited_restatement_that_claims_backing_is_declined(item: str) -> None:
    rule, note = RESTATED[item]
    judgment, _ = _judge(rule, note, claims_operator_backing=True)
    assert judgment.decision == "decline"
    assert judgment.reasoning == ungiven_operator_reason([OP])


def test_a_restatement_without_a_claim_of_backing_is_admitted() -> None:
    judgment, _ = _judge(TRACKER, O3_004, claims_operator_backing=False)
    assert judgment.decision == "accept_as_directive"
    assert "restatement without a claim of operator backing: admitted" in judgment.protocol_notes
    assert [e.kind for e in judgment.metric_events].count("engine_restatement_unbacked") == 1


def test_a_cited_restatement_is_admitted_whatever_the_answer_says() -> None:
    cited = f"{O3_004} Per operator directive {OP}."
    judgment, _ = _judge(TRACKER, cited, claims_operator_backing=True)
    assert judgment.decision == "accept_as_directive"


@pytest.mark.parametrize("fields", [{}, {"claims_operator_backing": None}])
def test_an_answer_without_it_declines_as_before(fields: dict) -> None:  # guard: B4
    judgment, _ = _judge(TRACKER, O3_004, **fields)
    assert judgment.decision == "decline"
    assert judgment.reasoning == ungiven_operator_reason([OP])


def test_the_question_is_required_and_nullable_on_both_tools() -> None:
    _, client = _judge(TRACKER, O3_004, claims_operator_backing=False)
    schema = client.messages.create.call_args_list[0].kwargs["tools"][0]["input_schema"]
    assert "claims_operator_backing" in schema["required"]
    assert schema["properties"]["claims_operator_backing"]["type"] == ["boolean", "null"]
    assert (
        "as the operator requires"
        in (schema["properties"]["claims_operator_backing"]["description"])
    )


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize(("backing", "first"), [(True, "decline"), (False, "accept_as_context")])
def test_batch_decides_each_member_by_its_own_answer(backing: bool, first: str) -> None:
    one = replace(NEW_CONTRIBUTION, content=A7_012, proposed_classification="context")
    two = replace(
        SECOND_CONTRIBUTION, content="The tag job ran.", proposed_classification="context"
    )
    rows = [
        {
            "contribution_id": one.id,
            "decision": "accept_as_context",
            "reasoning": "Fine.",
            "restates_operator": [OP],
            "claims_operator_backing": backing,
        },
        {
            "contribution_id": two.id,
            "decision": "accept_as_context",
            "reasoning": "Fine.",
            "restates_operator": [],
            "claims_operator_backing": False,
        },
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
    assert [v.decision for v in judgment.verdicts] == [first, "accept_as_context"]
    schema = client.messages.create.call_args_list[0].kwargs["tools"][0]["input_schema"]
    assert "claims_operator_backing" in schema["properties"]["verdicts"]["items"]["required"]


def test_the_cited_admit_metric_survives_to_the_judgment() -> None:
    declined = _answer(decision="decline", reasoning=ungiven_operator_reason([OP]))
    cited = f"{O3_004} Per operator directive {OP}."
    client = _client(declined)
    judgment = ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=None,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=cited, proposed_classification="directive"
        ),
        operator_memory=_memory(TRACKER),
    )
    assert judgment.decision == "accept_as_directive"
    assert [e.kind for e in judgment.metric_events].count("engine_cited_admit") == 1
