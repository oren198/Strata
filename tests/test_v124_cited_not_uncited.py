"""ADR 0020 D14, slice 1i: a contribution that cites the operator directive is not uncited.

Gate 2 saw the judge decline cited contributions with the D14 reason on its FIRST answer. Part 1
is one prompt sentence (``CITED_IS_NOT_UNCITED``, main prompt only). Part 2 is the engine backstop:
an exact D14 decline of a contribution that cites EVERY directive it names gets ONE re-ask;
whatever comes back goes through every gate unchanged, and a second exact decline stands with a
note. No live judge.
"""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from strata.judge_usage import call_kind_from_request
from strata.scope_manager import (
    _BATCH_SYSTEM_PROMPT,
    _SYSTEM_PROMPT,
    CITED_IS_NOT_UNCITED,
    OperatorItem,
    ScopeManager,
    ungiven_operator_reason,
)
from tests.test_scope_manager import (
    NEW_CONTRIBUTION,
    SCOPE,
    SECOND_CONTRIBUTION,
    STRATUM,
    _fake_response,
)
from tests.test_v19_138_attribution import EMPTY, TAG, UNRELATED, _accept, _judge, _judge_calls

pytestmark = pytest.mark.usefixtures("relation_stub")

OTHER = OperatorItem(
    id="op_other02",
    kind="directive",
    content="Every deploy must be announced in the ops channel.",
    subject="deploy-announcement",
    created_at="2026-01-01T00:00:00+00:00",
)
CITED = f"Releases are tagged before they are published, per operator directive {TAG.id}."
REASON = ungiven_operator_reason([TAG.id])
MEMORY = [("g_exec", [TAG])]
MEMORY2 = [("g_exec", [TAG, OTHER])]


def _decline(reason: str = REASON) -> dict:
    return {"decision": "decline", "reasoning": reason, "directive_ops": [], "new_context": None}


def _flat(text: str) -> str:
    return " ".join(text.split())


# -- part 1: the prompt ------------------------------------------------------------------------


def test_the_cited_constant_is_pinned_literally():
    assert CITED_IS_NOT_UNCITED == (
        "A contribution that already says 'per operator directive <id>' for that directive is "
        "cited: judge it as usual, and never decline it for a missing citation."
    )


def test_the_clause_is_in_the_main_prompts_and_not_in_the_uncited_reask():
    assert CITED_IS_NOT_UNCITED in _flat(_SYSTEM_PROMPT)
    assert CITED_IS_NOT_UNCITED in _flat(_BATCH_SYSTEM_PROMPT)
    assert "{CITED_IS_NOT_UNCITED}" not in _SYSTEM_PROMPT
    uncited = "Releases are tagged before they are published."
    _judgment, client = _judge(_accept(uncited), _decline(), content=uncited)
    reask = client.messages.create.call_args_list[1].kwargs["messages"][-1]["content"]
    text = "".join(b.get("text", "") for b in reask if isinstance(b, dict))
    assert CITED_IS_NOT_UNCITED not in text


# -- part 2: the backstop, single path ---------------------------------------------------------


def test_3_a_decline_naming_another_rendered_id_than_the_one_cited_stands_with_no_reask():
    reason_b = ungiven_operator_reason([OTHER.id])
    judgment, client = _judge(_decline(reason_b), memory=MEMORY2, content=CITED)
    assert len(_judge_calls(client)) == 1
    assert judgment.decision == "decline"


def test_4_a_fake_citation_stands_with_no_reask():
    fake = "Releases are tagged before they are published, per operator directive op_fake999."
    judgment, client = _judge(_decline(), content=fake)  # decline names the rendered id
    assert len(_judge_calls(client)) == 1 and judgment.decision == "decline"
    judgment, client = _judge(_decline(ungiven_operator_reason(["op_fake999"])), content=fake)
    assert len(_judge_calls(client)) == 1 and judgment.decision == "decline"


def test_5_a_partial_citation_stands_with_no_reask():
    both = ungiven_operator_reason([TAG.id, OTHER.id])
    judgment, client = _judge(_decline(both), memory=MEMORY2, content=CITED)
    assert len(_judge_calls(client)) == 1 and judgment.decision == "decline"


def test_6_a_decline_with_any_other_reasoning_stands_with_no_reask():
    judgment, client = _judge(_decline("Not a fit for this scope."), content=CITED)
    assert len(_judge_calls(client)) == 1 and judgment.decision == "decline"
    near = _decline(REASON.replace("contribute again.", "contribute again!"))
    judgment, client = _judge(near, content=CITED)
    assert len(_judge_calls(client)) == 1


def test_7_an_uncited_contribution_is_unchanged_the_d14_decline_stands():
    uncited = "Releases are tagged before they are published."
    judgment, client = _judge(_accept(uncited), _decline(), content=uncited)
    assert judgment.decision == "decline" and judgment.reasoning == REASON
    assert len(_judge_calls(client)) == 2
    assert call_kind_from_request(_judge_calls(client)[1].kwargs) == "attribution_echo_recheck"


# -- part 2: the backstop, batch path ----------------------------------------------------------


def _batch(first: dict, second: dict | None, *, memory=MEMORY, text: str = CITED):
    client = MagicMock()
    client.messages.create.side_effect = [
        _fake_response(first),
        *([_fake_response(second)] if second is not None else []),
    ]
    echoing = replace(NEW_CONTRIBUTION, content=text, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    judgment = ScopeManager(client=client).judge_batch(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contributions=[echoing, other],
        operator_memory=memory,
    )
    return judgment, client, echoing, other


def _verdicts(echoing, other, first_reason: str, context: str, first_decision="decline") -> dict:
    return {
        "verdicts": [
            {"contribution_id": echoing.id, "decision": first_decision, "reasoning": first_reason},
            {"contribution_id": other.id, "decision": "accept_as_context", "reasoning": "b"},
        ],
        "directive_ops": [],
        "new_context": context,
    }


def test_8b_batch_a_decline_naming_another_id_stands_with_no_reask():
    echoing = replace(NEW_CONTRIBUTION, content=CITED, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _verdicts(echoing, other, ungiven_operator_reason([OTHER.id]), UNRELATED)
    judgment, client, echoing, other = _batch(first, None, memory=MEMORY2)
    assert len(_judge_calls(client)) == 1
    assert {v.contribution_id: v.decision for v in judgment.verdicts}[echoing.id] == "decline"
