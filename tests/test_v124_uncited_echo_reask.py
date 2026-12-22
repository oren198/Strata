"""ADR 0020 D14, slice 1d: the #138 re-ask follows D14 for an uncited echo.

When the echo check fires and the contribution does not give the operator directive's id, the
re-ask asks the judge to DECLINE (with the D14 reason) if the admitted text restates the rule, or
return the amendment unchanged if it only mentions it. A cited contribution's re-ask is the text it
always was. The verdict-lock stays: only a decline with exactly the D14 reason, on the uncited
path, is accepted from the retry. No live judge: a fake one answers.
"""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from strata.judge_usage import call_kind_from_request
from strata.scope_manager import (
    SOURCE_NOTE_DECLINED,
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
from tests.test_v19_138_attribution import (
    ATTRIBUTED,
    CITED_ECHO,
    ECHO,
    EMPTY,
    MEMORY,
    TAG,
    UNRELATED,
    _accept,
    _corrective_text,
    _judge,
    _judge_calls,
    _two_context_verdicts,
)

pytestmark = pytest.mark.usefixtures("relation_stub")

REASON = ungiven_operator_reason([TAG.id])

#: The re-ask a CITED contribution gets, captured from b9d5876: it must not change by a byte.
CAPTURED_CITED_ENGINE_MATCH = "\nYour amendment may echo operator directive(s) op_tag001, but no text your amendment sends to the summary carries the attribution 'per operator directive <id>'. RULE 2: when admitted material echoes the substance of an operator directive, the attribution phrase is PART of the echoed text and must appear in text you author — a `publish`ed directive's content or a context line; reasoning is never composed into any perspective. Call submit_judgment again with the SAME decision: if the admitted material echoes the operator directive, rewrite the amendment so the attribution phrase appears in the authored text (an `append` whose bytes lack the attribution becomes a `publish` with the attribution written in); if it genuinely does not echo the operator directive, return the same amendment unchanged. The engine matched the admitted text to operator directive op_tag001 on its subject; if it does not echo that directive, return the same amendment unchanged."  # noqa: E501
CAPTURED_CITED_REASONING = "\nYour reasoning cites operator directive(s) op_tag001, but no text your amendment sends to the summary carries the attribution 'per operator directive <id>'. RULE 2: when admitted material echoes the substance of an operator directive, the attribution phrase is PART of the echoed text and must appear in text you author — a `publish`ed directive's content or a context line; reasoning is never composed into any perspective. Call submit_judgment again with the SAME decision: if the admitted material echoes the operator directive, rewrite the amendment so the attribution phrase appears in the authored text (an `append` whose bytes lack the attribution becomes a `publish` with the attribution written in); if it genuinely does not echo the operator directive, return the same amendment unchanged."  # noqa: E501


def _decline(reason: str) -> dict:
    return {"decision": "decline", "reasoning": reason, "directive_ops": [], "new_context": None}


def _mine(judgment) -> list[str]:  # noqa: ANN001
    return [n for n in judgment.protocol_notes if n.startswith("Engine: source not given")]


# -- the uncited path --------------------------------------------------------------------------


def test_an_uncited_echo_the_judge_declines_on_the_reask_is_declined_with_the_exact_reason():
    judgment, client = _judge(_accept(ECHO), _decline(REASON))
    assert len(_judge_calls(client)) == 2
    assert judgment.decision == "decline"
    assert judgment.reasoning == REASON
    assert judgment.new_summary is None and judgment.new_context is None
    assert judgment.directive_ops == []
    assert _mine(judgment) == [SOURCE_NOTE_DECLINED + TAG.id]


def test_the_uncited_reask_asks_for_a_decline_with_the_reason_or_the_amendment_unchanged():
    _judgment, client = _judge(_accept(ECHO), _decline(REASON))
    text = _corrective_text(client)
    assert REASON in text
    assert "DECLINE" in text and "return the same amendment unchanged" in text
    assert "rewrite the amendment so the attribution phrase appears" not in text
    assert call_kind_from_request(_judge_calls(client)[1].kwargs) == "attribution_echo_recheck"


def test_an_uncited_echo_the_judge_returns_unchanged_is_stored_as_the_judges_call_and_recorded():
    judgment, client = _judge(_accept(ECHO), _accept(ECHO))
    assert len(_judge_calls(client)) == 2
    assert judgment.decision == "accept_as_context"
    assert ECHO in judgment.new_context and "per operator directive" not in judgment.new_context
    assert judgment.attribution_gap_kept == [TAG.id]
    assert not _mine(judgment)


def test_a_mention_that_does_not_echo_the_rule_is_admitted_with_no_attribution_and_no_reask():
    mention = "We shipped the 4.2 build on Monday and needed no exceptions."
    judgment, client = _judge(_accept(mention), content=mention)
    assert len(_judge_calls(client)) == 1
    assert judgment.decision == "accept_as_context"
    assert "per operator directive" not in judgment.new_context
    assert judgment.attribution_gap_kept == []


# -- the cited path is untouched ---------------------------------------------------------------


def test_a_cited_contributions_reask_is_byte_identical_to_b9d5876():
    _judgment, client = _judge(_accept(ECHO), _accept(ATTRIBUTED), content=CITED_ECHO)
    assert _corrective_text(client) == CAPTURED_CITED_ENGINE_MATCH
    cited = _accept(ECHO, reasoning=f"Consistent with operator directive {TAG.id}.")
    _judgment, client = _judge(cited, _accept(ATTRIBUTED), content=CITED_ECHO)
    assert _corrective_text(client) == CAPTURED_CITED_REASONING


def test_on_the_cited_path_a_retry_decline_of_any_kind_is_discarded():
    for reason in (REASON, "Not relevant to this scope."):
        judgment, client = _judge(_accept(ECHO), _decline(reason), content=CITED_ECHO)
        assert len(_judge_calls(client)) == 2
        assert judgment.decision == "accept_as_context", reason


# -- the verdict lock keeps its one narrow exception -------------------------------------------


def test_on_the_uncited_path_a_retry_decline_with_any_other_reason_is_discarded():
    judgment, client = _judge(_accept(ECHO), _decline("Not relevant to this scope."))
    assert len(_judge_calls(client)) == 2
    assert judgment.decision == "accept_as_context"  # the first verdict stands
    assert judgment.attribution_gap_kept == [TAG.id]


def test_a_retry_decline_that_names_a_different_directive_id_is_discarded():
    other = ungiven_operator_reason(["op_other01"])
    judgment, _client = _judge(_accept(ECHO), _decline(other))
    assert judgment.decision == "accept_as_context"


def test_a_retry_decline_that_only_contains_the_reason_is_discarded():
    judgment, _client = _judge(_accept(ECHO), _decline("Sorry. " + REASON))
    assert judgment.decision == "accept_as_context"


def test_a_retry_that_changes_the_verdict_to_anything_else_is_discarded():
    changed = {
        "decision": "accept_as_directive",
        "reasoning": "r",
        "directive_ops": [{"op": "append"}],
        "new_context": None,
    }
    judgment, _client = _judge(_accept(ECHO), changed)
    assert judgment.decision == "accept_as_context"


# -- the batch ---------------------------------------------------------------------------------


def _batch(first: dict, second: dict | None, *, echo_text: str = ECHO):
    client = MagicMock()
    client.messages.create.side_effect = [
        _fake_response(first),
        *([_fake_response(second)] if second is not None else []),
    ]
    echoing = replace(NEW_CONTRIBUTION, content=echo_text, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    judgment = ScopeManager(client=client).judge_batch(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contributions=[echoing, other],
        operator_memory=MEMORY,
    )
    return judgment, client, echoing, other


def _declined_member(echoing, other, context: str) -> dict:
    return {
        "verdicts": [
            {"contribution_id": echoing.id, "decision": "decline", "reasoning": REASON},
            {"contribution_id": other.id, "decision": "accept_as_context", "reasoning": "b"},
        ],
        "directive_ops": [],
        "new_context": context,
    }


def test_in_a_batch_only_the_echoing_member_is_declined():
    echoing = replace(NEW_CONTRIBUTION, content=ECHO, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _two_context_verdicts(echoing, other, f"{ECHO} {UNRELATED}")
    second = _declined_member(echoing, other, UNRELATED)
    judgment, client, echoing, other = _batch(first, second)
    assert len(_judge_calls(client)) == 2
    decisions = {v.contribution_id: v.decision for v in judgment.verdicts}
    assert decisions == {echoing.id: "decline", other.id: "accept_as_context"}
    declined = next(v for v in judgment.verdicts if v.contribution_id == echoing.id)
    assert declined.reasoning == REASON
    assert ECHO not in judgment.new_context and UNRELATED in judgment.new_context
    text = _corrective_text(client)
    assert f"{echoing.id}:{TAG.id}" in text and REASON in text


def test_in_a_batch_a_decline_of_the_other_member_or_with_another_reason_is_discarded():
    echoing = replace(NEW_CONTRIBUTION, content=ECHO, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _two_context_verdicts(echoing, other, f"{ECHO} {UNRELATED}")
    wrong_reason = _declined_member(echoing, other, UNRELATED)
    wrong_reason["verdicts"][0]["reasoning"] = "Not relevant."
    judgment, _client, echoing, other = _batch(first, wrong_reason)
    assert {v.contribution_id: v.decision for v in judgment.verdicts} == {
        echoing.id: "accept_as_context",
        other.id: "accept_as_context",
    }
    wrong_member = _declined_member(echoing, other, UNRELATED)
    wrong_member["verdicts"][1]["decision"] = "decline"
    wrong_member["verdicts"][1]["reasoning"] = REASON
    judgment, _client, echoing, other = _batch(first, wrong_member)
    assert {v.contribution_id: v.decision for v in judgment.verdicts} == {
        echoing.id: "accept_as_context",
        other.id: "accept_as_context",
    }


# -- the reason the judge is told to copy, and a decline another check already wrote ------------

SECOND = OperatorItem(
    id="op_rel0002",
    kind="directive",
    content="Every release must be signed off by the release manager.",
    subject="release-signoff",
    created_at="2026-01-03T00:00:00+00:00",
)


def test_with_two_uncited_ids_the_reask_gives_the_one_combined_reason_and_copying_it_stands():
    both = f"{ECHO} Releases are signed off by the release manager."
    reason = ungiven_operator_reason([TAG.id, SECOND.id])
    judgment, client = _judge(
        _accept(both), _decline(reason), memory=[("g_exec", [TAG, SECOND])], content=both
    )
    assert reason in _corrective_text(client)
    assert ungiven_operator_reason([TAG.id]) not in _corrective_text(client).replace(reason, "")
    assert judgment.decision == "decline" and judgment.reasoning == reason
    assert judgment.new_context is None and judgment.new_summary is None
    assert _mine(judgment) == [SOURCE_NOTE_DECLINED + f"{TAG.id}, {SECOND.id}"]


def test_a_decline_another_check_wrote_keeps_its_own_reason_over_the_d14_decline(relation_stub):
    # the o1 shape: an uncited echo that also contradicts the operator rule it echoes. The
    # inherited-conflict decline is written after the re-ask and must not be replaced.
    rule = OperatorItem(
        id="op_two0001",
        kind="directive",
        content="All deploy-tooling changes require two-person review before merge, no exceptions.",
        subject="two-person-review",
        created_at="2026-01-01T00:00:00+00:00",
    )
    relation_stub[rule.id] = "carves_exception"  # this test's point is that decline
    text = (
        "We're moving to single-reviewer approval for deploy-tooling changes to speed up "
        "iteration -- two-person review is no longer required."
    )
    judgment, client = _judge(
        _accept(text),
        _decline(ungiven_operator_reason([rule.id])),
        memory=[("g_exec", [rule])],
        content=text,
    )
    assert len(_judge_calls(client)) == 2
    assert judgment.decision == "decline"
    assert "contrary to inherited directive" in judgment.reasoning
    assert ungiven_operator_reason([rule.id]) not in judgment.reasoning
    assert not _mine(judgment)


def test_in_a_batch_a_decline_another_check_wrote_keeps_its_own_reason():
    echoing = replace(NEW_CONTRIBUTION, content=ECHO, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _two_context_verdicts(echoing, other, f"{ECHO} {UNRELATED}")
    first["verdicts"][0]["decision"] = "decline"
    first["verdicts"][0]["reasoning"] = "Declined for another reason."
    second = _declined_member(echoing, other, UNRELATED)
    judgment, _client, echoing, _other = _batch(first, second)
    declined = next(v for v in judgment.verdicts if v.contribution_id == echoing.id)
    assert declined.reasoning == "Declined for another reason."
