"""1.25 gate fixes: a batch that edits one line without owners is judged singly (ADR 0021 D6), and
a member a batch would decline only for an unnamed replacement is judged alone first (a11-004)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from strata.app import _judge_batch_and_record
from strata.record_store import ContributorRef
from strata.scope_manager import ScopeManager
from tests.test_125_b2_context_ops import _context, _pending, _seed
from tests.test_125_b4_questions import _answer, _decline
from tests.test_125_b4_questions import _run as single_run
from tests.test_125_b4_questions import world as rules_world  # noqa: F401 — the fixture
from tests.test_scope_manager import _fake_response
from tests.test_v125_batch_conflict import (
    SCOPE,
    _add,
    _batch,
    _replace,
    _run,
    _single,
    _text,
    _tool,
    world,  # noqa: F401 — the fixture
)

pytestmark = pytest.mark.usefixtures("relation_stub")

UNOWNED = "batch_fallback_unowned_line"
NAMING = "batch_fallback_replace_name"


def _unowned_remove(line_id: str) -> dict:
    return {"op": "remove", "line_id": line_id, "reason": "stale"}


def _metric(store, kind: str) -> int:  # noqa: ANN001
    return len(store.list_metric_events(kind=kind))


def test_an_unowned_contested_line_discards_the_batch_and_judges_singly(world) -> None:  # noqa: ANN001, F811
    alpha = _seed(world)["alpha one"]
    members, calls = _run(
        world,
        ["member A on alpha", "member B on beta"],
        lambda _t, m: _batch(
            _unowned_remove(alpha), _replace(alpha, "alpha by B", m[1]), members=m
        ),
        lambda _t, m: _single(_replace(alpha, "alpha by A", m[0])),
        lambda _t, m: _single(_add("delta from B", m[1])),
    )
    # one batch call, then each member once, in arrival order: 1 + N calls, never more
    assert [_tool(c) for c in calls] == ["submit_batch_judgment"] + ["submit_judgment"] * 2
    assert "member A on alpha" in _text(calls[1]) and "member B on beta" in _text(calls[2])
    assert "alpha by A" in _text(calls[2])  # judged against the text A left
    context = _context(world)
    assert "alpha by A" in context and "delta from B" in context and "alpha by B" not in context
    for member in members:
        row = world.store.get_judgment(member)
        assert row.decision == "accept_as_context" and "batch conflict" not in row.notes
    assert _metric(world.store, UNOWNED) == 1


def test_a_single_judging_that_fails_leaves_that_member_pending(world) -> None:  # noqa: ANN001, F811
    alpha = _seed(world)["alpha one"]

    def down(_t: str, _m: list[str]) -> dict:
        raise RuntimeError("judge down")

    members, calls = _run(
        world,
        ["member A on alpha", "member B on beta"],
        lambda _t, m: _batch(_unowned_remove(alpha), _unowned_remove(alpha), members=m),
        lambda _t, m: _single(_replace(alpha, "alpha by A", m[0])),
        down,
    )
    a, b = members
    assert world.store.get_judgment(a) is not None
    assert world.store.get_judgment(b) is None
    assert "alpha by A" in _context(world)


def test_a_batch_with_no_conflict_makes_one_call(world) -> None:  # noqa: ANN001, F811
    alpha = _seed(world)["alpha one"]
    _members, calls = _run(
        world,
        ["member A on alpha", "member B on beta"],
        lambda _t, m: _batch(_unowned_remove(alpha), members=m),
    )
    assert len(calls) == 1
    assert _metric(world.store, UNOWNED) == 0 and _metric(world.store, NAMING) == 0


def test_with_several_waves_the_line_is_withheld(world) -> None:  # noqa: ANN001, F811
    """The single path carries one change id, so a multi-wave refresh cannot be split."""
    alpha = _seed(world)["alpha one"]
    members = [_pending(world, c) for c in ("member A on alpha", "member B on beta")]
    seen: list[str] = []

    def respond(**kwargs: object) -> MagicMock:
        seen.append(_tool(kwargs))
        ops = [_unowned_remove(alpha), _unowned_remove(alpha), _add("delta", members[1])]
        return _fake_response(_batch(*ops, members=members))

    client = MagicMock()
    client.messages.create.side_effect = respond
    _judge_batch_and_record(
        scope=world.fleet.get_scope(SCOPE),
        stratum=world.fleet.strata[0],
        contributions=[world.store.get_contribution(m) for m in members],
        fleet=world.fleet,
        record_store=world.store,
        summary_store=world.summaries,
        scope_manager=ScopeManager(client=client),
        summary_max_words=500,
        change_ids=["chg_1", "chg_2"],
    )
    assert seen == ["submit_batch_judgment"]  # no single judging
    assert "alpha one" in _context(world) and "delta" in _context(world)
    assert any("the line is kept as it was" in world.store.get_judgment(m).notes for m in members)
    assert _metric(world.store, UNOWNED) == 0


# -- a11-004: the name rule alone never declines a member from inside a batch -------------------


def _replacing_batch(w, second: dict):  # noqa: ANN001, ANN202
    members = [
        w.store.append_contribution(
            scope_id="g_org",
            content=content,
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=ContributorRef(
                scope_id="g_org", skill=None, session_id="s1", ts="2026-12-22T00:00:00Z"
            ),
        ).id
        for content in ("Suite runs take an hour now.", "The tag job ran.")
    ]
    rows = [
        {
            "contribution_id": m,
            "decision": "accept_as_context",
            "reasoning": "Fine.",
            "replaces": ["c_suite"] if n == 0 else [],
        }
        for n, m in enumerate(members)
    ]
    answers = [
        {"verdicts": rows, "directive_ops": [], "new_context": "The tag job ran."},
        second,
    ]
    client = MagicMock()
    client.messages.create.side_effect = lambda **_kw: _fake_response(
        answers.pop(0) if len(answers) > 1 else answers[0]
    )
    results = _judge_batch_and_record(
        scope=w.fleet.get_scope("g_org"),
        stratum=w.fleet.strata[0],
        contributions=[w.store.get_contribution(m) for m in members],
        fleet=w.fleet,
        record_store=w.store,
        summary_store=w.summaries,
        scope_manager=ScopeManager(client=client),
        summary_max_words=500,
    )
    calls = client.messages.create.call_args_list
    return members, results, [c for c in calls if _tool(c.kwargs).startswith("submit")]


def _context_answer(**extra: object) -> dict:
    return {
        **_answer([]),
        "decision": "accept_as_context",
        "new_context": "Runs are slow.",
        **extra,
    }


def test_a_member_still_unnamed_alone_is_declined_as_today(rules_world) -> None:  # noqa: ANN001, F811
    members, results, calls = _replacing_batch(rules_world, _context_answer(replaces=["c_suite"]))
    assert [_tool(c.kwargs) for c in calls] == ["submit_batch_judgment", "submit_judgment"]
    assert [r.contribution_id for r in results] == members
    assert [r.decision for r in results] == ["decline", "accept_as_context"]
    assert results[0].reasoning.startswith("This note replaces c_suite without naming them.")
    assert _metric(rules_world.store, NAMING) == 1


def test_a_member_judged_alone_as_replacing_nothing_is_admitted(rules_world) -> None:  # noqa: ANN001, F811
    members, results, calls = _replacing_batch(rules_world, _context_answer(replaces=[]))
    assert len(calls) == 2
    assert [r.decision for r in results] == ["accept_as_context", "accept_as_context"]
    assert rules_world.store.get_judgment(members[0]).decision == "accept_as_context"


def test_a_single_unnamed_replacement_is_still_declined_in_one_call(rules_world) -> None:  # noqa: ANN001, F811
    outcome, client = single_run(rules_world, _decline("x", replaces=["c_suite"]))
    assert outcome.decision == "decline" and client.messages.create.call_count == 1
    assert "without naming" in outcome.reasoning
