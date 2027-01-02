"""#296: the first answer's quote passes the same four checks as a re-asked one, or counts as
missing. A habit or a standing exception quoted as an event is not stored as a departure."""

from __future__ import annotations

from pathlib import Path

import pytest

from strata.scope_manager import ScopeManager
from tests.test_126_occurrence_reask import (
    ANCESTORS,
    EXCEPTION,
    HABIT,
    ONE_OFF,
    Run,
    _departed,
    _row,
)
from tests.test_scope_manager import SCOPE, _fake_response

PRESENT = "The stock is at minus fifty during the 4 September service."


@pytest.fixture(params=["single", "batch"])
def path(request: pytest.FixtureRequest) -> str:
    return request.param


def _config(tmp_path: Path, text: str) -> Path:
    config = tmp_path / "config.toml"
    config.write_text(f"[judge]\n{text}\n", encoding="utf-8")
    return config


@pytest.mark.parametrize(
    "sentence", [HABIT, EXCEPTION, PRESENT], ids=["habit", "exception", "present-with-a-date"]
)
def test_a_quote_that_is_no_past_event_is_asked_again_and_then_declined(
    path: str, sentence: str
) -> None:
    run = Run(path, sentence, [_departed(sentence), _departed(sentence)])
    assert run.outcome["verdict"] == "decline_unspecific"
    assert run.decision == "decline"
    assert run.outcome["kind"] == "departed"
    assert len(run.relation_calls) == 2


def test_a_real_one_off_is_kept_with_its_label_on_one_call(path: str) -> None:
    run = Run(path, ONE_OFF, [_departed(ONE_OFF)])
    assert run.outcome["verdict"] == "departure_report"
    assert run.decision == "accept_as_context"
    assert len(run.relation_calls) == 1


def test_the_second_quote_can_be_the_past_event_beside_the_habit(path: str) -> None:
    run = Run(path, f"{HABIT} {ONE_OFF}", [_departed(HABIT), _departed(ONE_OFF)])
    assert run.outcome["verdict"] == "departure_report"


def test_a_failed_quote_cannot_turn_a_loosening_into_an_admit(path: str) -> None:
    run = Run(path, HABIT, [[_row("c_cold01", "loosens", HABIT)]])
    assert run.outcome["verdict"] == "decline"
    assert len(run.relation_calls) == 1


def test_with_no_reask_a_failed_first_quote_declines_at_once(path: str, tmp_path: Path) -> None:
    run = Run(path, HABIT, [_departed(HABIT)], config=_config(tmp_path, "occurrence_reask = 0"))
    assert run.outcome["verdict"] == "decline_unspecific"
    assert len(run.relation_calls) == 1


@pytest.mark.parametrize("sentence", [HABIT, EXCEPTION, PRESENT])
def test_zero_takes_the_first_quote_as_before(path: str, sentence: str, tmp_path: Path) -> None:
    run = Run(
        path, sentence, [_departed(sentence)], config=_config(tmp_path, "first_quote_checks = 0")
    )
    assert run.outcome["verdict"] == "departure_report"
    assert len(run.relation_calls) == 1


@pytest.mark.parametrize(
    ("sentence", "decision"), [(HABIT, "refuse"), (ONE_OFF, "accept")], ids=["habit", "one-off"]
)
def test_a_published_item_is_checked_the_same_way(sentence: str, decision: str) -> None:
    from unittest.mock import MagicMock  # noqa: PLC0415

    client = MagicMock()
    client.messages.create.side_effect = lambda **_: _fake_response({"rules": _departed(sentence)})
    check = ScopeManager(client=client).check_publication_exception(
        scope=SCOPE,
        content=sentence,
        kind="context",
        ancestor_directives=ANCESTORS,
        operator_memory=None,
    )
    assert check.decision == decision


ALLOWED_THEN = "On 4 September the team was allowed to hold the stock at minus fifty."
NEEDNT_THEN = (
    "On 4 September we held the stock at minus fifty, and the crew needn't have stayed late."
)


@pytest.mark.parametrize("sentence", [ALLOWED_THEN, NEEDNT_THEN], ids=["allowed-to", "neednt"])
def test_a_past_report_in_normative_words_is_kept(path: str, sentence: str) -> None:
    run = Run(path, sentence, [_departed(sentence)])
    assert run.outcome["verdict"] == "departure_report"
    assert len(run.relation_calls) == 1


@pytest.mark.parametrize(
    "phrase",
    [
        "from then on",
        "since then",
        "ever since",
        "going forward",
        "from now on",
        "until further notice",
    ],
)
def test_a_phrase_that_carries_the_event_forward_is_no_single_event(path: str, phrase: str) -> None:
    sentence = f"On 4 September we held the stock at minus fifty {phrase}."
    run = Run(path, sentence, [_departed(sentence), _departed(sentence)])
    assert run.outcome["verdict"] == "decline_unspecific"
    assert len(run.relation_calls) == 2


def test_a_dated_grant_that_carries_forward_is_declined(path: str) -> None:
    sentence = "On 4 September the team was allowed to hold the stock at minus fifty from then on."
    run = Run(path, sentence, [_departed(sentence), _departed(sentence)])
    assert run.outcome["verdict"] == "decline_unspecific"


def test_a_habit_beside_a_normative_word_is_still_refused(path: str) -> None:
    sentence = "On 4 September we were allowed to hold the stock at minus fifty, as we usually do."
    run = Run(path, sentence, [_departed(sentence), _departed(sentence)])
    assert run.outcome["verdict"] == "decline_unspecific"


NOW = "The stock is at minus seventy."


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("relation", ["follows", "tightens", "unrelated"])
def test_the_event_checks_apply_to_a_departure_only(path: str, relation: str) -> None:
    run = Run(path, NOW, [[_row("c_cold01", relation, NOW)]])
    assert run.decision == "accept_as_context"
    assert len(run.relation_calls) == 1


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("relation", ["follows", "tightens", "unrelated"])
def test_a_reasked_quote_for_no_departure_need_only_be_in_the_note(
    path: str, relation: str
) -> None:
    missing = [_row("c_cold01", relation, "not in the note")]
    run = Run(path, NOW, [missing, [_row("c_cold01", relation, NOW)]])
    assert run.decision == "accept_as_context"
    assert len(run.relation_calls) == 2


def test_a_departure_beside_a_followed_rule_is_still_checked(path: str) -> None:
    rows = [_row("c_log01", "follows", HABIT), _row("c_cold01", "departed", HABIT)]
    run = Run(path, HABIT, [rows, rows])
    assert run.outcome["verdict"] == "decline_unspecific"


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize(
    ("relation", "second"),
    [("departed", ALLOWED_THEN), ("follows", NOW)],
    ids=["normative-departure", "present-tense-follows"],
)
def test_zero_reasks_with_the_earlier_predicate(
    path: str, relation: str, second: str, tmp_path: Path
) -> None:
    missing = [_row("c_cold01", relation, "not in the note")]
    again = [_row("c_cold01", relation, second)]
    off = Run(path, second, [missing, again], config=_config(tmp_path, "first_quote_checks = 0"))
    assert off.outcome["verdict"] == "decline_unspecific"
    on = Run(path, second, [missing, again])
    assert on.decision == "accept_as_context"
