"""The one-line rule for subject, skill and session id (spec 03a, section 1)."""

from __future__ import annotations

import pytest

from strata import single_line as sl

BREAKS = ["\n", "\r", "\r\n", "\x85", " ", " ", "\x00", "\x0b", "\x0c", "\x7f", "\x9f"]


@pytest.mark.parametrize("br", BREAKS)
def test_a_value_with_a_break_is_not_single_line_and_collapses_to_one_line(br):
    value = f"alpha{br}beta"
    assert not sl.is_single_line(value)
    out = sl.collapse(value)
    assert out == "alpha beta"
    assert sl.is_single_line(out)


def test_runs_and_the_whitespace_around_them_become_one_space_and_the_ends_are_stripped():
    assert sl.collapse("  a \n\r\n  b \x85c \n") == "a b c"
    assert sl.collapse("a  b") == "a  b"  # ordinary inner spacing is left alone


@pytest.mark.parametrize(
    "value",
    [
        "plain",
        "",
        "  padded  ",
        "café ☕ 🚀",
        'quo"te: [br] {c}',
        "a/b",
        "tab\there".replace("\t", " "),
    ],
)
def test_an_ordinary_value_comes_back_as_the_same_object(value):
    assert sl.is_single_line(value)
    assert sl.collapse(value) is value


def test_none_stays_none_and_a_value_with_nothing_left_becomes_none():
    assert sl.collapse(None) is None
    assert sl.collapse("\n\r\x00") is None
    assert sl.collapse(" \n ") is None


def test_the_tab_is_a_control_character_too():
    assert not sl.is_single_line("a\tb")
    assert sl.collapse("a\tb") == "a b"


def test_collapse_noting_adds_the_sentence_only_when_the_value_changed():
    notes: list[str] = []
    assert sl.collapse_noting("fine", "subject", notes) == "fine"
    assert notes == []
    assert sl.collapse_noting("a\nb", "subject", notes) == "a b"
    assert notes == ["The subject was put on one line."]


def test_keyed_comparison_treats_an_empty_label_as_none():
    assert sl.collapse_keyed("") is None
    assert sl.collapse_keyed("x\ny") == "x y"
