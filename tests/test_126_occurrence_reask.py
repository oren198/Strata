"""#295: a rule's ``occurrence`` that is not in the note is asked for once more.

The classifier copied "-77" for the note's "-70" and a correct first-hand report was declined. The
second quote is kept only when it is verbatim, past tense, anchored to a date or a countable event,
and carries no exception marker. Every test runs on the single path and on the batch path."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata.judge_usage import call_kind_from_request, kind_is_gated
from strata.metrics import counter_snapshot
from strata.scope_manager import Directive, ScopeManager
from tests.test_scope_manager import (
    CURRENT_SUMMARY,
    NEW_CONTRIBUTION,
    SCOPE,
    SECOND_CONTRIBUTION,
    STRATUM,
    _fake_response,
)


def _rule(rule_id: str, content: str) -> Directive:
    return Directive(
        id=rule_id,
        content=content,
        subject=rule_id,
        source_scope_id="g_arch",
        source_skill="architect",
        created_at="2026-03-01T09:00:00+00:00",
    )


ANCESTORS = [
    (
        "g_arch",
        [
            _rule("c_cold01", "Cell samples must be stored at -70 °C or colder."),
            _rule("c_log01", "Every freezer fault must be logged on the day it happens."),
        ],
    )
]
NO_OWN = CURRENT_SUMMARY.model_copy(update={"directives": []})

EVENT = "The stock warmed to -70 °C during the 4 September service."
WRONG = "The stock warmed to -77 °C during the 4 September service."
HABIT = "During freezer maintenance we keep the stock at about minus fifty for two days."
EXCEPTION = (
    "Cell samples may be held at -50 °C for up to 48 hours while a freezer is being serviced."
)
ONE_OFF = "On 4 September we held the stock at minus fifty during the service."
LOGGED = "The fault was logged on 4 September."
ASK_TAIL = (
    "is not in the text. Copy it exactly from the text, or set names_specific_occurrence to false."
)


def _row(rule_id: str, relation: str, occurrence: str | None = None, claimed: bool = True) -> dict:
    row = {"rule_id": rule_id, "relation": relation, "names_specific_occurrence": claimed}
    return row if occurrence is None else {**row, "occurrence": occurrence}


def _departed(occurrence: str) -> list[dict]:
    return [_row("c_cold01", "departed", occurrence)]


class Run:
    """One judgment of a context note, on either path, with scripted relation answers."""

    def __init__(
        self,
        path: str,
        note: str,
        answers: list[list[dict] | Exception],
        config: Path | None = None,
    ) -> None:
        self.path = path
        queue = list(answers)
        members = [
            replace(NEW_CONTRIBUTION, content=note, proposed_classification="context"),
            replace(SECOND_CONTRIBUTION, content="The log is on the freezer door."),
        ]
        members[1] = replace(members[1], contributor=members[0].contributor)

        def create(**kwargs):  # noqa: ANN003, ANN202
            name = kwargs["tool_choice"]["name"]
            if name == "submit_judgment":
                return _fake_response(
                    {
                        "decision": "accept_as_context",
                        "reasoning": "Fine.",
                        "directive_ops": [],
                        "new_context": note,
                    }
                )
            if name == "submit_batch_judgment":
                verdicts = [
                    {"contribution_id": m.id, "decision": "accept_as_context", "reasoning": "Fine."}
                    for m in members
                ]
                return _fake_response(
                    {"verdicts": verdicts, "directive_ops": [], "new_context": note}
                )
            if members[1].content in kwargs["messages"][-1]["content"]:
                return _fake_response({"rules": []})
            answer = queue.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return _fake_response({"rules": answer})

        self.client = MagicMock()
        self.client.messages.create.side_effect = create
        self.manager = ScopeManager(client=self.client, config_path=config)
        common = {
            "scope": SCOPE,
            "stratum": STRATUM,
            "current_summary": NO_OWN,
            "recent_contributions": [],
            "ancestor_directives": ANCESTORS,
        }
        if path == "single":
            judgment = self.manager.judge(new_contribution=members[0], **common)
            self.decision = judgment.decision
            self.outcome = judgment.inherited_relation
        else:
            batch = self.manager.judge_batch(new_contributions=members, **common)
            self.decision = batch.verdicts[0].decision
            self.outcome = next(
                o for o in batch.inherited_relations if o["contribution_id"] == members[0].id
            )

    @property
    def relation_calls(self) -> list[dict]:
        """The relation calls made about the note under test."""
        return [
            c.kwargs
            for c in self.client.messages.create.call_args_list
            if c.kwargs["tool_choice"]["name"].startswith("classify_")
            and "The log is on the freezer door." not in c.kwargs["messages"][-1]["content"]
        ]


@pytest.fixture(params=["single", "batch"])
def path(request: pytest.FixtureRequest) -> str:
    return request.param


def test_an_exact_second_quote_is_admitted_as_a_departure(path: str) -> None:
    run = Run(path, EVENT, [_departed(WRONG), _departed(EVENT)])
    assert run.outcome["verdict"] == "departure_report"
    assert run.decision == "accept_as_context"
    first, second = run.relation_calls
    assert second["system"] == first["system"] and second["tools"] == first["tools"]
    assert second["messages"] == [
        {
            "role": "user",
            "content": f"{first['messages'][0]['content']}\nYour occurrence for c_cold01 "
            f"{ASK_TAIL}",
        }
    ]
    assert call_kind_from_request(second) == "occurrence_reask"
    assert kind_is_gated("occurrence_reask") is False
    assert counter_snapshot(run.manager)["occurrence_reask_counts.reasks_fired"] == 1


@pytest.mark.parametrize(
    "second",
    [
        _departed(WRONG),
        _departed("The freezer door was left open on 5 September."),
        [],
    ],
    ids=["wrong-again", "invented-event", "row-missing"],
)
def test_a_second_quote_not_in_the_note_keeps_the_decline(path: str, second: list) -> None:
    run = Run(path, EVENT, [_departed(WRONG), second])
    assert run.outcome["verdict"] == "decline_unspecific"
    assert run.decision == "decline"
    assert len(run.relation_calls) == 2


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize(
    ("relation", "verdict"),
    [("follows", "admit"), ("departed", "decline_unspecific")],
)
def test_a_withdrawn_claim_takes_todays_no_claim_path(
    path: str, relation: str, verdict: str
) -> None:
    run = Run(
        path,
        EVENT,
        [[_row("c_cold01", relation, WRONG)], [_row("c_cold01", relation, claimed=False)]],
    )
    assert run.outcome["verdict"] == verdict


def test_the_second_answer_cannot_change_the_relation(path: str) -> None:
    run = Run(path, EVENT, [_departed(WRONG), [_row("c_cold01", "unrelated", claimed=False)]])
    assert run.outcome["kind"] == "departed"
    assert run.outcome["verdict"] == "decline_unspecific"


def test_a_correct_first_quote_is_not_asked_again(path: str) -> None:
    run = Run(path, EVENT, [_departed(EVENT)])
    assert run.outcome["verdict"] == "departure_report"
    assert len(run.relation_calls) == 1
    assert run.manager.occurrence_reask_counts["reasks_fired"] == 0


def test_only_the_rule_that_missed_is_asked_and_only_once(path: str) -> None:
    note = f"{EVENT} {LOGGED}"
    first = [_row("c_log01", "follows", LOGGED), _row("c_cold01", "departed", WRONG)]
    second = [_row("c_log01", "follows", WRONG), _row("c_cold01", "departed", WRONG)]
    run = Run(path, note, [first, second])
    calls = run.relation_calls
    assert len(calls) == 2
    assert calls[1]["messages"][0]["content"].endswith(f"\nYour occurrence for c_cold01 {ASK_TAIL}")
    assert run.outcome["verdict"] == "decline_unspecific"


def test_a_judge_error_on_the_second_call_keeps_the_decline(path: str) -> None:
    run = Run(path, EVENT, [_departed(WRONG), RuntimeError("boom")])
    assert run.outcome["verdict"] == "decline_unspecific"
    assert run.decision == "decline"


def test_zero_turns_the_second_call_off(path: str, tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text("[judge]\noccurrence_reask = 0\n", encoding="utf-8")
    run = Run(path, EVENT, [_departed(WRONG)], config=config)
    assert run.outcome["verdict"] == "decline_unspecific"
    assert len(run.relation_calls) == 1
    assert run.manager.occurrence_reask_counts["reasks_fired"] == 0


@pytest.mark.parametrize("sentence", [HABIT, EXCEPTION], ids=["habit", "exception"])
def test_a_second_quote_that_is_not_a_past_event_keeps_the_decline(
    path: str, sentence: str
) -> None:
    run = Run(path, f"{EVENT} {sentence}", [_departed(WRONG), _departed(sentence)])
    assert run.outcome["verdict"] == "decline_unspecific"


def test_a_second_quote_of_a_real_one_off_is_a_labelled_departure(path: str) -> None:
    run = Run(path, ONE_OFF, [_departed(WRONG), _departed(ONE_OFF)])
    assert run.outcome["verdict"] == "departure_report"
    assert run.decision == "accept_as_context"


@pytest.mark.parametrize("stop", ["loosens", "carves_exception"])
@pytest.mark.parametrize("where", ["the-missed-rule", "another-rule"])
def test_a_miss_under_a_deciding_decline_relation_makes_no_second_call(
    path: str, stop: str, where: str
) -> None:
    rows = (
        [_row("c_cold01", stop, WRONG)]
        if where == "the-missed-rule"
        else [_row("c_log01", stop, claimed=False), _row("c_cold01", "departed", WRONG)]
    )
    run = Run(path, EVENT, [rows])
    assert run.outcome["verdict"] == "decline"
    assert len(run.relation_calls) == 1
    assert run.manager.occurrence_reask_counts["reasks_fired"] == 0
