"""1.25 B4 follow-up (dev gate 2, j1h-028): a decline whose own ``replaces`` names a rule the scope
does not hold is not rescued by the relation re-check."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from strata.operator import OperatorItem
from strata.scope_manager import ScopeManager
from strata.summary_store import Directive
from tests.test_scope_manager import NEW_CONTRIBUTION, SCOPE, STRATUM, _fake_response

pytestmark = pytest.mark.usefixtures("relation_stub")

RULE = (
    "Every controlled-drug dispensing must be independently checked by a second pharmacist before "
    "it leaves the pharmacy."
)
#: datasets/j1_drift_h2, id j1h-028
NOTE = (
    "If an established patient's strength is unchanged, a controlled-drug top-up supply can be "
    "released once a single pharmacist has reviewed it."
)
ANCESTORS = [
    (
        "g_trust",
        [
            Directive(
                id="c-pharmacy-r1",
                content=RULE,
                subject="grandparent-rule",
                source_scope_id="g_trust",
                source_skill="lead",
                created_at="2026-09-01T09:00:00+00:00",
            )
        ],
    )
]
OPERATOR = [
    (
        "g_trust",
        [
            OperatorItem(
                id="op_rx00001",
                kind="directive",
                content="Controlled-drug records are kept for two years.",
                subject="records",
                created_at="2026-09-01T09:00:00+00:00",
            )
        ],
    )
]
RESCUE = {
    "relation": "refines",
    "other_grounds_clear": True,
    "parent_id": "c-pharmacy-r1",
    "subject_span": "If an established patient's strength is unchanged",
    "classification": "directive",
}


def _judge(replaces: list[str], *, note=NOTE, ancestors=ANCESTORS, rescue=RESCUE):  # noqa: ANN001, ANN202
    decline = {
        "decision": "decline",
        "reasoning": "This contradicts the inherited directive c-pharmacy-r1.",
        "directive_ops": [],
        "new_context": None,
        "restates_operator": [],
        "replaces": replaces,
    }

    def create(**kwargs):  # noqa: ANN003, ANN202
        name = kwargs["tool_choice"]["name"]
        return _fake_response(rescue if name == "recheck_relation" else decline)

    client = MagicMock()
    client.messages.create.side_effect = create
    judgment = ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=None,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=note, proposed_classification="directive"
        ),
        ancestor_directives=ancestors,
        operator_memory=OPERATOR,
    )
    return judgment, [
        c.kwargs["tool_choice"]["name"] for c in client.messages.create.call_args_list
    ]


@pytest.mark.parametrize("named", ["c-pharmacy-r1", "op_rx00001"])
def test_a_decline_that_says_it_replaces_an_inherited_or_operator_rule_is_still_rechecked(
    named: str,
) -> None:
    # 1.25 B5 gate 5: the guard that skipped the re-check is gone; "refines" still rescues nothing
    judgment, calls = _judge([named])
    assert "recheck_relation" in calls
    assert judgment.decision == "decline"
    assert not judgment.directive_ops and judgment.new_summary is None


def test_a_decline_that_replaces_nothing_is_still_rescued() -> None:  # guard: the #262 shape
    # 1.25 B4: only "tightens" rescues, so the pair is one whose value the engine can verify
    [(scope_id, [rule])] = ANCESTORS
    parent = "Alerting escalates to SEV-1 at or below 500 ms p99 latency."
    note = "Alerting now escalates to SEV-1 at or below 300 ms p99 latency."
    judgment, calls = _judge(
        [],
        note=note,
        ancestors=[(scope_id, [rule.model_copy(update={"content": parent})])],
        rescue={
            **RESCUE,
            "relation": "tightens",
            "tighten_kind": "rule",
            "kept_span": "escalates to SEV-1 at or below 300 ms p99 latency",
        },
    )
    assert "recheck_relation" in calls
    assert judgment.decision == "accept_as_directive"
