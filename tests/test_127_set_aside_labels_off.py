"""#322, hidden in 1.27: while the internal switch is off, a note a user types that starts like a
set-aside mark is ordinary text, exactly as in 1.26. Only "Departure from" is an engine label."""

from __future__ import annotations

import re

import pytest

from strata import set_aside
from strata.judgecheck.scoring import LABEL_RE as SCORING_LABEL_RE
from strata.scope_manager import (
    count_lost_departure_labels,
    departure_label,
    departure_label_from_reasoning,
    split_departure_label,
    with_departure_label,
)
from strata.summary_scope_check import named_scopes

#: the 1.26 pattern, verbatim
OLD_126 = re.compile(r"\ADeparture from (\S+) \(([^)]*)\): ")

TYPED = [
    f"{head} d-17 (g_other): we skip the weekly report this sprint."
    for head in set_aside.HEADS
    if head != set_aside.DEPARTURE_HEAD
]
DEPARTURE = "Departure from d-17 (g_other): we skip the weekly report this sprint."


@pytest.fixture
def switch_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(set_aside, "INTERNAL_MODE", set_aside.ON)


def test_the_switch_ships_off() -> None:
    assert set_aside.INTERNAL_MODE == set_aside.OFF


@pytest.mark.parametrize("text", [*TYPED, DEPARTURE, "plain note", "Departure from nowhere"])
def test_off_a_label_is_what_1_26_called_a_label(text: str) -> None:
    label, body = split_departure_label(text)
    old = OLD_126.match(text)
    assert label == (old.group(0) if old else None)
    assert body == (text[old.end() :] if old else text)
    assert bool(set_aside.LABEL_RE.match(text)) == bool(old)
    assert bool(SCORING_LABEL_RE.match(text)) == bool(old)


@pytest.mark.parametrize("text", TYPED)
def test_off_a_typed_mark_still_gets_its_departure_label(text: str) -> None:
    label = departure_label("d-9", "g_root")
    assert with_departure_label(text, label) == f"{label}{text}"


@pytest.mark.parametrize("text", TYPED)
def test_off_a_typed_mark_in_a_summary_is_not_an_engine_line(text: str) -> None:
    assert count_lost_departure_labels(text, "") == 0
    assert count_lost_departure_labels(DEPARTURE, "") == 1


@pytest.mark.parametrize("text", TYPED)
def test_off_the_summary_scope_check_reads_a_typed_mark(text: str) -> None:
    assert named_scopes(text, ["g_other", "g_me"], "g_me") == ["g_other"]
    assert named_scopes(DEPARTURE, ["g_other", "g_me"], "g_me") == []


def test_off_a_marked_reasoning_line_restores_no_label() -> None:
    reasoning = f"[Published marked: {set_aside.AUTO_HEAD} d-17 (g_other).]"
    assert departure_label_from_reasoning(reasoning) is None


@pytest.mark.usefixtures("switch_on")
@pytest.mark.parametrize("text", TYPED)
def test_on_every_mark_is_an_engine_label(text: str) -> None:
    label, body = split_departure_label(text)
    assert label is not None and body == "we skip the weekly report this sprint."
    assert with_departure_label(text, departure_label("d-9", "g_root")) == text
    assert count_lost_departure_labels(text, "") == 1
    assert named_scopes(text, ["g_other", "g_me"], "g_me") == []
    assert SCORING_LABEL_RE.match(text)
