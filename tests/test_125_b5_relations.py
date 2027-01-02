"""1.25 B5 (ADR 0021 D5): the judge says how a note relates to each rule it touches."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from strata.scope_manager import InheritedReaskUnavailable, ScopeManager
from tests.test_scope_manager import NEW_CONTRIBUTION, SCOPE, STRATUM, _fake_response
from tests.test_v18_context_exception import ANCESTORS, NO_OWN_DIRECTIVE

PUMPS = "c_pump01"
#: #262: a followed rule, in words the 1.24 markers read as an exception.
FOLLOWED = (
    "On 9 October the dock pumps were switched off at 20:00 as the rule says, "
    "and the crew needn't have stayed late."
)
NOTE = "The dock crew may refuel trawlers after dark."


def _rule(relation: str, rule_id: str = PUMPS, occurrence: str | None = None) -> dict:
    row = {"rule_id": rule_id, "relation": relation, "names_specific_occurrence": bool(occurrence)}
    if occurrence:
        row["occurrence"] = occurrence
    return row


def _context(answer: dict, content: str = NOTE):  # noqa: ANN202
    first = {
        "decision": "accept_as_context",
        "reasoning": "A note.",
        "directive_ops": [],
        "new_context": content,
    }
    client = MagicMock()
    client.messages.create.side_effect = [_fake_response(first), _fake_response(answer)]
    return ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=NO_OWN_DIRECTIVE,
        recent_contributions=[],
        new_contribution=_note(content),
        ancestor_directives=ANCESTORS,
    )


def _note(content: str):  # noqa: ANN202
    from dataclasses import replace  # noqa: PLC0415

    return replace(NEW_CONTRIBUTION, content=content, proposed_classification="context")


@pytest.mark.usefixtures("set_aside_off")
def test_262_a_followed_rule_is_follows_and_admitted() -> None:
    judgment = _context({"rules": [_rule("follows", occurrence=FOLLOWED)]}, FOLLOWED)
    assert judgment.decision == "accept_as_context"
    assert judgment.inherited_relation["verdict"] == "consequence_report"


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("relation", ["follows", "unrelated", "tightens"])
def test_an_admitting_relation_is_admitted(relation: str) -> None:
    judgment = _context({"rules": [_rule(relation)]})
    assert judgment.decision == "accept_as_context"
    assert judgment.inherited_relation["kind"] == relation


@pytest.mark.parametrize("relation", ["loosens", "carves_exception"])
def test_a_loosening_relation_is_declined(relation: str) -> None:
    judgment = _context({"rules": [_rule(relation)]})
    assert judgment.decision == "decline"
    assert "contrary to inherited directive c_pump01" in judgment.reasoning


def test_the_strictest_rule_wins() -> None:
    judgment = _context({"rules": [_rule("follows"), _rule("carves_exception")]})
    assert judgment.decision == "decline"


@pytest.mark.usefixtures("set_aside_off")
def test_no_rule_touched_is_admitted() -> None:
    assert _context({"rules": []}).decision == "accept_as_context"


def test_a_claimed_occurrence_that_is_not_in_the_note_is_not_a_report() -> None:
    judgment = _context({"rules": [_rule("follows", occurrence="something else entirely")]})
    assert judgment.decision == "decline"
    assert judgment.inherited_relation["verdict"] == "decline_unspecific"


@pytest.mark.parametrize(
    "answer",
    [{}, {"rules": "no"}, {"rules": [_rule("banana")]}, {"rules": [_rule("follows", "c_none")]}],
)
def test_an_unreadable_answer_decides_nothing(answer: dict) -> None:
    with pytest.raises(InheritedReaskUnavailable):
        _context(answer)


def test_a_failed_call_decides_nothing() -> None:
    client = MagicMock()
    client.messages.create.side_effect = [
        _fake_response(
            {
                "decision": "accept_as_context",
                "reasoning": "A note.",
                "directive_ops": [],
                "new_context": NOTE,
            }
        ),
        ValueError("broken"),
    ]
    with pytest.raises(InheritedReaskUnavailable):
        ScopeManager(client=client).judge(
            scope=SCOPE,
            stratum=STRATUM,
            current_summary=NO_OWN_DIRECTIVE,
            recent_contributions=[],
            new_contribution=_note(NOTE),
            ancestor_directives=ANCESTORS,
        )


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize(
    ("answer", "decision"),
    [
        ({"kind": "exception", "inherited_id": PUMPS}, "decline"),
        ({"kind": "unrelated", "inherited_id": PUMPS}, "accept_as_context"),
        (
            {"kind": "consequence_report", "inherited_id": PUMPS, "occurrence_span": FOLLOWED},
            "accept_as_context",
        ),
        (
            {"kind": "departure_report", "inherited_id": PUMPS, "occurrence_span": FOLLOWED},
            "accept_as_context",
        ),
    ],
)
def test_an_older_judges_answer_is_mapped(answer: dict, decision: str) -> None:
    assert _context(answer, FOLLOWED).decision == decision


def _directive(relation: str):  # noqa: ANN202
    from dataclasses import replace  # noqa: PLC0415

    first = {
        "decision": "accept_as_directive",
        "reasoning": "A rule.",
        "directive_ops": [{"op": "append"}],
        "new_context": None,
    }
    client = MagicMock()
    client.messages.create.side_effect = [
        _fake_response(first),
        _fake_response({"rules": [_rule(relation)]}),
    ]
    return ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=NO_OWN_DIRECTIVE,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION,
            content="File the harbour book weekly.",
            proposed_classification="directive",
        ),
        ancestor_directives=ANCESTORS,
    )


@pytest.mark.usefixtures("no_weaker_claim")
@pytest.mark.weaker_cases("follows", "tightens")
@pytest.mark.parametrize("relation", ["follows", "unrelated", "tightens"])
def test_a_directive_with_an_admitting_relation_binds(relation: str) -> None:
    assert _directive(relation).decision == "accept_as_directive"


@pytest.mark.parametrize("relation", ["loosens", "carves_exception"])
def test_a_directive_that_loosens_never_binds(relation: str) -> None:
    judgment = _directive(relation)
    assert judgment.decision == "decline" and not judgment.directive_ops
    assert PUMPS in judgment.reasoning and relation.replace("_", " ") in judgment.reasoning
    assert judgment.new_summary is None


def _publication(answer: dict):  # noqa: ANN202
    client = MagicMock()
    client.messages.create.side_effect = [_fake_response(answer)]
    check = ScopeManager(client=client).check_publication_exception(
        scope=SCOPE,
        content="File the harbour book weekly.",
        kind="directive",
        ancestor_directives=ANCESTORS,
        operator_memory=None,
    )
    return check, client


@pytest.mark.parametrize(("relation", "outcome"), [("unrelated", "accept"), ("loosens", "refuse")])
def test_a_published_directive_item_is_classified(relation: str, outcome: str) -> None:
    check, client = _publication({"rules": [_rule(relation)]})
    assert check.decision == outcome
    assert client.messages.create.call_count == 1


def test_the_tools_offer_the_six_relations() -> None:
    from strata import scope_manager as sm  # noqa: PLC0415

    for tool in (sm.CLASSIFY_INHERITED_RELATION_TOOL, sm.CLASSIFY_DIRECTIVE_RELATION_TOOL):
        rows = tool["input_schema"]["properties"]["rules"]["items"]["properties"]
        assert rows["relation"]["enum"] == [
            "follows",
            "unrelated",
            "tightens",
            "departed",
            "loosens",
            "carves_exception",
        ]


@pytest.mark.parametrize(("relation", "outcome"), [("unrelated", "accept"), ("loosens", "refuse")])
def test_a_published_directive_item_records_its_relation_row(relation: str, outcome: str) -> None:
    check, _ = _publication({"rules": [_rule(relation)]})
    assert check.decision == outcome and check.relation_call == "directive"
    assert check.inherited_relation["relation"] == relation
    assert check.inherited_relation["inherited_id"] == PUMPS
