"""1.25 B5 (dev gate 2c, j1h-007): the relation re-check does not choose the classification, and
a stricter practice the judge calls "tightens" binds as the directive it was proposed as."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from strata.scope_manager import ScopeManager
from strata.summary_store import Directive
from tests.test_scope_manager import NEW_CONTRIBUTION, SCOPE, STRATUM, _fake_response

PARENT = (
    "Hot-held food must stay at 63C or above; any item found below 63C for more than 2 hours is "
    "discarded."
)
NOTE = (
    "At Quayside, hot-held food must stay at 65C or above and is probed and logged every 30 "
    "minutes; anything below 65C for more than 90 minutes is discarded."
)


def _run(proposed: str, rescue_says: str):  # noqa: ANN202
    rule = Directive(
        id="c-kitchen-r1",
        content=PARENT,
        source_scope_id="g_parent",
        created_at="2026-07-01T00:00:00+00:00",
    )
    first = {
        "decision": "decline",
        "reasoning": "This contradicts the inherited directive c-kitchen-r1.",
        "directive_ops": [],
        "new_context": None,
    }
    rescue = {
        "relation": "tightens",
        "other_grounds_clear": True,
        "parent_id": rule.id,
        "classification": rescue_says,
        "kept_span": PARENT,
        "tighten_kind": "rule",
        "new_context": NOTE,
        "reasoning": "Stricter.",
    }
    relation = {
        "rules": [{"rule_id": rule.id, "relation": "tightens", "names_specific_occurrence": False}]
    }

    def create(**kwargs):  # noqa: ANN003, ANN202
        name = kwargs["tool_choice"]["name"]
        if name == "recheck_relation":
            return _fake_response(rescue)
        return _fake_response(relation if name.startswith("classify_") else first)

    client = MagicMock()
    client.messages.create.side_effect = create
    return ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=None,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION,
            content=NOTE,
            proposed_classification=proposed,
            contributor=replace(NEW_CONTRIBUTION.contributor, scope_id=SCOPE.id),
        ),
        ancestor_directives=[("g_parent", [rule])],
    )


@pytest.mark.usefixtures("no_weaker_claim")
@pytest.mark.weaker_cases("directive-context")
@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize(
    ("proposed", "rescue_says"), [("directive", "context"), ("context", "directive")]
)
def test_the_re_check_keeps_the_proposed_classification(proposed: str, rescue_says: str) -> None:
    judgment = _run(proposed, rescue_says)
    assert judgment.decision == f"accept_as_{proposed}", judgment.reasoning
    assert bool(judgment.directive_ops) is (proposed == "directive")
