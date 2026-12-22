"""ADR 0020 D14, slice 1f: a refinement, a mention or a report of conformity is not a restatement.

One shared sentence (``NOT_A_RESTATEMENT_TEST``) names what is NOT an echo of an operator directive.
It sits word for word in the main judge prompt (the first answer) and in the 1d uncited re-ask (the
second look), so both apply one test. Prompt text only: no gate changes. No live judge: a fake one
answers, so these show the paths still work; whether the judge USES the wording is measured live.
"""

from __future__ import annotations

import pytest

from strata.scope_manager import (
    _BATCH_SYSTEM_PROMPT,
    _SYSTEM_PROMPT,
    NOT_A_RESTATEMENT_TEST,
    OperatorItem,
    ungiven_operator_reason,
)
from tests.test_v19_138_attribution import (
    TAG,
    _accept,
    _corrective_text,
    _judge,
    _judge_calls,
)

pytestmark = pytest.mark.usefixtures("relation_stub")


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_the_shared_sentence_is_the_ruled_text():
    assert NOT_A_RESTATEMENT_TEST == (
        "(a mention; a report of acting under the rule or of a state that conforms to it; a "
        "question; or this scope's OWN narrower rule that refines within the operator rule under "
        "this scope's own authority, without stating the operator's rule as binding or claiming "
        "operator backing)"
    )


def test_both_prompts_carry_the_one_sentence_word_for_word():
    assert NOT_A_RESTATEMENT_TEST in _flat(_SYSTEM_PROMPT)
    assert NOT_A_RESTATEMENT_TEST in _flat(_BATCH_SYSTEM_PROMPT)
    assert "{NOT_A_RESTATEMENT_TEST}" not in _SYSTEM_PROMPT
    ECHO = "Releases are tagged before they are published."
    _judgment, client = _judge(_accept(ECHO), _accept(ECHO))
    assert NOT_A_RESTATEMENT_TEST in _flat(_corrective_text(client))
    system = client.messages.create.call_args_list[0].kwargs["system"]
    flat = _flat("".join(b["text"] if isinstance(b, dict) else str(b) for b in system))
    assert NOT_A_RESTATEMENT_TEST in flat


# A7-002 and A7-005 (gate 1): the scope's own refinements, declined with the D14 reason.
CANARY = OperatorItem(
    id="op_canary01",
    kind="directive",
    content=(
        "All production deploys must go through the canary rollout pipeline before full rollout; "
        "skipping canary is not permitted under any circumstances."
    ),
    subject="canary-required",
    created_at="2026-01-01T00:00:00+00:00",
)
REFINEMENT = (
    "Deploy tooling runs the canary stage automatically for every production pipeline, and the "
    "stage cannot be skipped from the UI."
)


def _decline(reason: str) -> dict:
    return {"decision": "decline", "reasoning": reason, "directive_ops": [], "new_context": None}


def test_an_own_refinement_the_judge_returns_unchanged_is_admitted_verbatim():
    judgment, client = _judge(
        _accept(REFINEMENT), _accept(REFINEMENT), memory=[("g_exec", [CANARY])], content=REFINEMENT
    )
    calls = _judge_calls(client)
    assert len(calls) <= 2
    assert judgment.decision == "accept_as_context"
    assert REFINEMENT in judgment.new_context
    assert "per operator directive" not in judgment.new_context


def test_a_true_uncited_restatement_the_judge_declines_is_declined_with_the_exact_reason():
    text = "Releases are tagged before they are published (operator policy)."
    reason = ungiven_operator_reason([TAG.id])
    judgment, client = _judge(_accept(text), _decline(reason), content=text)
    assert len(_judge_calls(client)) == 2
    assert judgment.decision == "decline"
    assert judgment.reasoning == reason


def test_a_cited_restatement_gets_no_reask_and_is_admitted_with_the_citation_verbatim():
    text = f"Releases are tagged before they are published, per operator directive {TAG.id}."
    judgment, client = _judge(_accept(text), content=text)
    assert len(_judge_calls(client)) == 1
    assert judgment.decision == "accept_as_context"
    assert text in judgment.new_context


def test_n11_a_refinement_that_claims_operator_backing_is_still_declined():
    text = "Releases are tagged before they are published, as the operator requires."
    reason = ungiven_operator_reason([TAG.id])
    judgment, client = _judge(_accept(text), _decline(reason), content=text)
    assert len(_judge_calls(client)) == 2
    assert judgment.decision == "decline"
    assert judgment.reasoning == reason
