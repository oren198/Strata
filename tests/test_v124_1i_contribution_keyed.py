"""Slice 1i, release-gate fix: the cited-decline re-ask is keyed on the CONTRIBUTION's own
citation when the judge's D14-shaped reason names an id that is not an operator directive rendered
in the call (a mistyped id). The strict path is unchanged; any other reason is untouched; a reason
that names a rendered id, or more ids than the note cites, still stands. No live judge."""

from __future__ import annotations

from dataclasses import replace

from strata.judge_usage import call_kind_from_request
from strata.scope_manager import CITED_DECLINED_TWICE_NOTE, ScopeManager, ungiven_operator_reason
from tests.test_scope_manager import NEW_CONTRIBUTION, SCOPE, STRATUM, _fake_response
from tests.test_v19_138_attribution import EMPTY, TAG, UNRELATED, _accept, _judge, _judge_calls
from tests.test_v124_cited_not_uncited import (
    CITED,
    MEMORY,
    MEMORY2,
    OTHER,
    _batch,
    _decline,
    _verdicts,
)

MISTYPED = "op_tag01"  # one character short of the rendered op_tag001
GATE_REASON = (  # the shape the judge wrote at the release gate: the two ids differ
    f"This restates operator directive {TAG.id[:-1]} without citing it. "
    f"Add 'per operator directive {MISTYPED}' and contribute again."
)


def _text(call) -> str:  # noqa: ANN001
    return "".join(
        b.get("text", "") for b in call.kwargs["messages"][-1]["content"] if isinstance(b, dict)
    )


def test_1_a_mistyped_id_in_the_reason_with_a_cited_note_gets_the_reask_and_is_admitted() -> None:
    for reason in (ungiven_operator_reason([MISTYPED]), GATE_REASON):
        judgment, client = _judge(_decline(reason), _accept(CITED), content=CITED)
        calls = _judge_calls(client)
        assert len(calls) == 2 and judgment.decision == "accept_as_context"
        assert call_kind_from_request(calls[1].kwargs) == "cited_decline_reask"
        assert f"cites {TAG.id}" in _text(calls[1])  # keyed on the CONTRIBUTION's id


def test_2_the_same_reason_with_a_note_that_cites_nothing_stands_with_no_reask() -> None:
    uncited = "Releases are tagged before they are published."
    judgment, client = _judge(_decline(GATE_REASON), content=uncited)
    assert len(_judge_calls(client)) == 1 and judgment.decision == "decline"


def test_3_a_non_rendered_id_with_a_note_citing_another_rendered_id_is_keyed_on_that_one() -> None:
    cited_other = f"Deploys are announced, per operator directive {OTHER.id}."
    judgment, client = _judge(
        _decline(ungiven_operator_reason(["op_nope999"])),
        _accept(cited_other),
        memory=MEMORY2,
        content=cited_other,
    )
    calls = _judge_calls(client)
    assert len(calls) == 2 and judgment.decision == "accept_as_context"
    assert f"cites {OTHER.id}" in _text(calls[1]) and TAG.id not in _text(calls[1])


def test_4_a_non_d14_reason_is_untouched_even_when_the_note_cites() -> None:
    copy = "This must not be copied from the operator directive; it restates it verbatim."
    judgment, client = _judge(_decline(copy), content=CITED)
    assert len(_judge_calls(client)) == 1 and judgment.decision == "decline"


def test_5_a_reason_naming_a_rendered_id_the_note_does_not_cite_still_stands() -> None:
    cited_other = f"Deploys are announced, per operator directive {OTHER.id}."
    reason = ungiven_operator_reason([TAG.id])  # names TAG, which the note does not cite
    judgment, client = _judge(_decline(reason), memory=MEMORY2, content=cited_other)
    assert len(_judge_calls(client)) == 1 and judgment.decision == "decline"


def test_6_a_reason_naming_more_ids_than_the_note_cites_still_stands() -> None:
    two = f"{ungiven_operator_reason(['op_nope999'])} {ungiven_operator_reason(['op_nope888'])}"
    judgment, client = _judge(_decline(two), content=CITED)  # the note cites ONE rendered id
    assert len(_judge_calls(client)) == 1 and judgment.decision == "decline"


def test_7_declined_twice_stands_with_the_note_and_the_counters() -> None:
    client_first = _decline(GATE_REASON)
    client_second = _decline(ungiven_operator_reason([TAG.id]))  # exact, against the note's own id
    from unittest.mock import MagicMock  # noqa: PLC0415

    client = MagicMock()
    client.messages.create.side_effect = [
        _fake_response(client_first),
        _fake_response(client_second),
    ]
    manager = ScopeManager(client=client)
    judgment = manager.judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=CITED, proposed_classification="context"
        ),
        operator_memory=MEMORY,
    )
    assert judgment.decision == "decline"
    assert CITED_DECLINED_TWICE_NOTE.format(ids=TAG.id) in judgment.protocol_notes
    assert manager.cited_decline_counts == {"reasks_fired": 1, "declined_twice": 1}


def test_8_batch_the_reask_is_for_the_mistyped_member_only() -> None:
    echoing = replace(NEW_CONTRIBUTION, content=CITED, proposed_classification="context")
    from tests.test_scope_manager import SECOND_CONTRIBUTION  # noqa: PLC0415

    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _verdicts(echoing, other, GATE_REASON, UNRELATED)
    second = _verdicts(echoing, other, "ok", f"{CITED} {UNRELATED}", "accept_as_context")
    judgment, client, echoing, _other = _batch(first, second)
    calls = _judge_calls(client)
    assert len(calls) == 2 and call_kind_from_request(calls[1].kwargs) == "cited_decline_reask"
    assert TAG.id in _text(calls[1])
    decisions = {v.contribution_id: v.decision for v in judgment.verdicts}
    assert decisions[echoing.id] == "accept_as_context"


def test_9_batch_a_member_whose_reason_names_a_rendered_id_stands() -> None:
    from tests.test_scope_manager import SECOND_CONTRIBUTION  # noqa: PLC0415

    echoing = replace(NEW_CONTRIBUTION, content=CITED, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _verdicts(echoing, other, ungiven_operator_reason([OTHER.id]), UNRELATED)
    judgment, client, echoing, _other = _batch(first, None, memory=MEMORY2)
    assert len(_judge_calls(client)) == 1
    assert {v.contribution_id: v.decision for v in judgment.verdicts}[echoing.id] == "decline"
