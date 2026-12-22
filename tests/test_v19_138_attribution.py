"""v1.19 #138: the operator-attribution corrective fires on the echo, not only on the citation.

RULE 2: admitted material that echoes an operator directive carries "per operator directive <id>"
in text the judge authors. Until now the one corrective re-ask fired only when the judge CITED the
id in its reasoning. The engine now also matches the admitted text to an operator directive's
subject. The judge may decline the attribution (the same amendment, unchanged): then it is kept
and recorded, never filled in by the engine.
"""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from strata.judge_usage import call_kind_from_request
from strata.scope_manager import OperatorItem, ScopeManager, ScopeSummary, ungiven_operator_reason
from tests.test_scope_manager import (
    NEW_CONTRIBUTION,
    SCOPE,
    SECOND_CONTRIBUTION,
    STRATUM,
    _batch_input,
    _fake_response,
)

pytestmark = pytest.mark.usefixtures("relation_stub")

TAG = OperatorItem(
    id="op_tag001",
    kind="directive",
    content="Every release must be tagged before it is published.",
    subject="release-tagging",
    created_at="2026-01-01T00:00:00+00:00",
)
TAG_CONTEXT = OperatorItem(
    id="op_tagctx",
    kind="context",
    content="Every release must be tagged before it is published.",
    subject=None,
    created_at="2026-01-02T00:00:00+00:00",
)
MEMORY = [("g_exec", [TAG])]
EMPTY = ScopeSummary(
    scope_id=SCOPE.id, directives=[], context="Existing context.", updated_at="2026-04-01T09:00:00Z"
)

ECHO = "Releases are tagged before they are published."
ATTRIBUTED = f"Releases are tagged before they are published, per operator directive {TAG.id}."
UNRELATED = "The cafeteria menu changes on Mondays."
#: ADR 0020 D14: the same echo, but the contribution itself gives the citation.
CITED_ECHO = f"Releases are tagged before they are published, per operator directive {TAG.id}."


_JUDGE_TOOLS = ("submit_judgment", "submit_batch_judgment")


def _judge_calls(client: MagicMock) -> list:
    """The judge's own calls and its correctives (not the #242 context re-ask, which an operator
    directive also triggers: operator memory is inherited memory)."""
    return [
        c
        for c in client.messages.create.call_args_list
        if c.kwargs["tool_choice"]["name"] in _JUDGE_TOOLS
    ]


def _accept(context: str, reasoning: str = "A fine note.") -> dict:
    return {
        "decision": "accept_as_context",
        "reasoning": reasoning,
        "directive_ops": [],
        "new_context": context,
    }


def _judge(first: dict, second: dict | None = None, *, memory=MEMORY, content=ECHO, summary=EMPTY):
    client = MagicMock()
    client.messages.create.side_effect = [
        _fake_response(first),
        *([_fake_response(second)] if second is not None else []),
    ]
    contribution = replace(NEW_CONTRIBUTION, content=content, proposed_classification="context")
    judgment = ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=summary,
        recent_contributions=[],
        new_contribution=contribution,
        operator_memory=memory,
    )
    return judgment, client


def _corrective_text(client: MagicMock) -> str:
    corrective = _judge_calls(client)[1].kwargs["messages"][-1]["content"]
    return "\n".join(b.get("text", "") for b in corrective if isinstance(b, dict))


def test_an_echo_with_no_citation_gets_one_corrective_and_is_stored_attributed():
    # ADR 0020 D14: the contribution restates the operator directive without citing it, so the
    # attribution the judge writes on the re-ask is one nobody gave. The re-ask still happens
    # (option (a)); the outcome is a decline, with no context change.
    judgment, client = _judge(_accept(ECHO), _accept(ATTRIBUTED))
    assert len(_judge_calls(client)) == 2  # the re-ask; the decline itself costs no call
    assert judgment.decision == "decline"
    assert judgment.reasoning == ungiven_operator_reason([TAG.id])
    assert judgment.new_context is None and judgment.new_summary is None
    assert judgment.attribution_gap_kept == []
    text = _corrective_text(client)
    assert (
        "The engine matched the admitted text to operator directive op_tag001 on its subject"
        in text
    )
    assert "Your reasoning cites" not in text
    assert call_kind_from_request(_judge_calls(client)[1].kwargs) == ("attribution_echo_recheck")


def test_a_cited_echo_gets_one_corrective_and_is_stored_attributed():
    judgment, client = _judge(_accept(ECHO), _accept(ATTRIBUTED), content=CITED_ECHO)
    assert len(_judge_calls(client)) == 2
    assert judgment.decision == "accept_as_context"
    assert judgment.new_context == ATTRIBUTED
    assert judgment.attribution_gap_kept == []
    text = _corrective_text(client)
    assert (
        "The engine matched the admitted text to operator directive op_tag001 on its subject"
        in text
    )
    assert "Your reasoning cites" not in text
    assert call_kind_from_request(_judge_calls(client)[1].kwargs) == ("attribution_echo_recheck")


def test_a_judge_that_returns_the_amendment_unchanged_is_kept_and_recorded():
    judgment, client = _judge(_accept(ECHO), _accept(ECHO))
    assert len(_judge_calls(client)) == 2
    assert judgment.new_context == ECHO  # never filled in by the engine
    assert "per operator directive" not in judgment.new_context
    assert judgment.attribution_gap_kept == ["op_tag001"]


def test_an_unrelated_accept_with_operator_memory_gets_no_corrective():
    judgment, client = _judge(_accept(UNRELATED), content=UNRELATED)
    assert len(_judge_calls(client)) == 1
    assert judgment.attribution_gap_kept == []


def test_an_echoed_operator_context_item_gets_no_corrective():
    judgment, client = _judge(_accept(ECHO), memory=[("g_exec", [TAG_CONTEXT])])
    assert len(_judge_calls(client)) == 1
    assert judgment.new_context == ECHO


def test_an_already_attributed_echo_gets_no_corrective():
    judgment, client = _judge(_accept(ATTRIBUTED))
    assert len(_judge_calls(client)) == 2  # slice 1j: the judge-invented id is re-asked once
    assert call_kind_from_request(_judge_calls(client)[1].kwargs) == "invented_attribution_reask"
    assert judgment.attribution_gap_kept == []


def test_the_reasoning_cited_path_is_unchanged_and_keeps_its_kind():
    # The re-ask path and its wording are unchanged. What changed is the outcome (ADR 0020 D14):
    # an id cited only in the judge's reasoning is not given by the contribution, so the
    # attribution the re-ask produces is declined.
    cited = _accept(ECHO, reasoning=f"Consistent with operator directive {TAG.id}.")
    judgment, client = _judge(cited, _accept(ATTRIBUTED))
    assert len(_judge_calls(client)) == 2
    text = _corrective_text(client)
    assert f"Your reasoning cites operator directive(s) {TAG.id}" in text
    assert "The engine matched" not in text  # the added sentence is for engine matches only
    assert call_kind_from_request(_judge_calls(client)[1].kwargs) == ("corrective_reask")
    assert judgment.decision == "decline"
    assert judgment.reasoning == ungiven_operator_reason([TAG.id])
    assert judgment.new_context is None and judgment.new_summary is None


def test_the_reasoning_cited_path_with_a_cited_contribution_is_stored_attributed():
    cited = _accept(ECHO, reasoning=f"Consistent with operator directive {TAG.id}.")
    judgment, client = _judge(cited, _accept(ATTRIBUTED), content=CITED_ECHO)
    assert len(_judge_calls(client)) == 2
    text = _corrective_text(client)
    assert f"Your reasoning cites operator directive(s) {TAG.id}" in text
    assert "The engine matched" not in text
    assert call_kind_from_request(_judge_calls(client)[1].kwargs) == ("corrective_reask")
    assert judgment.new_context == ATTRIBUTED


def test_a_cited_and_engine_matched_id_uses_the_existing_kind_and_the_cited_wording():
    cited = _accept(ECHO, reasoning=f"Consistent with operator directive {TAG.id}.")
    _judgment, client = _judge(cited, _accept(ECHO))
    assert call_kind_from_request(_judge_calls(client)[1].kwargs) == ("corrective_reask")


def _batch_judge(batch: dict, second: dict | None):
    client = MagicMock()
    client.messages.create.side_effect = [
        _fake_response(batch),
        *([_fake_response(second)] if second is not None else []),
    ]
    echoing = replace(NEW_CONTRIBUTION, content=ECHO, proposed_classification="context")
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


def _two_context_verdicts(echoing, other, context):
    return _batch_input(
        verdicts=[
            {"contribution_id": echoing.id, "decision": "accept_as_context", "reasoning": "a"},
            {"contribution_id": other.id, "decision": "accept_as_context", "reasoning": "b"},
        ],
        directive_ops=[],
        new_context=context,
    )


def test_the_batch_names_only_the_echoing_member_in_one_corrective_call():
    # ADR 0020 D14: the echoing member does not cite the id, so the attribution the re-ask yields
    # is not given: only that member is declined, the other member is admitted, and the batch's
    # one context is rebuilt from the previous context plus the admitted member's own text.
    echoing = replace(NEW_CONTRIBUTION, content=ECHO, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _two_context_verdicts(echoing, other, f"{ECHO} {UNRELATED}")
    second = _two_context_verdicts(echoing, other, f"{ATTRIBUTED} {UNRELATED}")
    judgment, client, echoing, other = _batch_judge(first, second)
    assert len(_judge_calls(client)) == 2
    text = _corrective_text(client)
    assert f"{echoing.id}:{TAG.id}" in text
    assert f"{other.id}:{TAG.id}" not in text
    decisions = {v.contribution_id: v.decision for v in judgment.verdicts}
    assert decisions == {echoing.id: "decline", other.id: "accept_as_context"}
    declined = next(v for v in judgment.verdicts if v.contribution_id == echoing.id)
    assert declined.reasoning == ungiven_operator_reason([TAG.id])
    assert judgment.new_context.startswith(EMPTY.context)
    assert f"observed: {UNRELATED}" in judgment.new_context
    assert "per operator directive" not in judgment.new_context
    assert judgment.attribution_gap_kept == []
    assert call_kind_from_request(_judge_calls(client)[1].kwargs) == ("attribution_echo_recheck")


def test_the_batch_with_a_cited_echoing_member_names_only_that_member_and_stores_it_attributed():
    echoing = replace(NEW_CONTRIBUTION, content=CITED_ECHO, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _two_context_verdicts(echoing, other, f"{ECHO} {UNRELATED}")
    second = _two_context_verdicts(echoing, other, f"{ATTRIBUTED} {UNRELATED}")
    client = MagicMock()
    client.messages.create.side_effect = [_fake_response(first), _fake_response(second)]
    judgment = ScopeManager(client=client).judge_batch(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contributions=[echoing, other],
        operator_memory=MEMORY,
    )
    assert len(_judge_calls(client)) == 2
    text = _corrective_text(client)
    assert f"{echoing.id}:{TAG.id}" in text
    assert f"{other.id}:{TAG.id}" not in text
    assert judgment.new_context == f"{ATTRIBUTED} {UNRELATED}"
    assert judgment.attribution_gap_kept == []
    assert call_kind_from_request(_judge_calls(client)[1].kwargs) == ("attribution_echo_recheck")


def test_the_batch_keeps_and_records_an_unchanged_amendment():
    echoing = replace(NEW_CONTRIBUTION, content=ECHO, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    same = _two_context_verdicts(echoing, other, f"{ECHO} {UNRELATED}")
    judgment, client, echoing, _other = _batch_judge(same, same)
    assert len(_judge_calls(client)) == 2
    assert judgment.attribution_gap_kept == [f"{echoing.id}:{TAG.id}"]
    assert "per operator directive" not in judgment.new_context


def test_a_batch_with_no_echo_makes_no_corrective_call():
    echoing = replace(NEW_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _two_context_verdicts(echoing, other, UNRELATED)
    client = MagicMock()
    client.messages.create.side_effect = [_fake_response(first)]
    ScopeManager(client=client).judge_batch(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contributions=[echoing, other],
        operator_memory=MEMORY,
    )
    assert len(_judge_calls(client)) == 1


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Your reasoning cites operator directive(s) op_1, but no text", "corrective_reask"),
        (
            "Your amendment may echo operator directive(s) op_1, but no text ... "
            "The engine matched the admitted text to operator directive op_1 on its subject; ...",
            "attribution_echo_recheck",
        ),
    ],
)
def test_the_meter_names_the_two_kinds_by_the_corrective_that_was_sent(text, kind):
    request = {
        "tool_choice": {"type": "tool", "name": "submit_judgment"},
        "messages": [
            {"role": "user", "content": "first"},
            {"role": "assistant", "content": []},
            {"role": "user", "content": [{"type": "text", "text": text}]},
        ],
    }
    assert call_kind_from_request(request) == kind


def test_an_old_context_line_that_echoes_a_directive_does_not_fire_for_an_unrelated_note():
    old = ScopeSummary(
        scope_id=SCOPE.id,
        directives=[],
        context=ECHO,  # an old line, already in the scope's context
        updated_at="2026-04-01T09:00:00Z",
    )
    judgment, client = _judge(_accept(f"{ECHO} {UNRELATED}"), content=UNRELATED, summary=old)
    assert len(_judge_calls(client)) == 1
    assert judgment.attribution_gap_kept == []


def test_a_note_that_shares_only_one_subject_word_with_a_directive_does_not_fire():
    one = "A tag is pushed once the release candidate is approved."
    judgment, client = _judge(_accept(one), content=one)
    assert len(_judge_calls(client)) == 1
    assert judgment.attribution_gap_kept == []
