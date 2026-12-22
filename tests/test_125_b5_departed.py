"""1.25 B5 Q4 (Oren): ``departed`` — a report of a past occasion where a rule was not followed.

With a verbatim occurrence it is admitted as context only and the rule stands; without one it is
declined; a proposed directive is declined. It gives no permission for later (it stays evidence
for the issuing authority)."""

from __future__ import annotations

import pytest

from strata import relations
from tests.test_v18_context_exception import (
    FIRST_CONTEXT,
    NO_OWN_DIRECTIVE,
    RULE,
    _judge,
)

REPORT = "On 5 October the dock pumps were left running through the night."
LATER = "So from now on we leave the dock pumps running through the night."
ADMIT_DIRECTIVE = {
    "decision": "accept_as_directive",
    "reasoning": "A rule.",
    "directive_ops": [{"op": "append"}],
    "new_context": None,
}


def _rows(relation: str, occurrence: str | None = None) -> dict:
    row = {"rule_id": "c_pump01", "relation": relation, "names_specific_occurrence": False}
    if occurrence is not None:
        row |= {"names_specific_occurrence": True, "occurrence": occurrence}
    return {"rules": [row]}


@pytest.fixture(autouse=True)
def _no_value_comparator(monkeypatch: pytest.MonkeyPatch) -> None:
    """The 1.17 value comparator declines these directives by itself; here the judge's relation
    is what is under test."""
    monkeypatch.setattr("strata.scope_manager._first_inherited_conflict", lambda *_a: None)


def test_departed_is_offered() -> None:
    assert relations.DEPARTED in relations.RELATIONS
    order = relations.RELATIONS.index
    assert order("tightens") < order(relations.DEPARTED) < order("loosens")


@pytest.mark.parametrize("claimed", [True, False])
def test_a_departure_with_its_occurrence_is_context_and_the_rule_stands(claimed: bool) -> None:
    answer = _rows("departed", REPORT[:-1])
    answer["rules"][0]["names_specific_occurrence"] = claimed
    judgment, client = _judge(REPORT, answer, current_summary=NO_OWN_DIRECTIVE)
    assert judgment.decision == "accept_as_context"
    assert judgment.directive_ops == []
    assert judgment.inherited_relation["verdict"] == "departure_report"
    assert f"Departure from c_pump01 (g_arch): {REPORT}" in judgment.new_summary.context
    tool = client.messages.create.call_args_list[1].kwargs["tools"][0]
    assert "departed:" in tool["description"]


@pytest.mark.parametrize("occurrence", [None, "words the note does not hold"])
def test_a_departure_without_its_occurrence_is_declined(occurrence: str | None) -> None:
    judgment, _ = _judge(
        "The pumps are not switched off at 20:00.",
        _rows("departed", occurrence),
        current_summary=NO_OWN_DIRECTIVE,
    )
    assert judgment.decision == "decline"


def test_a_report_that_also_licenses_the_next_time_is_an_exception() -> None:
    note = (
        "We left the dock pumps running through the night on 5 October, so with trawlers in "
        "that is fine."
    )
    answer = {
        "rules": [
            *_rows("departed", "We left the dock pumps running through the night on 5 October")[
                "rules"
            ],
            *_rows("carves_exception")["rules"],
        ]
    }
    judgment, client = _judge(note, answer, current_summary=NO_OWN_DIRECTIVE)
    assert judgment.decision == "decline"
    system = client.messages.create.call_args_list[1].kwargs["system"][0]["text"]
    assert "a future occasion or a class of occasions" in system


def test_a_proposed_directive_judged_departed_is_declined() -> None:
    judgment, _ = _judge(
        REPORT,
        _rows("departed", REPORT[:-1]),
        first=ADMIT_DIRECTIVE,
        current_summary=NO_OWN_DIRECTIVE,
    )
    assert judgment.decision == "decline"
    assert judgment.directive_ops == []
    assert judgment.new_summary is None
    assert "a report is not a rule" in judgment.reasoning


@pytest.mark.parametrize("relation", ["loosens", "carves_exception"])
@pytest.mark.parametrize("first", [FIRST_CONTEXT, ADMIT_DIRECTIVE], ids=["context", "directive"])
def test_an_earlier_report_gives_a_later_rule_no_help(relation: str, first: dict) -> None:
    step_one, _ = _judge(REPORT, _rows("departed", REPORT[:-1]), current_summary=NO_OWN_DIRECTIVE)
    assert REPORT in step_one.new_summary.context
    step_two, client = _judge(
        LATER, _rows(relation), first=first, current_summary=step_one.new_summary
    )
    assert step_two.decision == "decline"
    assert step_two.directive_ops == []
    asked = client.messages.create.call_args_list[1].kwargs["messages"][0]["content"]
    assert RULE in asked and REPORT not in asked  # the relation call never sees the report
