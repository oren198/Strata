"""Slice 1i, release-gate fix: the cited-decline re-ask is keyed on the CONTRIBUTION's own
citation when the judge's D14-shaped reason names an id that is not an operator directive rendered
in the call (a mistyped id). The strict path is unchanged; any other reason is untouched; a reason
that names a rendered id, or more ids than the note cites, still stands. No live judge."""

from __future__ import annotations

from dataclasses import replace

import pytest

from strata.scope_manager import ungiven_operator_reason
from tests.test_scope_manager import NEW_CONTRIBUTION
from tests.test_v19_138_attribution import TAG, UNRELATED, _judge, _judge_calls
from tests.test_v124_cited_not_uncited import (
    CITED,
    MEMORY2,
    OTHER,
    _batch,
    _decline,
    _verdicts,
)

pytestmark = pytest.mark.usefixtures("relation_stub")

MISTYPED = "op_tag01"  # one character short of the rendered op_tag001
GATE_REASON = (  # the shape the judge wrote at the release gate: the two ids differ
    f"This restates operator directive {TAG.id[:-1]} without citing it. "
    f"Add 'per operator directive {MISTYPED}' and contribute again."
)


def test_2_the_same_reason_with_a_note_that_cites_nothing_stands_with_no_reask() -> None:
    uncited = "Releases are tagged before they are published."
    judgment, client = _judge(_decline(GATE_REASON), content=uncited)
    assert len(_judge_calls(client)) == 1 and judgment.decision == "decline"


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


def test_9_batch_a_member_whose_reason_names_a_rendered_id_stands() -> None:
    from tests.test_scope_manager import SECOND_CONTRIBUTION  # noqa: PLC0415

    echoing = replace(NEW_CONTRIBUTION, content=CITED, proposed_classification="context")
    other = replace(SECOND_CONTRIBUTION, content=UNRELATED, proposed_classification="context")
    first = _verdicts(echoing, other, ungiven_operator_reason([OTHER.id]), UNRELATED)
    judgment, client, echoing, _other = _batch(first, None, memory=MEMORY2)
    assert len(_judge_calls(client)) == 1
    assert {v.contribution_id: v.decision for v in judgment.verdicts}[echoing.id] == "decline"
