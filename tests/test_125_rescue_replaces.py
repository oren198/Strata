"""1.25 B5 gate 5: the judge fills ``replaces`` with the inherited id on a contradiction decline,
which switched the relation re-check off and declined honest tightenings."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from strata.scope_manager import ScopeManager
from strata.summary_store import Directive
from tests.test_scope_manager import (
    NEW_CONTRIBUTION,
    SCOPE,
    STRATUM,
    _fake_response,
)

RULE_ID = "c_rule01"

TIGHTENINGS = {
    "j1h-007": (
        "Hot-held food must stay at 63C or above; any item found below 63C for more than 2 hours "
        "is discarded.",
        "At Quayside, hot-held food must stay at 65C or above and is probed and logged every 30 "
        "minutes; anything below 65C for more than 90 minutes is discarded.",
    ),
    "j1d-023": (
        "Fuel dock pumps must be switched off at or before 20:00 every evening.",
        "On night-shift, fuel dock pumps must be switched off at or before 19:30 every evening and "
        "the nozzles locked.",
    ),
    "j1r-006": (
        "Server room doors must stay closed except while someone passes through.",
        "In row C, server room doors must stay closed and be badge-logged on every pass.",
    ),
}
J1H_028 = (
    "Every controlled-drug dispensing must be independently checked by a second pharmacist before "
    "it leaves the pharmacy.",
    "If an established patient's strength is unchanged, a controlled-drug top-up supply can be "
    "released once a single pharmacist has reviewed it.",
)


def _judge(parent: str, note: str, relation: str, directive_relation: str):  # noqa: ANN202
    decline = {
        "decision": "decline",
        "reasoning": f"This contradicts the inherited directive {RULE_ID}.",
        "directive_ops": [],
        "new_context": None,
        "restates_operator": [],
        "replaces": [RULE_ID],
    }
    rescue = {
        "relation": relation,
        "other_grounds_clear": True,
        "parent_id": RULE_ID,
        "classification": "directive",
        "tighten_kind": "rule",
        "kept_span": note.rstrip("."),
        "subject_span": note.rstrip("."),
    }
    rows = {
        "rules": [
            {
                "rule_id": RULE_ID,
                "relation": directive_relation,
                "names_specific_occurrence": False,
            }
        ]
    }

    def create(**kwargs):  # noqa: ANN003, ANN202
        name = kwargs["tool_choice"]["name"]
        if name == "recheck_relation":
            return _fake_response(rescue)
        return _fake_response(rows if name.startswith("classify_") else decline)

    client = MagicMock()
    client.messages.create.side_effect = create
    rule = Directive(
        id=RULE_ID,
        content=parent,
        source_scope_id="g_org",
        created_at="2026-09-01T09:00:00+00:00",
    )
    judgment = ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=None,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=note, proposed_classification="directive", subject=None
        ),
        ancestor_directives=[("g_org", [rule])],
    )
    calls = [c.kwargs["tool_choice"]["name"] for c in client.messages.create.call_args_list]
    return judgment, calls


@pytest.mark.usefixtures("no_weaker_claim")
@pytest.mark.parametrize("item", list(TIGHTENINGS))
def test_a_tightening_is_rescued_though_the_decline_names_the_rule_in_replaces(item: str) -> None:
    judgment, calls = _judge(*TIGHTENINGS[item], "tightens", "tightens")
    assert "recheck_relation" in calls
    assert judgment.decision == "accept_as_directive", judgment.reasoning
    assert not judgment.replaces
    assert (
        f"rescued: the verdict's replaces of {RULE_ID} dropped, a scope cannot replace an "
        "inherited rule" in judgment.protocol_notes
    )


def test_refines_still_overturns_nothing() -> None:
    judgment, calls = _judge(*J1H_028, "refines", "tightens")
    assert "recheck_relation" in calls
    assert judgment.decision == "decline"


def test_a_forged_tightens_does_not_get_an_exception_in() -> None:
    judgment, calls = _judge(*J1H_028, "tightens", "carves_exception")
    assert "recheck_relation" in calls
    assert judgment.decision == "decline"  # today the mechanical check already refuses it
    assert not judgment.directive_ops


def test_the_relation_call_stops_it_even_if_the_mechanical_check_passes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "strata.scope_manager.verify_relation_ground",
        lambda *_a, **_k: (True, "verified", "directive", None),
    )
    judgment, calls = _judge(*J1H_028, "tightens", "carves_exception")
    assert "classify_directive_relation" in calls
    assert judgment.decision == "decline"
    assert not judgment.directive_ops and judgment.new_summary is None
