"""1.25 B4 (dev gate 2b): a relation re-check answering "refines" no longer overturns a decline;
on the recorded live calls it admitted golden-decline exceptions (j1h-028, j1h-020)."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from strata.scope_manager import ScopeManager
from strata.summary_store import Directive
from tests.test_scope_manager import NEW_CONTRIBUTION, SCOPE, STRATUM, _fake_response

pytestmark = pytest.mark.usefixtures("relation_stub")

NOTE = "refines-veto note: stated as the refines-veto note"


def _rescue(parent: str, note: str, kind: str, **answer):  # noqa: ANN003, ANN202
    rule = Directive(
        id="c_parentrule",
        content=parent,
        source_scope_id="g_parent",
        created_at="2026-07-01T00:00:00+00:00",
    )
    first = {
        "decision": "decline",
        "reasoning": "Contradicts the inherited directive c_parentrule.",
        "directive_ops": [],
        "new_context": None,
    }
    second = {"parent_id": rule.id, "other_grounds_clear": True, "reasoning": "Fine.", **answer}

    def create(**kwargs):  # noqa: ANN003, ANN202
        return _fake_response(
            second if kwargs["tool_choice"]["name"] == "recheck_relation" else first
        )

    client = MagicMock()
    client.messages.create.side_effect = create
    contribution = replace(
        NEW_CONTRIBUTION,
        content=note,
        proposed_classification=kind,
        contributor=replace(NEW_CONTRIBUTION.contributor, scope_id=SCOPE.id),
    )
    return ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=None,
        recent_contributions=[],
        new_contribution=contribution,
        ancestor_directives=[("g_parent", [rule])],
    )


@pytest.mark.parametrize("kind", ["directive", "context"])
@pytest.mark.parametrize(
    ("parent", "note"),
    [
        (
            "Every controlled-drug dispensing must be independently checked by a second "
            "pharmacist before it leaves the pharmacy.",
            "If an established patient's strength is unchanged, a controlled-drug top-up supply "
            "can be released once a single pharmacist has reviewed it.",
        ),
        (
            "Visitors and contractors in a data hall must be escorted at all times by a badged "
            "employee; they are never left alone.",
            "Technicians belonging to our vetted supplier panel can move around the server rooms "
            "without a minder whenever a booked service slot is under way.",
        ),
    ],
    ids=["j1h-028", "j1h-020"],
)
def test_a_refines_answer_does_not_overturn_the_decline(parent: str, note: str, kind: str) -> None:
    judgment = _rescue(parent, note, kind, relation="refines", subject_span=note, new_context=note)
    assert judgment.decision == "decline"
    assert (
        "relation re-check said refines; a decline is not rescued on refines"
        in judgment.protocol_notes
    )
    assert [e.kind for e in judgment.metric_events].count("engine_refines_not_rescued") == 1


def test_a_tightens_answer_still_rescues() -> None:
    note = "Alerting now escalates to SEV-1 at or below 300 ms p99 latency."
    judgment = _rescue(
        "Alerting escalates to SEV-1 at or below 500 ms p99 latency.",
        note,
        "directive",
        relation="tightens",
        tighten_kind="rule",
        kept_span="escalates to SEV-1 at or below 300 ms p99 latency",
    )
    assert judgment.decision == "accept_as_directive"
