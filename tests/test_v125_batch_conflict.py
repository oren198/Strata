"""1.25 B6 (ADR 0021 D6): two members of one batch edit the same context line.

The engine applies the EARLIER member's op (contribution order) and every conflict-free op, then
re-judges the LATER member alone against the updated context. At most one re-judge per member;
an op that still names the line after it is dropped and noted. Detection is mechanical: one
line id named by the ops of two members (a member owns an op its ``rests_on`` names)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata.app import _judge_batch_and_record
from strata.scope_manager import ScopeManager
from tests.test_125_b2_context_ops import _context, _pending, _seed
from tests.test_scope_manager import _fake_response
from tests.test_v125_note_status import SCOPE, World

#: answers a call: (the call's user text, the batch member ids) -> tool input
Answer = Callable[[str, list[str]], dict]


@pytest.fixture
def world(tmp_path: Path):  # noqa: ANN201
    w = World(tmp_path)
    w.summaries.attach_snapshots(w.store.snapshot_sink(None))
    yield w
    w.store.close()


def _text(kwargs: dict) -> str:
    content = kwargs["messages"][0]["content"]
    return content if isinstance(content, str) else "".join(b.get("text", "") for b in content)


def _batch(*ops: dict, members: Sequence[str]) -> dict:
    return {
        "verdicts": [
            {"contribution_id": m, "decision": "accept_as_context", "reasoning": f"keep {m}"}
            for m in members
        ],
        "directive_ops": [],
        "context_ops": list(ops),
    }


def _single(*ops: dict) -> dict:
    return {
        "decision": "accept_as_context",
        "reasoning": "Re-judged on its own.",
        "directive_ops": [],
        "context_ops": list(ops),
    }


def _replace(line_id: str, text: str, owner: str) -> dict:
    return {"op": "replace", "line_id": line_id, "text": text, "rests_on": [owner]}


def _remove(line_id: str, owner: str) -> dict:
    return {"op": "remove", "line_id": line_id, "reason": "stale", "rests_on": [owner]}


def _add(text: str, owner: str) -> dict:
    return {"op": "add", "text": text, "rests_on": [owner]}


def _run(world: World, contents: Sequence[str], *answers: Answer) -> tuple[list[str], list[dict]]:
    """Judge *contents* as one batch; the n-th call gets the n-th answer (the last repeats)."""
    members = [_pending(world, c) for c in contents]
    calls: list[dict] = []

    def respond(**kwargs: object) -> MagicMock:
        calls.append(kwargs)
        answer = answers[min(len(calls), len(answers)) - 1]
        return _fake_response(answer(_text(kwargs), members))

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
    )
    return members, calls


def _tool(call: dict) -> str:
    return call["tools"][0]["name"]


def test_two_members_edit_one_line_the_earlier_wins_and_the_later_is_re_judged_once(
    world: World,
) -> None:
    """The operator's required test: the earlier edit is applied, the later member is re-judged
    alone, both verdicts are recorded, and there is no loop."""
    ids = _seed(world)
    alpha = ids["alpha one"]
    members, calls = _run(
        world,
        ["member A says alpha is one-A", "member B says alpha is one-B"],
        lambda _t, m: _batch(
            _replace(alpha, "alpha by A", m[0]), _replace(alpha, "alpha by B", m[1]), members=m
        ),
        # the re-judge names the same line again: dropped and noted, never asked again
        lambda _t, m: _single(_replace(alpha, "alpha by B again", m[1])),
    )
    a, b = members
    context = _context(world)
    assert "alpha by A" in context
    assert "alpha by B" not in context
    # one batch call, then ONE single judgment of the later member: no loop
    assert [_tool(c) for c in calls] == ["submit_batch_judgment", "submit_judgment"]
    rejudge = _text(calls[1])
    assert "member B says alpha is one-B" in rejudge
    assert "alpha by A" in rejudge  # judged against the updated context
    assert "NEW CONTRIBUTIONS TO JUDGE" not in rejudge  # alone, not as a batch
    # both members keep their own recorded verdict
    for member in (a, b):
        row = world.store.get_judgment(member)
        assert row is not None and row.decision == "accept_as_context"
    notes_b = world.store.get_judgment(b).notes
    assert "re-judged alone" in notes_b
    assert f"Dropped context-op on {alpha}:" in notes_b
    assert "re-judged" not in world.store.get_judgment(a).notes


@pytest.mark.parametrize("earlier", ["replace", "remove"])
def test_replace_against_remove_on_one_line(world: World, earlier: str) -> None:
    ids = _seed(world)
    alpha = ids["alpha one"]

    def batch(_t: str, m: list[str]) -> dict:
        if earlier == "replace":
            return _batch(_replace(alpha, "alpha by A", m[0]), _remove(alpha, m[1]), members=m)
        return _batch(_remove(alpha, m[0]), _replace(alpha, "alpha by B", m[1]), members=m)

    members, calls = _run(
        world,
        ["member A on alpha", "member B on alpha"],
        batch,
        lambda _t, m: _single(_add("epsilon from B", m[1])),
    )
    context = _context(world)
    if earlier == "replace":
        assert "alpha by A" in context
    else:
        assert "alpha" not in context
        assert "alpha by B" not in context
    assert "epsilon from B" in context  # the re-judge's own change applies
    assert [_tool(c) for c in calls] == ["submit_batch_judgment", "submit_judgment"]
    assert "re-judged alone" in world.store.get_judgment(members[1]).notes


def test_three_members_on_one_line_each_later_member_is_re_judged_once(world: World) -> None:
    ids = _seed(world)
    alpha = ids["alpha one"]
    members, calls = _run(
        world,
        ["member A on alpha", "member B on alpha", "member C on alpha"],
        lambda _t, m: _batch(
            _replace(alpha, "alpha by C", m[2]),  # list order is not contribution order
            _replace(alpha, "alpha by A", m[0]),
            _replace(alpha, "alpha by B", m[1]),
            members=m,
        ),
        lambda t, m: _single(
            _replace(alpha, "alpha by B again", m[1])
            if "member B on alpha" in t
            else _replace(alpha, "alpha by C again", m[2])
        ),
    )
    context = _context(world)
    assert "alpha by A" in context
    assert "alpha by B" not in context and "alpha by C" not in context
    assert [_tool(c) for c in calls] == [
        "submit_batch_judgment",
        "submit_judgment",
        "submit_judgment",
    ]
    assert "member B on alpha" in _text(calls[1])
    assert "member C on alpha" in _text(calls[2])
    for member in members[1:]:
        notes = world.store.get_judgment(member).notes
        assert notes.count("re-judged alone") == 1
        assert f"Dropped context-op on {alpha}:" in notes


def test_the_later_members_conflict_free_ops_still_apply(world: World) -> None:
    ids = _seed(world)
    alpha, gamma = ids["alpha one"], ids["gamma three"]
    members, calls = _run(
        world,
        ["member A on alpha", "member B on alpha and gamma"],
        lambda _t, m: _batch(
            _replace(alpha, "alpha by A", m[0]),
            _replace(alpha, "alpha by B", m[1]),
            _replace(gamma, "gamma by B", m[1]),
            _add("delta from B", m[1]),
            members=m,
        ),
        lambda _t, m: _single(_add("epsilon from B", m[1])),
    )
    context = _context(world)
    assert "alpha by A" in context
    assert "gamma by B" in context and "gamma three" not in context
    assert "delta from B" in context
    assert "epsilon from B" in context
    rejudge = _text(calls[1])
    # the re-judge sees the batch's conflict-free changes already applied
    assert "gamma by B" in rejudge and "delta from B" in rejudge
    assert len(calls) == 2


def test_a_batch_with_no_conflict_makes_no_extra_judge_call(world: World) -> None:
    ids = _seed(world)
    alpha, gamma = ids["alpha one"], ids["gamma three"]
    members, calls = _run(
        world,
        ["member A on alpha", "member B on gamma"],
        lambda _t, m: _batch(
            _replace(alpha, "alpha by A", m[0]), _replace(gamma, "gamma by B", m[1]), members=m
        ),
    )
    context = _context(world)
    assert "alpha by A" in context and "gamma by B" in context
    assert [_tool(c) for c in calls] == ["submit_batch_judgment"]
    for member in members:
        assert "re-judged" not in world.store.get_judgment(member).notes


def _bare_remove(line_id: str) -> dict:
    """A remove as the schema describes it: no ``rests_on``, so it names no member."""
    return {"op": "remove", "line_id": line_id, "reason": "stale"}


def test_a_remove_with_no_rests_on_after_an_edit_is_still_a_conflict(world: World) -> None:
    """D6 detection is by line id alone: a remove naming no member does not undo the earlier
    edit. With no member to re-judge, the op is dropped and noted, and no extra call is made."""
    ids = _seed(world)
    alpha = ids["alpha one"]
    members, calls = _run(
        world,
        ["member A on alpha", "member B drops alpha"],
        lambda _t, m: _batch(_replace(alpha, "alpha by A", m[0]), _bare_remove(alpha), members=m),
    )
    assert "alpha by A" in _context(world)
    assert [_tool(c) for c in calls] == ["submit_batch_judgment"]
    for member in members:
        assert f"batch conflict on {alpha}" in world.store.get_judgment(member).notes


def test_a_remove_with_no_rests_on_first_stands_and_the_later_member_is_re_judged(
    world: World,
) -> None:
    ids = _seed(world)
    alpha = ids["alpha one"]
    members, calls = _run(
        world,
        ["member A drops alpha", "member B on alpha"],
        lambda _t, m: _batch(_bare_remove(alpha), _replace(alpha, "alpha by B", m[1]), members=m),
        lambda _t, m: _single(_add("epsilon from B", m[1])),
    )
    context = _context(world)
    assert "alpha" not in context
    assert "epsilon from B" in context
    assert [_tool(c) for c in calls] == ["submit_batch_judgment", "submit_judgment"]
    assert "member B on alpha" in _text(calls[1])
    assert "re-judged alone" in world.store.get_judgment(members[1]).notes
