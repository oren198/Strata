"""ADR 0020 D14: sources only if given.

The judge never writes an attribution the contribution did not give. A ``per operator directive
<id>`` the contribution does not give declines it; an ``according to <scope>`` the call never
rendered gets one re-ask and then a verbatim context line. A note that merely mentions an operator
rule, left unattributed by the judge, is judged as usual. No live judge: a fake one answers.
"""

from __future__ import annotations

import dataclasses
from unittest.mock import MagicMock

from strata.judge_usage import call_kind_from_request
from strata.record_store import Contribution
from strata.scope_manager import (
    SOURCE_NOTE_DECLINED,
    SOURCE_NOTE_KEPT,
    ScopeManager,
    ungiven_operator_reason,
)
from strata.summary_store import ScopeSummary

from .test_scope_manager import (
    _PUBLISHED_ITEM,
    CONTRIBUTOR,
    CURRENT_SUMMARY,
    NEW_CONTRIBUTION,
    OPERATOR_DIRECTIVE,
    SCOPE,
    SECOND_CONTRIBUTION,
    STRATUM,
    _batch_input,
    _fake_response,
    _judge_calls,
)

OP = OPERATOR_DIRECTIVE.id
# No directives held: the own-directive relation follow-up call (a separate judge call) never fires,
# so every fake answer below is consumed by the judgment itself.
SUMMARY = ScopeSummary(
    scope_id=SCOPE.id, directives=[], context=CURRENT_SUMMARY.context, updated_at="2026-04-01"
)
PRIOR = SUMMARY.context
PARENT = "g_exec"  # the ancestor the operator memory is attached through


def _context_note(content: str) -> Contribution:
    return dataclasses.replace(
        NEW_CONTRIBUTION, id="c_note01", content=content, proposed_classification="context"
    )


def _answer(
    *, context: str | None, decision: str = "accept_as_context", ops: list[dict] | None = None
) -> dict:
    return {
        "decision": decision,
        "reasoning": "recorded",
        "directive_ops": ops or [],
        "new_context": context,
    }


def _judge(mock_client: MagicMock, contribution: Contribution, **kwargs):  # noqa: ANN003, ANN202
    kwargs.setdefault("ancestor_directives", [(PARENT, [])])
    return ScopeManager(client=mock_client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=kwargs.pop("current_summary", SUMMARY),
        recent_contributions=[],
        new_contribution=contribution,
        **kwargs,
    )


def _mine(judgment) -> list[str]:  # noqa: ANN001
    """The source-check protocol notes (the inherited-relation follow-up adds its own)."""
    return [n for n in judgment.protocol_notes if n.startswith("Engine: source not given")]


def _client(*answers: dict) -> MagicMock:
    client = MagicMock()
    client.messages.create.side_effect = [_fake_response(a) for a in answers]
    return client


# -- an operator attribution the contribution did not give -------------------------------------


def test_an_invented_operator_attribution_declines_with_the_id() -> None:
    client = _client(_answer(context=f"Services stay on TLS 1.3 — per operator directive {OP}."))
    judgment = _judge(client, _context_note("Services should stay on TLS 1.3 or later."))
    assert judgment.decision == "decline"
    assert judgment.reasoning == (
        f"This restates operator directive {OP} without citing it. "
        f"Add 'per operator directive {OP}' and contribute again."
    )
    assert judgment.reasoning == ungiven_operator_reason([OP])
    assert judgment.new_summary is None and judgment.new_context is None
    assert judgment.directive_ops == []
    assert _mine(judgment) == [SOURCE_NOTE_DECLINED + OP]
    assert len(_judge_calls(client)) == 2  # slice 1j: the judge-invented id is re-asked once
    assert call_kind_from_request(_judge_calls(client)[1].kwargs) == "invented_attribution_reask"


def test_an_invented_operator_attribution_in_a_publish_declines_too() -> None:
    publish = {
        "op": "publish",
        "content": f"Services use TLS 1.3 or later (per operator directive {OP}).",
    }
    client = _client(_answer(context=None, decision="accept_as_directive", ops=[publish]))
    judgment = _judge(client, NEW_CONTRIBUTION)
    assert judgment.decision == "decline" and judgment.new_summary is None
    assert SOURCE_NOTE_DECLINED + OP in judgment.protocol_notes


def test_a_cited_echo_is_accepted_and_the_attribution_kept_byte_exact() -> None:
    cited = _context_note(f"Services stay on TLS 1.3 or later, per operator directive {OP}.")
    line = f"Services stay on TLS 1.3 or later — per operator directive {OP}."
    client = _client(_answer(context=line))
    judgment = _judge(client, cited)
    assert judgment.decision == "accept_as_context"
    assert judgment.new_summary is not None and judgment.new_summary.context == line
    assert not _mine(judgment)


def test_an_attribution_already_in_the_prior_context_survives_a_condensation() -> None:
    held = ScopeSummary(
        scope_id=SCOPE.id,
        directives=[],
        context=f"Services stay on TLS 1.3 or later — per operator directive {OP}.",
        updated_at=CURRENT_SUMMARY.updated_at,
    )
    condensed = f"TLS 1.3 or later (per operator directive {OP}). Reviews moved to Fridays."
    client = _client(_answer(context=condensed))
    judgment = _judge(client, _context_note("Reviews moved to Fridays."), current_summary=held)
    assert judgment.decision == "accept_as_context"
    assert judgment.new_summary is not None and judgment.new_summary.context == condensed


def test_a_note_that_only_mentions_an_operator_rule_is_admitted_with_no_attribution() -> None:
    mention = _context_note("We ran the release under the branch rule; nothing broke.")
    line = "The release ran under the branch rule and nothing broke."
    client = _client(_answer(context=line))
    judgment = _judge(client, mention)
    assert judgment.decision == "accept_as_context"
    assert judgment.new_summary is not None and judgment.new_summary.context == line
    assert "operator directive" not in judgment.new_summary.context
    assert _mine(judgment) == []
    assert len(_judge_calls(client)) == 1


# -- an `according to <scope>` the call never gave ---------------------------------------------

UNGIVEN = f"The deploy window moved to Fridays, according to {PARENT}."


def test_an_ungiven_according_to_is_reasked_once_then_kept_as_a_verbatim_line() -> None:
    note = _context_note("The deploy window moved to Fridays.")
    client = _client(_answer(context=UNGIVEN), _answer(context=UNGIVEN))
    judgment = _judge(client, note)
    assert len(_judge_calls(client)) == 2
    assert judgment.decision == "accept_as_context"
    context = judgment.new_summary.context
    assert "according to" not in context  # the judge's sentence was dropped, never edited
    assert context == (
        f"{PRIOR}\n[c_note01] code-writer ({CONTRIBUTOR.scope_id}) observed: "
        "The deploy window moved to Fridays."
    )
    assert _mine(judgment) == [SOURCE_NOTE_KEPT + f"according to {PARENT}"]


def test_the_reask_can_fix_it_and_the_fix_stands() -> None:
    note = _context_note("The deploy window moved to Fridays.")
    fixed = "The deploy window moved to Fridays."
    client = _client(_answer(context=UNGIVEN), _answer(context=fixed))
    judgment = _judge(client, note)
    assert len(_judge_calls(client)) == 2
    assert judgment.new_summary.context == fixed
    assert _mine(judgment) == []


def test_according_to_the_parent_with_its_publication_rendered_is_kept() -> None:
    note = _context_note("The deploy window moved to Fridays.")
    client = _client(_answer(context=UNGIVEN))
    judgment = _judge(client, note, parent_publication=(PARENT, [_PUBLISHED_ITEM]))
    assert len(_judge_calls(client)) == 1
    assert judgment.new_summary.context == UNGIVEN
    assert _mine(judgment) == []


def test_according_to_given_by_the_contribution_is_kept() -> None:
    note = _context_note(f"According to {PARENT}, the deploy window moved to Fridays.")
    client = _client(_answer(context=UNGIVEN))
    judgment = _judge(client, note)
    assert judgment.new_summary.context == UNGIVEN and len(_judge_calls(client)) == 1


def test_an_ordinary_according_to_that_names_no_scope_is_not_a_source() -> None:
    answer = "Deploys follow the runbook, according to the runbook."
    client = _client(_answer(context=answer))
    judgment = _judge(client, _context_note("Deploys follow the runbook."))
    assert judgment.new_summary.context == answer and len(_judge_calls(client)) == 1


def test_an_ungiven_according_to_in_a_publish_becomes_the_contributions_own_words() -> None:
    publish = {"op": "publish", "content": f"Deploys run on Fridays, according to {PARENT}."}
    client = _client(
        _answer(context=None, decision="accept_as_directive", ops=[publish]),
        _answer(context=None, decision="accept_as_directive", ops=[publish]),
    )
    judgment = _judge(client, NEW_CONTRIBUTION)
    (op,) = judgment.directive_ops
    assert op.op == "append"  # the contribution's own words (ADR 0020 D10/D13)
    assert judgment.new_summary.directives[-1].content == NEW_CONTRIBUTION.content
    assert not any(PARENT in d.content for d in judgment.new_summary.directives)
    assert _mine(judgment) == [SOURCE_NOTE_KEPT + f"according to {PARENT}"]


# -- the batch ---------------------------------------------------------------------------------


def _judge_batch(client: MagicMock, contributions: list[Contribution]):  # noqa: ANN202
    return ScopeManager(client=client).judge_batch(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=SUMMARY,
        recent_contributions=[],
        new_contributions=contributions,
        ancestor_directives=[(PARENT, [])],
    )


def test_a_batch_member_whose_publish_invents_an_operator_attribution_is_declined() -> None:
    members = [NEW_CONTRIBUTION, SECOND_CONTRIBUTION]
    verdicts = [
        {"contribution_id": m.id, "decision": "accept_as_directive", "reasoning": "ok"}
        for m in members
    ]
    ops = [
        {
            "op": "publish",
            "contribution_id": NEW_CONTRIBUTION.id,
            "content": f"Type annotations are required (per operator directive {OP}).",
        },
        {"op": "append", "contribution_id": SECOND_CONTRIBUTION.id},
    ]
    client = _client(_batch_input(verdicts=verdicts, directive_ops=ops, new_context=None))
    judgment = _judge_batch(client, members)
    decisions = {v.contribution_id: v.decision for v in judgment.verdicts}
    assert decisions == {
        NEW_CONTRIBUTION.id: "decline",
        SECOND_CONTRIBUTION.id: "accept_as_directive",
    }
    declined = next(v for v in judgment.verdicts if v.decision == "decline")
    assert declined.reasoning == ungiven_operator_reason([OP])
    assert [op.contribution_id for op in judgment.directive_ops] == [SECOND_CONTRIBUTION.id]
    assert SOURCE_NOTE_DECLINED + OP in judgment.protocol_notes


def test_a_batch_context_with_an_ungiven_according_to_is_rebuilt_from_the_members() -> None:
    other = dataclasses.replace(_context_note("Standup moved to 10:00."), id="c_note02")
    members = [_context_note("The deploy window moved to Fridays."), other]
    verdicts = [
        {"contribution_id": m.id, "decision": "accept_as_context", "reasoning": "ok"}
        for m in members
    ]
    answer = _batch_input(verdicts=verdicts, directive_ops=[], new_context=UNGIVEN)
    client = _client(answer, answer)
    judgment = _judge_batch(client, members)
    assert len(_judge_calls(client)) == 2
    assert "according to" not in judgment.new_context
    assert judgment.new_context.endswith("observed: Standup moved to 10:00.")
    assert "observed: The deploy window moved to Fridays." in judgment.new_context
    assert SOURCE_NOTE_KEPT + f"according to {PARENT}" in judgment.protocol_notes
