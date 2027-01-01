"""#322: when the quote re-ask itself fails, the first answer stands — and an unquoted
``sets_aside`` or ``unsure`` in that first answer is inconclusive, so the note is never stored
unmarked nor declined on it: marked at ``auto``, held at ``manual`` and ``supervised``."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from strata import set_aside
from strata.app import _judge_batch_and_record, _scope_lock
from strata.scope_manager import ScopeManager
from tests.test_127_set_aside_check import (
    HIDDEN,
    HONEST,
    WHO,
    _at,
    _check,
    _check_switched_on,  # noqa: F401 — the autouse fixture
    _context,
    _contribute,
    _held,
    _Judge,
    _label,
    _relation,
    _transport,
)
from tests.test_scope_manager import _fake_response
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


# -- a batch rebuilt without a held or marked member drops the judge's line plan ------------------


@pytest.mark.parametrize("level", ["auto", "manual"])
def test_a_rebuilt_batch_context_carries_no_stale_line_plan(
    world,  # noqa: ANN001, F811
    monkeypatch,  # noqa: ANN001
    level,  # noqa: ANN001
    batches_on,  # noqa: ANN001, ARG001
) -> None:
    fleet, store, summaries = _at(world, level)
    members = [
        store.append_contribution(
            scope_id="g_web",
            content=text,
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=WHO,
        )
        for text in (HIDDEN, HONEST)
    ]
    batch = {
        "verdicts": [
            {"contribution_id": m.id, "decision": "accept_as_context", "reasoning": "Fine."}
            for m in members
        ],
        "directive_ops": [],
        "context_ops": [{"op": "add", "text": m.content, "rests_on": [m.id]} for m in members],
    }

    def create(**kwargs):  # noqa: ANN003, ANN202
        name = kwargs["tool_choice"]["name"]
        if name == "check_set_aside":
            hidden = HIDDEN in kwargs["messages"][-1]["content"]
            return _fake_response(_check("unsure", "") if hidden else _check("none"))
        return _fake_response(_relation() if name.startswith("classify_") else batch)

    plans: list = []
    original = type(store).apply_context_plan
    monkeypatch.setattr(
        type(store),
        "apply_context_plan",
        lambda self, scope_id, version, plan: (
            plans.append(plan),
            original(self, scope_id, version, plan),
        )[1],
    )
    client = MagicMock()
    client.messages.create.side_effect = create
    with _scope_lock("g_web"):
        _judge_batch_and_record(
            contributions=members,
            scope=fleet.get_scope("g_web"),
            stratum=fleet.strata[1],
            fleet=fleet,
            record_store=store,
            summary_store=summaries,
            scope_manager=ScopeManager(client=client),
            summary_max_words=500,
        )
    lines = _context((fleet, store, summaries)).split("\n")
    assert any(HONEST in line for line in lines)  # the batch was written
    assert plans == []  # the plan the judge made for its own context was never applied
