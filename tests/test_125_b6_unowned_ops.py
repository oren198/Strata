"""ADR 0021 D6, detection by line id alone: an op that names no batch member (a ``remove``, or a
``replace`` resting on none) still conflicts. Every op on that line is withheld this round."""

from __future__ import annotations

import pytest

from tests.test_125_b2_context_ops import _context, _seed
from tests.test_v125_batch_conflict import (
    SCOPE,
    _add,
    _batch,
    _replace,
    _run,
    _single,
    _tool,
    world,  # noqa: F401 — the fixture
)


def _unowned_remove(line_id: str) -> dict:
    return {"op": "remove", "line_id": line_id, "reason": "stale"}


def test_an_unowned_remove_against_an_owned_replace_keeps_the_line(world) -> None:  # noqa: ANN001, F811
    alpha = _seed(world)["alpha one"]
    members, calls = _run(
        world,
        ["member A on alpha", "member B on beta"],
        lambda _t, m: _batch(
            _unowned_remove(alpha), _replace(alpha, "alpha by A", m[0]), members=m
        ),
        lambda _t, m: _single(_replace(alpha, "alpha by A again", m[0])),
    )
    context = _context(world)
    assert "alpha one" in context and "alpha by A" not in context
    assert [_tool(c) for c in calls] == ["submit_batch_judgment", "submit_judgment"]
    notes = world.store.get_judgment(members[0]).notes
    assert "the line is kept as it was" in notes and "re-judged alone" in notes
    assert f"Dropped context-op on {alpha}:" in notes
    assert "re-judged" not in world.store.get_judgment(members[1]).notes


def test_the_re_judge_of_a_withheld_line_can_still_add(world) -> None:  # noqa: ANN001, F811
    alpha = _seed(world)["alpha one"]
    _members, calls = _run(
        world,
        ["member A on alpha", "member B on beta"],
        lambda _t, m: _batch(
            _unowned_remove(alpha), _replace(alpha, "alpha by A", m[0]), members=m
        ),
        lambda _t, m: _single(_add("epsilon from A", m[0])),
    )
    context = _context(world)
    assert "alpha one" in context and "epsilon from A" in context
    assert len(calls) == 2


def test_two_unowned_removes_keep_the_line_and_re_judge_nothing(world) -> None:  # noqa: ANN001, F811
    ids = _seed(world)
    alpha, gamma = ids["alpha one"], ids["gamma three"]
    members, calls = _run(
        world,
        ["member A on alpha", "member B on gamma"],
        lambda _t, m: _batch(
            _unowned_remove(alpha),
            _unowned_remove(alpha),
            _replace(gamma, "gamma by B", m[1]),
            members=m,
        ),
    )
    context = _context(world)
    assert "alpha one" in context and "gamma by B" in context
    assert [_tool(c) for c in calls] == ["submit_batch_judgment"]
    assert any(
        f"batch conflict on {alpha}: the line is kept as it was"
        in world.store.get_judgment(m).notes
        for m in members
    )


def test_a_lone_unowned_remove_is_applied_as_before(world) -> None:  # noqa: ANN001, F811
    alpha = _seed(world)["alpha one"]
    members, calls = _run(
        world,
        ["member A on alpha", "member B on beta"],
        lambda _t, m: _batch(_unowned_remove(alpha), members=m),
    )
    assert "alpha one" not in _context(world)
    assert len(calls) == 1
    assert all("batch conflict" not in world.store.get_judgment(m).notes for m in members)


def test_single_judging_is_untouched(world) -> None:  # noqa: ANN001, F811
    alpha = _seed(world)["alpha one"]
    _members, calls = _run(
        world,
        ["member A on alpha"],
        lambda _t, m: _single(_unowned_remove(alpha), _replace(alpha, "alpha by A", m[0])),
    )
    assert "alpha by A" in _context(world)  # the second op on a line replaces the first
    assert [_tool(c) for c in calls] == ["submit_judgment"]


def _not_stored(world, contribution_id: str) -> list:  # noqa: ANN001, F811
    return [
        n
        for n in world.store.list_pending_notices(scope_id=SCOPE, states=("open",))
        if n.contribution_id == contribution_id and n.kind == "not_stored"
    ]


@pytest.mark.parametrize("stores", [True, False])
def test_the_nothing_stored_notice_follows_the_re_judge(world, stores: bool) -> None:  # noqa: ANN001, F811
    alpha = _seed(world)["alpha one"]

    def rejudge(_t: str, m: list[str]) -> dict:
        if stores:
            return _single(_add("epsilon from A", m[0]))
        return _single(_replace(alpha, "alpha by A again", m[0]))  # frozen: dropped

    members, _calls = _run(
        world,
        ["member A on alpha", "member B on beta"],
        lambda _t, m: _batch(
            _unowned_remove(alpha), _replace(alpha, "alpha by A", m[0]), members=m
        ),
        rejudge,
    )
    a, b = members
    assert bool(_not_stored(world, a)) is not stores
    (other,) = _not_stored(world, b)  # B stored nothing either way
    detail = str(other)
    assert b in detail
    assert (f"nothing stored: {a}" in detail) is not stores


def test_one_members_second_op_on_a_line_is_noted_and_the_first_stands(world) -> None:  # noqa: ANN001, F811
    alpha = _seed(world)["alpha one"]
    members, calls = _run(
        world,
        ["member A on alpha", "member B on beta"],
        lambda _t, m: _batch(
            _replace(alpha, "alpha first", m[0]), _replace(alpha, "alpha second", m[0]), members=m
        ),
    )
    context = _context(world)
    assert "alpha first" in context and "alpha second" not in context
    assert len(calls) == 1
    assert f"named {alpha} twice" in world.store.get_judgment(members[0]).notes
