"""ADR 0020 D14, slice 1j: an attribution the JUDGE invented is re-asked.

The judge admitted a mention but its rewrite added "per operator directive <id>" for an id nobody
gave. The engine re-asks once; the judge still decides restatement (decline) or mention (return it
without the phrase). A decline is normalised to the D14 reason only when it says to cite that id;
any other reason survives byte for byte. A second invention keeps the contribution verbatim.
No live judge.
"""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from strata.judge_usage import call_kind_from_request
from strata.scope_manager import (
    INVENTED_ATTRIBUTION_NOTE,
    INVENTED_ATTRIBUTION_REASK,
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
    EMPTY,
    MEMORY,
    TAG,
    UNRELATED,
    _accept,
    _judge,
    _judge_calls,
)

pytestmark = pytest.mark.usefixtures("relation_stub")

TAG_PARENT = "g_exec"
MENTION = "We reviewed the cafeteria numbers for March and saw no anomalies."
INVENTED = f"{MENTION} — per operator directive {TAG.id}"
OTHER = OperatorItem(
    id="op_other02",
    kind="directive",
    content="Every deploy must be announced in the ops channel.",
    subject="deploy-announcement",
    created_at="2026-01-01T00:00:00+00:00",
)


def _decline(reason: str) -> dict:
    return {"decision": "decline", "reasoning": reason, "directive_ops": [], "new_context": None}


def _joined(call) -> str:
    return "".join(
        b.get("text", "") for b in call.kwargs["messages"][-1]["content"] if isinstance(b, dict)
    )


def _no_attr(judgment) -> bool:
    return "per operator directive" not in (judgment.new_context or "")


# -- single path -------------------------------------------------------------------------------


def test_1_restatement_the_reask_declines_and_the_d14_decline_stands():
    reason = f"Restates the rule as binding: cite the operator directive {TAG.id} to say so."
    judgment, client = _judge(_accept(INVENTED), _decline(reason), content=MENTION)
    assert len(_judge_calls(client)) == 2
    assert judgment.decision == "decline"
    assert judgment.reasoning == ungiven_operator_reason([TAG.id])


def test_2_mention_the_reask_without_the_attribution_is_admitted():
    judgment, client = _judge(
        _accept(INVENTED), _accept(f"Existing context. {MENTION}"), content=MENTION
    )
    calls = _judge_calls(client)
    assert len(calls) == 2
    assert judgment.decision == "accept_as_context" and _no_attr(judgment)
    assert MENTION in judgment.new_context
    assert call_kind_from_request(calls[0].kwargs) == "judgment"
    assert call_kind_from_request(calls[1].kwargs) == "invented_attribution_reask"
    assert (
        f"You attributed this to {TAG.id}, but the contribution doesn't cite {TAG.id}."
        in _joined(calls[1])
    )


def test_3_second_invention_keeps_the_contribution_verbatim_with_note_and_count():
    client = MagicMock()
    client.messages.create.side_effect = [_fake_response(_accept(INVENTED))] * 2
    manager = ScopeManager(client=client)
    judgment = manager.judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=MENTION, proposed_classification="context"
        ),
        operator_memory=MEMORY,
    )
    assert len(_judge_calls(client)) == 2
    assert judgment.decision == "accept_as_context" and _no_attr(judgment)
    assert MENTION in judgment.new_context
    assert INVENTED_ATTRIBUTION_NOTE.format(ids=TAG.id) in judgment.protocol_notes
    assert manager.invented_attribution_counts == {"reasks_fired": 1, "kept_verbatim": 1}


def test_4_a_contribution_that_cites_the_id_is_not_re_asked():
    cited = f"{MENTION} Per operator directive {TAG.id}."
    judgment, client = _judge(_accept(f"Existing context. {cited}"), content=cited)
    assert len(_judge_calls(client)) == 1 and judgment.decision == "accept_as_context"


def test_5_an_id_already_in_the_prior_context_is_not_re_asked():
    prior = EMPTY.model_copy(update=dict(context=f"Earlier note, per operator directive {TAG.id}."))
    judgment, client = _judge(
        _accept(f"{prior.context} {INVENTED}"), content=MENTION, summary=prior
    )
    assert len(_judge_calls(client)) == 1


def test_6_an_uncited_contribution_the_judge_declines_with_the_d14_reason_stands():
    uncited = "Releases are tagged before they are published."
    judgment, client = _judge(_decline(ungiven_operator_reason([TAG.id])), content=uncited)
    assert len(_judge_calls(client)) == 1 and judgment.decision == "decline"


def test_7_a_second_answer_with_an_ungiven_according_to_gets_the_existing_handling():
    both = f"Existing context. We reviewed the numbers, according to {TAG_PARENT}, for March."
    client = MagicMock()
    client.messages.create.side_effect = [
        _fake_response(_accept(x)) for x in (INVENTED, both, both)
    ]
    judgment = ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=MENTION, proposed_classification="context"
        ),
        operator_memory=MEMORY,
        ancestor_directives=[(TAG_PARENT, [])],
    )
    assert judgment.decision == "accept_as_context"
    assert "according to" not in (judgment.new_context or "")
    assert any(n.startswith("Engine: source not given, kept") for n in judgment.protocol_notes)
    assert len(_judge_calls(client)) == 3  # 1j re-ask, then the 1b according-to re-ask


def test_8_the_cited_admit_and_the_1j_reask_on_one_item_are_at_most_two_calls():
    cited = f"Releases are tagged before they are published, per operator directive {TAG.id}."
    first = _accept(f"Existing context. {cited} Also per operator directive {OTHER.id}.")  # 1j
    second = _decline(ungiven_operator_reason([TAG.id]))  # the engine admits, with no ask
    client = MagicMock()
    client.messages.create.side_effect = [_fake_response(x) for x in (first, second)]
    judgment = ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=cited, proposed_classification="context"
        ),
        operator_memory=[("g_exec", [TAG, OTHER])],
    )
    calls = _judge_calls(client)
    assert len(calls) == 2
    assert call_kind_from_request(calls[1].kwargs) == "invented_attribution_reask"
    assert judgment.decision == "accept_as_context"
    assert cited in judgment.new_summary.context
    assert OTHER.id not in judgment.new_summary.context
    assert any(n.startswith("admitted by the engine") for n in judgment.protocol_notes)


def test_9_the_constants_are_pinned_literally():
    assert INVENTED_ATTRIBUTION_REASK == (
        "You attributed this to {ids}, but the contribution doesn't cite {ids}. "
        "If it restates {ids} as binding or claims operator backing, decline with "
        "'cite the operator directive <id>'. Otherwise return it without the attribution."
    )
    assert INVENTED_ATTRIBUTION_NOTE == (
        "Engine: the judge attributed this to {ids} twice without a citation in the contribution; "
        "kept the contribution verbatim."
    )


def test_10_any_other_decline_reason_is_kept_byte_for_byte():
    for reason in (
        "Conflicts with an inherited directive: the branch rule forbids exceptions.",
        "  Not a fit for this scope.  ",
    ):
        judgment, client = _judge(_accept(INVENTED), _decline(reason), content=MENTION)
        assert len(_judge_calls(client)) == 2
        assert judgment.decision == "decline" and judgment.reasoning == reason


def test_11_normalisation_needs_the_id_in_ids():
    mention_other = "Restates it: cite the operator directive op_other02 first."
    judgment, _client = _judge(_accept(INVENTED), _decline(mention_other), content=MENTION)
    assert judgment.reasoning == mention_other
    spaced = f"Please  CITE the   operator\ndirective {TAG.id} and retry."
    judgment, _client = _judge(_accept(INVENTED), _decline(spaced), content=MENTION)
    assert judgment.reasoning == ungiven_operator_reason([TAG.id])


# -- batch twins -------------------------------------------------------------------------------


def _batch(first: dict, second: dict | None):
    client = MagicMock()
    client.messages.create.side_effect = [
        _fake_response(first),
        *([_fake_response(second)] if second is not None else []),
    ]
    mention = replace(NEW_CONTRIBUTION, content=MENTION, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    judgment = ScopeManager(client=client).judge_batch(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contributions=[mention, other],
        operator_memory=MEMORY,
    )
    return judgment, client, mention, other


def _verdicts(mention, other, context: str, decision="accept_as_context", reason="ok") -> dict:
    return {
        "verdicts": [
            {"contribution_id": mention.id, "decision": decision, "reasoning": reason},
            {"contribution_id": other.id, "decision": "accept_as_context", "reasoning": "b"},
        ],
        "directive_ops": [],
        "new_context": context,
    }


def test_batch_1_restatement_declines_with_the_d14_reason():
    mention = replace(NEW_CONTRIBUTION, content=MENTION, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    reason = f"Binding restatement: cite the operator directive {TAG.id}."
    first = _verdicts(mention, other, f"{INVENTED} {UNRELATED}")
    second = _verdicts(mention, other, UNRELATED, "decline", reason)
    judgment, client, mention, other = _batch(first, second)
    assert len(_judge_calls(client)) == 2
    declined = next(v for v in judgment.verdicts if v.contribution_id == mention.id)
    assert declined.decision == "decline" and declined.reasoning == ungiven_operator_reason(
        [TAG.id]
    )
    assert call_kind_from_request(_judge_calls(client)[1].kwargs) == "invented_attribution_reask"


def test_batch_2_mention_is_admitted_without_the_attribution():
    mention = replace(NEW_CONTRIBUTION, content=MENTION, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _verdicts(mention, other, f"{INVENTED} {UNRELATED}")
    second = _verdicts(mention, other, f"{MENTION} {UNRELATED}")
    judgment, client, mention, other = _batch(first, second)
    assert len(_judge_calls(client)) == 2
    assert all(v.decision == "accept_as_context" for v in judgment.verdicts)
    assert _no_attr(judgment) and MENTION in judgment.new_context


def test_batch_3_second_invention_keeps_members_verbatim_with_the_note():
    mention = replace(NEW_CONTRIBUTION, content=MENTION, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _verdicts(mention, other, f"{INVENTED} {UNRELATED}")
    judgment, client, mention, other = _batch(first, first)
    assert len(_judge_calls(client)) == 2
    assert all(v.decision == "accept_as_context" for v in judgment.verdicts)
    assert _no_attr(judgment)
    assert MENTION in judgment.new_context and UNRELATED in judgment.new_context
    assert INVENTED_ATTRIBUTION_NOTE.format(ids=TAG.id) in judgment.protocol_notes


def test_batch_10_another_reason_is_kept_byte_for_byte():
    mention = replace(NEW_CONTRIBUTION, content=MENTION, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    reason = "Conflicts with an inherited directive."
    first = _verdicts(mention, other, f"{INVENTED} {UNRELATED}")
    second = _verdicts(mention, other, UNRELATED, "decline", reason)
    judgment, _client, mention, _other = _batch(first, second)
    declined = next(v for v in judgment.verdicts if v.contribution_id == mention.id)
    assert declined.reasoning == reason
