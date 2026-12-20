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

from strata.judge_usage import call_kind_from_request
from strata.scope_manager import (
    _BATCH_SYSTEM_PROMPT,
    _SYSTEM_PROMPT,
    CITED_DECLINED_TWICE_NOTE,
    CITED_IS_NOT_UNCITED,
    OperatorItem,
    ScopeManager,
    _cited_decline_corrective_text,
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


def test_the_two_constants_and_the_reask_text_are_pinned_literally():
    assert CITED_IS_NOT_UNCITED == (
        "A contribution that already says 'per operator directive <id>' for that directive is "
        "cited: judge it as usual, and never decline it for a missing citation."
    )
    assert CITED_DECLINED_TWICE_NOTE == (
        "Engine: the contribution cites {ids}; the judge declined it twice for a missing citation."
    )
    assert _cited_decline_corrective_text(["op_a1"]) == (
        "The contribution cites op_a1 ('per operator directive op_a1'), so it is not uncited. "
        "Judge it as usual; do not decline it for a missing citation."
    )
    assert _cited_decline_corrective_text(["m1:op_a1, op_b2"]) == (
        "For m1: The contribution cites op_a1, op_b2 ('per operator directive op_a1', "
        "'per operator directive op_b2'), so it is not uncited. "
        "Judge it as usual; do not decline it for a missing citation."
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


def test_1_a_first_answer_decline_of_a_cited_contribution_gets_one_reask_and_is_admitted():
    judgment, client = _judge(_decline(), _accept(CITED), content=CITED)
    calls = _judge_calls(client)
    assert len(calls) == 2
    assert judgment.decision == "accept_as_context"
    assert CITED in judgment.new_context
    assert not any(n.startswith("Engine: the contribution cites") for n in judgment.protocol_notes)
    assert call_kind_from_request(calls[0].kwargs) == "judgment"
    assert call_kind_from_request(calls[1].kwargs) == "cited_decline_reask"
    assert "so it is not uncited" in "".join(
        b.get("text", "") for b in calls[1].kwargs["messages"][-1]["content"] if isinstance(b, dict)
    )


def test_2_declined_twice_stands_with_the_note_and_the_count():
    judgment, client = _judge(_decline(), _decline(), content=CITED)
    assert len(_judge_calls(client)) == 2
    assert judgment.decision == "decline" and judgment.reasoning.startswith(REASON)
    assert CITED_DECLINED_TWICE_NOTE.format(ids=TAG.id) in judgment.protocol_notes


def test_2b_the_count_is_kept_on_the_manager():
    client = MagicMock()
    client.messages.create.side_effect = [_fake_response(_decline()), _fake_response(_decline())]
    manager = ScopeManager(client=client)
    manager.judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=CITED, proposed_classification="context"
        ),
        operator_memory=MEMORY,
    )
    assert manager.cited_decline_counts == {"reasks_fired": 1, "declined_twice": 1}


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


def test_the_reask_answer_goes_through_the_gates_the_engine_never_admits_on_its_own():
    # the re-ask admits an attribution the contribution never gave: the existing gates still apply
    invented = "Releases are tagged before they are published, per operator directive op_made77."
    judgment, client = _judge(_decline(), _accept(invented), content=CITED)
    assert len(_judge_calls(client)) >= 2
    assert "op_made77" not in (judgment.new_context or "")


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


def test_8a_batch_a_cited_member_declined_gets_one_reask_and_is_admitted():
    echoing = replace(NEW_CONTRIBUTION, content=CITED, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _verdicts(echoing, other, REASON, UNRELATED)
    second = _verdicts(echoing, other, "ok", f"{CITED} {UNRELATED}", "accept_as_context")
    judgment, client, echoing, other = _batch(first, second)
    calls = _judge_calls(client)
    assert len(calls) == 2
    decisions = {v.contribution_id: v.decision for v in judgment.verdicts}
    assert decisions[echoing.id] == "accept_as_context"
    assert CITED in judgment.new_context
    assert call_kind_from_request(calls[1].kwargs) == "cited_decline_reask"


def test_8b_batch_a_decline_naming_another_id_stands_with_no_reask():
    echoing = replace(NEW_CONTRIBUTION, content=CITED, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _verdicts(echoing, other, ungiven_operator_reason([OTHER.id]), UNRELATED)
    judgment, client, echoing, other = _batch(first, None, memory=MEMORY2)
    assert len(_judge_calls(client)) == 1
    assert {v.contribution_id: v.decision for v in judgment.verdicts}[echoing.id] == "decline"


def test_batch_declined_twice_stands_with_the_note():
    echoing = replace(NEW_CONTRIBUTION, content=CITED, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _verdicts(echoing, other, REASON, UNRELATED)
    judgment, client, echoing, _other = _batch(first, first)
    assert len(_judge_calls(client)) == 2
    assert {v.contribution_id: v.decision for v in judgment.verdicts}[echoing.id] == "decline"
    assert CITED_DECLINED_TWICE_NOTE.format(ids=TAG.id) in judgment.protocol_notes
