"""1.25 B4: a missing-citation decline of a note that does cite is corrected whatever the judge
writes after "without citing it" (dev gate 2b, a7-007); any other ground stands."""

from __future__ import annotations

from dataclasses import replace

import pytest

from strata.scope_manager import ScopeManager
from tests.test_125_b4_backing import OP, TRACKER, _answer, _client, _memory
from tests.test_scope_manager import NEW_CONTRIBUTION, SCOPE, STRATUM

CITED = f"Every change needs a tracker item. Per operator directive {OP}."
#: the live judge's own words on a7-007 rep 0
GATE = (
    f"This restates operator directive {OP} without citing it in the contribution's own words. "
    f"Add 'per operator directive {OP}' and contribute again."
)
#: rendered in the same call, never cited by the note
OTHER = "op_rule0002"
AUDIT = "Audit logs are kept for one year."


def _two_rules():  # noqa: ANN202
    [(scope_id, [first])] = _memory(TRACKER)
    return [(scope_id, [first, replace(first, id=OTHER, content=AUDIT)])]


def _run(reason: str, note: str = CITED):  # noqa: ANN202
    client = _client(_answer(decision="decline", reasoning=reason))
    return ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=None,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=note, proposed_classification="directive"
        ),
        operator_memory=_two_rules(),
    )


@pytest.mark.parametrize(
    "reason",
    [
        GATE,
        f"This restates operator directive {OP} without citing it.",
        f"This restates operator directive {OP} without citing it properly.",
    ],
)
def test_a_missing_citation_decline_of_a_cited_note_is_admitted(reason: str) -> None:
    assert _run(reason).decision == "accept_as_directive"


@pytest.mark.parametrize(
    "reason",
    [
        f"This contradicts operator directive {OP}: it skips the tracker item.",
        f"This restates operator directive {OP} but contradicts it for hotfixes.",
        f"{GATE} It also contradicts {OP} by exempting hotfixes.",
        f"{GATE} This restates operator directive {OTHER} without citing it.",
        f"This restates operator directive {OTHER} without citing it.\n"
        f"It exempts hotfixes from {OP}.",
    ],
)
def test_a_decline_on_any_other_ground_stands(reason: str) -> None:
    note = f"Hotfixes need no tracker item. Per operator directive {OP}."
    assert _run(reason, note).decision == "decline"


def test_a_mistyped_id_reason_with_another_ground_stands() -> None:
    reason = (
        "This restates operator directive op_nowhere without citing it. "
        f"It exempts hotfixes from {OP}."
    )
    note = f"Hotfixes need no tracker item. Per operator directive {OP}."
    assert _run(reason, note).decision == "decline"


def test_a_mistyped_id_in_a_missing_citation_sentence_is_still_admitted() -> None:
    reason = "This restates operator directive op_nowhere without citing it."
    assert _run(reason).decision == "accept_as_directive"
