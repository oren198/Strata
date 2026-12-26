"""#278 A1: the judge's ``replaces`` question offers only the scope's OWN directive ids.

A scope cannot replace an inherited rule and the engine never reads an inherited id from the field.
Offering one led the judge to name the parent rule on a tightening note and decline it."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from strata import verdict_questions
from strata.operator import OperatorItem
from strata.scope_manager import ScopeManager
from strata.summary_store import Directive, ScopeSummary
from tests.test_scope_manager import (
    NEW_CONTRIBUTION,
    SCOPE,
    SECOND_CONTRIBUTION,
    STRATUM,
    _fake_response,
)

pytestmark = pytest.mark.usefixtures("relation_stub")


def _directive(directive_id: str, scope_id: str, content: str) -> Directive:
    return Directive(
        id=directive_id,
        content=content,
        subject=directive_id,
        source_scope_id=scope_id,
        source_skill="lead",
        created_at="2026-09-01T09:00:00+00:00",
    )


ANCESTORS = [("g_trust", [_directive("c-parent", "g_trust", "Every release is tagged.")])]
OPERATOR = [
    (
        "g_trust",
        [
            OperatorItem(
                id="op_rec0001",
                kind="directive",
                content="Records are kept for two years.",
                subject="records",
                created_at="2026-09-01T09:00:00+00:00",
            )
        ],
    )
]


def _summary(*ids: str) -> ScopeSummary:
    return ScopeSummary(
        scope_id=SCOPE.id,
        directives=[_directive(i, SCOPE.id, f"Own rule {i}.") for i in ids],
        context="",
        updated_at="2026-09-01T09:00:00+00:00",
    )


ACCEPT = {
    "decision": "accept_as_context",
    "reasoning": "Fine.",
    "directive_ops": [],
    "new_context": "The tag job ran.",
}


def _client(*answers: dict) -> MagicMock:
    queue = [_fake_response(a) for a in answers]
    client = MagicMock()
    client.messages.create.side_effect = lambda **_kw: queue.pop(0) if len(queue) > 1 else queue[0]
    return client


def _single(current: ScopeSummary | None, *answers: dict, content: str = "The tag job ran."):  # noqa: ANN202
    client = _client(*answers)
    judgment = ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=current,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=content, proposed_classification="context"
        ),
        ancestor_directives=ANCESTORS,
        operator_memory=OPERATOR,
    )
    return judgment, client.messages.create.call_args_list


def _batch(current: ScopeSummary | None) -> dict:
    """The per-verdict schema of the batch call."""
    members = [NEW_CONTRIBUTION, SECOND_CONTRIBUTION]
    rows = [
        {"contribution_id": m.id, "decision": "accept_as_context", "reasoning": "Fine."}
        for m in members
    ]
    client = _client({"verdicts": rows, "directive_ops": [], "new_context": "The tag job ran."})
    ScopeManager(client=client).judge_batch(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=current,
        recent_contributions=[],
        new_contributions=members,
        ancestor_directives=ANCESTORS,
        operator_memory=OPERATOR,
    )
    schema = client.messages.create.call_args_list[0].kwargs["tools"][0]["input_schema"]
    return schema["properties"]["verdicts"]["items"]


def _first_schema(calls) -> dict:  # noqa: ANN001
    return calls[0].kwargs["tools"][0]["input_schema"]


def test_a_scope_with_only_inherited_directives_is_not_asked_replaces() -> None:
    schema = _first_schema(_single(_summary(), ACCEPT)[1])
    assert "replaces" not in schema["properties"]
    assert "replaces" not in schema["required"]
    # unchanged: the operator question is still asked
    assert schema["properties"]["restates_operator"]["items"]["enum"] == ["op_rec0001"]


def test_replaces_offers_exactly_the_scopes_own_ids() -> None:
    schema = _first_schema(_single(_summary("c-own1", "c-own2"), ACCEPT)[1])
    assert schema["properties"]["replaces"]["items"]["enum"] == ["c-own1", "c-own2"]
    assert "replaces" in schema["required"]


def test_a_batch_with_only_inherited_directives_is_not_asked_replaces() -> None:
    schema = _batch(_summary())
    assert "replaces" not in schema["properties"]
    assert "replaces" not in schema["required"]
    assert "restates_operator" in schema["properties"]


def test_a_batch_verdicts_replaces_offers_exactly_the_scopes_own_ids() -> None:
    schema = _batch(_summary("c-own1"))
    assert schema["properties"]["replaces"]["items"]["enum"] == ["c-own1"]
    assert "replaces" in schema["required"]


def test_an_own_directive_replaced_without_supersedes_is_still_asked_about() -> None:
    declined = {
        "decision": "decline",
        "reasoning": "This contradicts c-own1.",
        "directive_ops": [],
        "new_context": None,
        "restates_operator": [],
        "replaces": [],
    }
    judgment, calls = _single(
        _summary("c-own1"), declined, {**declined, "replaces": ["c-own1"]}, content="No rule."
    )
    assert verdict_questions.UNNAMED_REPLACEMENT_ASK in str(calls[1].kwargs["messages"])
    assert judgment.decision == "decline"
    assert "without naming them" in judgment.reasoning
