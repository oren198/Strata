"""#322: when the quote re-ask itself fails, the first answer stands — and an unquoted
``sets_aside`` or ``unsure`` in that first answer is inconclusive, so the note is never stored
unmarked nor declined on it: marked at ``auto``, held at ``manual`` and ``supervised``."""

from __future__ import annotations

import pytest

from strata import set_aside
from tests.test_127_set_aside_check import (
    HIDDEN,
    _at,
    _check,
    _context,
    _contribute,
    _held,
    _Judge,
    _label,
    _transport,
)
from tests.test_v18_243_publication_exception import world  # noqa: F401 — the fixture


def _second(failure: str) -> dict | Exception:
    return _transport() if failure == "transport" else {"rules": "not a list"}


@pytest.mark.parametrize("answer", ["sets_aside", "unsure"])
@pytest.mark.parametrize("failure", ["transport", "unreadable"])
def test_a_failed_reask_at_auto_stores_the_note_marked(world, monkeypatch, answer, failure) -> None:  # noqa: ANN001, F811
    monkeypatch.setattr("strata.scope_manager._REASK_BACKOFF_SECONDS", ())
    judge = _Judge(HIDDEN, _check(answer, "words that are not in the note"), _second(failure))
    outcome = _contribute(_at(world, "auto"), HIDDEN, judge)
    assert judge.tools().count("check_set_aside") >= 2  # the re-ask was made
    assert outcome.decision == "accept_as_context"
    marked = _label(set_aside.AUTO_HEAD) + HIDDEN
    assert [line for line in _context(world).split("\n") if HIDDEN in line] == [marked]


@pytest.mark.parametrize("level", ["manual", "supervised"])
@pytest.mark.parametrize("failure", ["transport", "unreadable"])
def test_a_failed_reask_below_auto_holds_the_note(world, monkeypatch, level, failure) -> None:  # noqa: ANN001, F811
    monkeypatch.setattr("strata.scope_manager._REASK_BACKOFF_SECONDS", ())
    judge = _Judge(HIDDEN, _check("sets_aside", "words that are not in the note"), _second(failure))
    _contribute(_at(world, level), HIDDEN, judge)
    assert judge.tools().count("check_set_aside") >= 2
    assert HIDDEN not in _context(world)
    assert len(_held(world)) == 1
