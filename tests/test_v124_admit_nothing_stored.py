"""ADR 0020 D11, slice 1m: an admit that stores nothing never drops silently.

A forged client through the real ScopeManager. After every other gate, an ordinary admit whose
final judgment stores nothing (no directive op, the context unchanged) is noted when its substance
is already held, re-asked once otherwise, and recorded as an engine decline (not blaming the
contributor, claiming nothing stored) when the re-ask stores nothing either. No live judge.
"""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

from strata.judge_usage import call_kind_from_request
from strata.scope_manager import (
    ADMIT_ALREADY_HELD_NOTE,
    ADMIT_NOTHING_STORED_NOTE,
    ADMIT_NOTHING_STORED_REASK,
    ADMIT_NOTHING_STORED_REASON,
    BATCH_NOTHING_STORED_NOTE,
    ScopeManager,
    ScopeManagerJudgment,
    ungiven_operator_reason,
)
from strata.summary_store import Directive, ScopeSummary
from tests.test_scope_manager import (
    NEW_CONTRIBUTION,
    SCOPE,
    SECOND_CONTRIBUTION,
    STRATUM,
    _fake_response,
)
from tests.test_v19_138_attribution import CITED_ECHO, EMPTY, MEMORY, TAG

_JUDGE_TOOLS = ("submit_judgment", "submit_batch_judgment")
LINE = "[c_old] code-writer (g_abc123) observed: Deploys freeze on Fridays."
HELD_TEXT = "Deploys freeze on Fridays."
DIRECTIVE = Directive(
    id="c_rule1",
    content="Every service keeps a runbook.",
    source_scope_id="g_abc123",
    created_at="2026-04-01T09:00:00Z",
)
SUMMARY = ScopeSummary(
    scope_id=SCOPE.id,
    directives=[DIRECTIVE],
    context=f"Existing context.\n{LINE}",
    updated_at="2026-04-01T09:00:00Z",
)
NEUTRAL = {"relation": "unrelated", "other_grounds_clear": True, "reasoning": "stub"}


class _Client:
    """Answers each judgment-tool call from the list (the last repeats); others are neutral."""

    def __init__(self, *answers: dict) -> None:
        self.answers = list(answers)
        self.messages = MagicMock()
        self.messages.create.side_effect = self._create
        self.api_key = "forged"
        self.judge_calls: list = []

    def _create(self, **kwargs):  # noqa: ANN003, ANN202
        name = (kwargs.get("tool_choice") or {}).get("name")
        if name in _JUDGE_TOOLS:
            self.judge_calls.append(kwargs)
            payload = self.answers[min(len(self.judge_calls) - 1, len(self.answers) - 1)]
            return _fake_response(payload)
        return _fake_response(NEUTRAL)


def _answer(decision="accept_as_context", *, context=None, ops=None, reasoning="ok", **extra):
    return {
        "decision": decision,
        "reasoning": reasoning,
        "directive_ops": ops or [],
        "new_context": context,
        **extra,
    }


def _judge(*answers: dict, content: str, summary=SUMMARY, classification="context", memory=None):
    client = _Client(*answers)
    manager = ScopeManager(client=client)
    judgment = manager.judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=summary,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=content, proposed_classification=classification
        ),
        operator_memory=memory,
    )
    return judgment, client, manager


def _notes(judgment: ScopeManagerJudgment) -> list[str]:
    return list(judgment.protocol_notes)


# -- 1. the o3-013 shape, replayed ---------------------------------------------------------------


def test_1_the_o3_013_shape_ends_stored_in_four_calls_when_the_last_answer_stores_it():
    d14 = {
        "decision": "decline",
        "reasoning": ungiven_operator_reason([TAG.id]),
        "directive_ops": [],
        "new_context": None,
    }
    empty_directive = _answer(
        "accept_as_directive", reasoning=f"Echoes and cites operator directive {TAG.id}."
    )
    as_context = _answer("accept_as_context", context=f"{CITED_ECHO}", reasoning="As context.")
    stores = _answer("accept_as_directive", ops=[{"op": "append"}], reasoning="Recorded.")
    judgment, client, manager = _judge(
        d14, empty_directive, as_context, stores,
        content=CITED_ECHO, summary=EMPTY, classification="directive", memory=MEMORY,
    )  # fmt: skip
    kinds = [call_kind_from_request(c) for c in client.judge_calls]
    assert kinds == [
        "judgment",
        "cited_decline_reask",
        "corrective_reask",
        "admit_nothing_stored_reask",
    ]
    assert judgment.decision == "accept_as_directive"
    assert [d.content for d in judgment.new_summary.directives] == [CITED_ECHO]
    assert manager.admit_counts["admit_nothing_stored_reask"] == 1


# -- 2. empty twice -------------------------------------------------------------------------------


def test_2_an_empty_admit_twice_is_the_engines_decline_with_nothing_stored():
    judgment, client, manager = _judge(_answer(), _answer(), content="A fresh note.")
    assert len(client.judge_calls) == 2
    assert call_kind_from_request(client.judge_calls[1]) == "admit_nothing_stored_reask"
    assert judgment.decision == "decline"
    assert judgment.reasoning == (
        "The scope manager accepted this contribution but its answer stored nothing, so it was "
        "not recorded. This is not a problem with your contribution: contribute it again."
    )
    assert judgment.directive_ops == [] and judgment.new_summary is None
    assert judgment.new_context is None
    assert ADMIT_NOTHING_STORED_NOTE in _notes(judgment)
    assert manager.admit_counts["admit_nothing_stored_declined"] == 1
    # it never claims anything was stored, and never blames the contributor
    assert "was stored" not in judgment.reasoning and "you wrote" not in judgment.reasoning


# -- 3 and 4. mechanical already held -------------------------------------------------------------


def test_3_text_already_in_the_context_stands_with_the_line_quoted_and_no_reask():
    judgment, client, manager = _judge(_answer(), content=HELD_TEXT)
    assert len(client.judge_calls) == 1
    assert judgment.decision == "accept_as_context"
    assert ADMIT_ALREADY_HELD_NOTE.format(where=f'"{LINE}"') in _notes(judgment)
    assert manager.admit_counts["admit_already_held"] == 1


def test_4_text_equal_to_a_current_directive_stands_with_its_id_and_no_reask():
    judgment, client, manager = _judge(
        _answer("accept_as_directive"), content="Every service keeps a runbook.",
        classification="directive",
    )  # fmt: skip
    assert len(client.judge_calls) == 1 and judgment.decision == "accept_as_directive"
    assert ADMIT_ALREADY_HELD_NOTE.format(where="directive c_rule1") in _notes(judgment)


# -- 5 and 6. the judge's already_held -----------------------------------------------------------


def test_5_a_verified_already_held_keeps_the_admit_with_the_note_and_the_judge_counter():
    judgment, client, manager = _judge(
        _answer(), _answer(already_held=HELD_TEXT), content="Friday deploys are frozen, noted."
    )
    assert len(client.judge_calls) == 2
    assert judgment.decision == "accept_as_context"
    assert ADMIT_ALREADY_HELD_NOTE.format(where=f'"{LINE}"') in _notes(judgment)
    assert manager.admit_counts["admit_already_held_judge"] == 1
    assert judgment.already_held == HELD_TEXT


def test_6_an_unverified_already_held_is_the_engine_decline():
    for claim in ("op_does_not_exist", "A line that is nowhere in this context at all."):
        judgment, client, _manager = _judge(
            _answer(), _answer(already_held=claim), content="Friday deploys are frozen, noted."
        )
        assert len(client.judge_calls) == 2
        assert judgment.decision == "decline"
        assert judgment.reasoning == ADMIT_NOTHING_STORED_REASON
    judgment, _c, manager = _judge(
        _answer(), _answer(already_held="c_rule1"), content="Friday deploys are frozen, noted."
    )
    assert judgment.decision == "accept_as_context"  # a real directive id verifies
    assert ADMIT_ALREADY_HELD_NOTE.format(where="directive c_rule1") in _notes(judgment)


# -- 7, 8, 9. the re-ask's answers ---------------------------------------------------------------


def test_7_the_reask_declining_keeps_its_own_reason_byte_for_byte():
    reason = "  Out of scope for this scope.  "
    judgment, client, _m = _judge(
        _answer(), _answer("decline", reasoning=reason), content="A fresh note."
    )
    assert len(client.judge_calls) == 2
    assert judgment.decision == "decline" and judgment.reasoning == reason


def test_8_a_context_admit_with_no_new_context_is_reasked_and_a_stored_answer_stands():
    judgment, client, manager = _judge(
        _answer(), _answer(context="Existing context. A fresh note."), content="A fresh note."
    )
    assert len(client.judge_calls) == 2
    assert judgment.decision == "accept_as_context"
    assert "A fresh note." in judgment.new_context
    assert ADMIT_NOTHING_STORED_NOTE not in _notes(judgment)
    assert manager.admit_counts["admit_nothing_stored_declined"] == 0


def test_9_a_removal_only_is_a_change_so_no_reask():
    retire = {"op": "retire", "id": "c_rule1", "changed_circumstance": "The runbook moved."}
    judgment, client, _m = _judge(
        _answer("accept_as_directive", ops=[retire]), content="Drop the runbook rule, it moved.",
        classification="directive",
    )  # fmt: skip
    assert len(client.judge_calls) == 1
    assert judgment.decision == "accept_as_directive"


# -- 10. the batch --------------------------------------------------------------------------------


def _batch(first: dict, second: dict | None = None, *, summary=SUMMARY):
    client = _Client(first, *([second] if second else []))
    one = replace(NEW_CONTRIBUTION, content="Alpha fresh note.", proposed_classification="context")
    two = replace(
        SECOND_CONTRIBUTION, content="Beta fresh note.", proposed_classification="context"
    )
    manager = ScopeManager(client=client)
    judgment = manager.judge_batch(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=summary,
        recent_contributions=[],
        new_contributions=[one, two],
    )
    return judgment, client, manager, one, two


def _verdicts(one, two, *, context, ops=None, d1="accept_as_context", d2="accept_as_context"):
    return {
        "verdicts": [
            {"contribution_id": one.id, "decision": d1, "reasoning": "ok"},
            {"contribution_id": two.id, "decision": d2, "reasoning": "ok"},
        ],
        "directive_ops": ops or [],
        "new_context": context,
    }


def test_10_batch_a_member_with_nothing_stored_gets_a_note_and_a_counter_not_a_reask():
    a, b = replace(NEW_CONTRIBUTION), replace(SECOND_CONTRIBUTION)
    # the first member is a directive admit with no op; the second is stored by its own append op
    first = _verdicts(a, b, context=None, d1="accept_as_directive", d2="accept_as_directive",
                      ops=[{"op": "append", "contribution_id": b.id}])  # fmt: skip
    judgment, client, manager, one, two = _batch(first)
    assert len(client.judge_calls) == 1  # CEO ruling b2: the full 1m stays on the single path
    assert {v.contribution_id: v.decision for v in judgment.verdicts} == {
        one.id: "accept_as_directive",
        two.id: "accept_as_directive",
    }
    assert BATCH_NOTHING_STORED_NOTE.format(ids=one.id) in _notes(judgment)
    assert manager.admit_counts["batch_member_nothing_stored"] == 1
    assert manager.admit_counts["admit_nothing_stored_reask"] == 0


def test_10b_batch_a_context_member_is_stored_by_the_shared_rewrite_and_counted():
    a, b = replace(NEW_CONTRIBUTION), replace(SECOND_CONTRIBUTION)
    first = _verdicts(a, b, context="Existing context.\nAlpha fresh note.\nBeta fresh note.")
    judgment, client, manager, _one, _two = _batch(first)
    assert len(client.judge_calls) == 1  # the stated limitation: no re-ask for either member
    assert manager.admit_counts["batch_member_stored_by_shared_context"] == 2
    assert manager.admit_counts["batch_member_nothing_stored"] == 0
    assert all(v.decision == "accept_as_context" for v in judgment.verdicts)


# -- 11. a gate already declined it, or withheld a named change ----------------------------------


def test_11_a_declined_contribution_is_left_alone():
    judgment, client, manager = _judge(
        _answer("decline", reasoning="Not a fit."), content="A fresh note."
    )
    assert len(client.judge_calls) == 1 and judgment.reasoning == "Not a fit."
    assert manager.admit_counts == {k: 0 for k in manager.admit_counts}


def test_11b_an_admit_whose_change_an_engine_gate_withheld_by_name_is_not_reasked():
    retire = {"op": "retire", "id": "c_nope", "changed_circumstance": "It went away."}
    bad = _answer("accept_as_directive", ops=[retire])
    judgment, client, manager = _judge(bad, bad, content="Drop it.", classification="directive")
    assert manager.admit_counts["admit_change_withheld_by_gate"] == 1
    assert manager.admit_counts["admit_nothing_stored_reask"] == 0
    assert judgment.decision == "accept_as_directive"
    assert "c_nope" in judgment.record_notes  # the gate's own note names it


# -- 12. normal admits are untouched --------------------------------------------------------------


def test_12_normal_admits_cost_no_extra_call():
    appended, c1, m1 = _judge(
        _answer("accept_as_directive", ops=[{"op": "append"}]),
        content="Log every deploy.", classification="directive",
    )  # fmt: skip
    assert len(c1.judge_calls) == 1 and appended.decision == "accept_as_directive"
    changed, c2, m2 = _judge(
        _answer(context="Existing context. Log every deploy."), content="Log every deploy."
    )
    assert len(c2.judge_calls) == 1 and changed.decision == "accept_as_context"
    assert all(n == 0 for n in m1.admit_counts.values())
    assert all(n == 0 for n in m2.admit_counts.values())


# -- 13. literal pins -----------------------------------------------------------------------------


def test_13_the_constants_and_the_default_are_pinned_literally():
    assert ADMIT_ALREADY_HELD_NOTE == "Engine: accepted, already held: {where}."
    assert BATCH_NOTHING_STORED_NOTE == "Engine: admitted with nothing stored: {ids}."
    assert ADMIT_NOTHING_STORED_NOTE == (
        "Engine: the judge admitted with nothing stored twice; recorded as declined."
    )
    assert ADMIT_NOTHING_STORED_REASON == (
        "The scope manager accepted this contribution but its answer stored nothing, so it was "
        "not recorded. This is not a problem with your contribution: contribute it again."
    )
    assert ADMIT_NOTHING_STORED_REASK == (
        "You admitted this contribution but your answer stores nothing: no directive op for it, "
        "and the context is unchanged. Answer again with exactly one of: (1) the op or context "
        "change that stores it; (2) if its substance is already held, set `already_held` to the "
        "directive id or the exact existing context line that holds it, and keep your admit; "
        "(3) decline it, with your reason."
    )
    judgment = ScopeManagerJudgment(decision="decline", reasoning="x", new_summary=None)
    assert judgment.already_held is None
