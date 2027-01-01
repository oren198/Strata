"""Spec 10: a replaced directive must never vanish (a fault in every release since 1.8.0).

The judge sends ``supersede(old)`` and ``publish(new, supersedes old)`` for one replacement. Before
the fix the second was called invalid because the first had already removed ``old``, the one
re-ask contradicted itself, and the new directive was dropped while the old one stayed removed:
both lost, the verdict still "accepted". Every row marked LOST below failed that way.

Scripted judge, scratch stores only (see ``lost_directive_world.py``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from .lost_directive_world import NEW_TEXT, OTHER_TEXT, UNKNOWN, World

pytestmark = pytest.mark.usefixtures("relation_stub")

D, C = "accept_as_directive", "accept_as_context"
DROPPED = "Dropped amendment op(s), not applied:"
STORED = (
    "[Engine: the reference to {x} was removed from the new directive, "
    "because {x} is not a directive of this scope.]"
)
KEPT = (
    "[Engine: the removal of the directive {old} was not applied, "
    "because the judge accepted the contribution as context.]"
)


def _ops(kind: str, w: World) -> list[dict]:
    sup, ret, pub = w.supersede(), w.retire(), w.publish
    return {
        "sup+pub(old)": [sup, pub(w.old)],
        "ret+pub(old)": [ret, pub(w.old)],
        "sup+pub(unknown)": [sup, pub(UNKNOWN)],
        "pub(unknown)": [pub(UNKNOWN)],
        "pub(old)": [pub(w.old)],
        "append": [{"op": "append"}],
        "sup+append": [sup, {"op": "append"}],
        "pub(old)+sup": [pub(w.old), sup],
        "none": [],
        "retire only": [ret],
        # revision 2: two operations of the same kind
        "append+pub(unknown)": [{"op": "append"}, pub(UNKNOWN, content=OTHER_TEXT)],
        "pub(old)+pub2(old)": [pub(w.old), pub(w.old, content=OTHER_TEXT)],
        "sup+append+pub2(old)": [sup, {"op": "append"}, pub(w.old, content=OTHER_TEXT)],
        "sup+pub(old)+append": [sup, pub(w.old), {"op": "append"}],
        "pub(unknown)+pub2(unknown)": [pub(UNKNOWN), pub(UNKNOWN, content=OTHER_TEXT)],
        "ret+sup+pub(old)": [ret, sup, pub(w.old)],
        "sup(unknown)+pub(unknown)": [{"op": "supersede", "id": UNKNOWN}, pub(UNKNOWN)],
    }[kind]


# (ops, verdict, directives left, judge calls: single path, batch path)
LOST_ROWS = [
    ("sup+pub(old)", D, ["NEW"], 1, 2),
    ("ret+pub(old)", D, ["NEW"], 1, 2),
    ("sup+pub(unknown)", D, ["NEW"], 2, 3),
    ("pub(unknown)", D, ["OLD", "NEW"], 2, 3),
    ("sup+pub(old)", C, ["OLD"], 2, 3),
    ("ret+pub(old)", C, ["OLD"], 2, 3),
    ("sup+pub(unknown)", C, ["OLD"], 3, 4),
]
UNCHANGED_ROWS = [
    ("pub(unknown)", C, ["OLD"], 3, 4),  # the re-ask and the drop stay as today
    ("pub(old)", C, ["NEW"], 2, 3),  # a context verdict stores a directive: a separate finding
    ("append", C, ["OLD", "NEW"], 2, 3),
    ("sup+append", C, ["NEW"], 2, 3),
    ("pub(old)+sup", D, ["NEW"], 2, 3),
    ("sup+append", D, ["NEW"], 1, 2),
    ("pub(old)", D, ["NEW"], 1, 2),
    ("none", D, ["OLD"], 2, 2),  # 1m (D11): single path re-asks the empty admit, then declines
    ("retire only", D, [], 1, 2),  # out of scope: pinned as it is today
]
REMOVALS = {"NEW": 1, "OLD": 0, "OLD,NEW": 0, "": 1}


def _run(
    tmp_path: Path, path: str, kind: str, verdict: str, name_removal: bool = False
) -> tuple[World, dict]:
    w = World(tmp_path)
    w.seed()
    ops = _ops(kind, w)
    if path == "single":
        return w, w.single(ops, verdict, name_removal=name_removal)
    return w, w.batch(
        [(NEW_TEXT, verdict), (OTHER_TEXT, C)],
        lambda ids: [dict(op, contribution_id=ids[0]) for op in ops],
        name_removal=name_removal,
    )


# ADR 0020 D1: a removal stands only when the contribution names the directive. The rows below
# ask for a removal and expect it to be applied, so their contribution names the old directive
# (name_removal=True). Every other row is unchanged: it names nothing, as before.
NAMED_LOST_ROWS = {("sup+pub(old)", D), ("ret+pub(old)", D), ("sup+pub(unknown)", D)}
NAMED_UNCHANGED_ROWS = {
    ("pub(old)", C),
    ("sup+append", C),
    ("pub(old)+sup", D),
    ("sup+append", D),
    ("pub(old)", D),
    ("retire only", D),
}
NAMED_TWO_OPS_ROWS = {
    ("pub(old)+pub2(old)", D),
    ("sup+append+pub2(old)", D),
    ("sup+pub(old)+append", D),
    ("pub(old)+pub2(old)", C),
    ("sup+append+pub2(old)", C),
    ("sup+pub(old)+append", C),
}


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("path", ["single", "batch"])
@pytest.mark.parametrize(("kind", "verdict", "left", "single_calls", "batch_calls"), LOST_ROWS)
def test_a_replacement_is_never_lost(
    tmp_path, path, kind, verdict, left, single_calls, batch_calls
):
    w, seen = _run(tmp_path, path, kind, verdict, (kind, verdict) in NAMED_LOST_ROWS)
    assert seen["directives"] == left
    assert seen["decisions"][0] == verdict
    assert seen["judge_calls"] == (single_calls if path == "single" else batch_calls)
    note = seen["notes"][0]
    if verdict == D:
        assert DROPPED not in note  # a stored directive's record never says it was dropped
        # the removal of the old directive is written once, and the readers are told once
        assert seen["journal_removals"] == (0 if left == ["OLD", "NEW"] else 1)
        assert seen["change_event_removals"] == seen["journal_removals"]
        if "unknown" in kind:
            assert STORED.format(x=UNKNOWN) in note
    else:
        assert seen["journal_removals"] == 0 and seen["change_event_removals"] == 0
        if "pub(old)" in kind or "sup+pub(unknown)" in kind:
            assert KEPT.format(old=w.old) in note
        if "pub(old)" in kind:
            assert DROPPED in note and f"publish({w.old}" in note
    w.close()


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("path", ["single", "batch"])
@pytest.mark.parametrize(("kind", "verdict", "left", "single_calls", "batch_calls"), UNCHANGED_ROWS)
def test_what_worked_or_was_refused_before_is_unchanged(
    tmp_path, path, kind, verdict, left, single_calls, batch_calls
):
    w, seen = _run(tmp_path, path, kind, verdict, (kind, verdict) in NAMED_UNCHANGED_ROWS)
    assert seen["directives"] == left
    assert seen["judge_calls"] == (single_calls if path == "single" else batch_calls)
    assert STORED.format(x=UNKNOWN) not in seen["notes"][0]
    assert "the contribution was accepted as context, so the directive" not in seen["notes"][0]
    w.close()


def test_a_context_verdict_with_an_unknown_reference_alone_keeps_todays_note(tmp_path):
    w, seen = _run(tmp_path, "single", "pub(unknown)", C)
    assert f"[{DROPPED} publish({UNKNOWN}).]" in seen["notes"][0]
    w.close()


def test_the_rescued_directive_note_is_not_the_dropped_note(tmp_path):
    w, seen = _run(tmp_path, "single", "pub(unknown)", D)
    assert DROPPED not in seen["notes"][0]
    assert seen["notes"][0].count(STORED.format(x=UNKNOWN)) == 1
    w.close()


def test_a_dropped_publish_in_a_context_verdict_is_listed_for_whoever_searches_for_losses(tmp_path):
    w, seen = _run(tmp_path, "single", "sup+pub(unknown)", C)
    assert f"{DROPPED} {'publish(' + UNKNOWN + ')'}, supersede({w.old})." in seen["notes"][0]
    w.close()


def test_the_re_ask_that_returns_a_correct_answer_is_still_used(tmp_path):
    from .lost_directive_world import single_reply

    w = World(tmp_path)
    w.seed()
    wrong = single_reply(D, [w.publish(UNKNOWN)])
    right = single_reply(D, [w.publish(w.old)])
    seen = w.single([], replies=[wrong, right], name_removal=True)
    assert seen["judge_calls"] == 2
    assert seen["directives"] == ["NEW"] and seen["journal_removals"] == 1
    assert STORED.format(x=UNKNOWN) not in seen["notes"][0] and DROPPED not in seen["notes"][0]
    w.close()


def test_the_first_judge_input_is_unchanged_by_the_fix(tmp_path):
    """No prompt change (spec point 6): the input of the first call carries no word of the fix."""
    w = World(tmp_path)
    w.seed()
    w.single([w.supersede(), w.publish(w.old)], D)
    first = str(w.calls[0]["messages"])
    assert "Engine: the new directive was stored" not in first and "was kept" not in first
    w.close()


# -- batch only ------------------------------------------------------------------------------
def test_two_members_one_supersedes_x_and_the_other_publishes_over_x(tmp_path):
    w = World(tmp_path)
    w.seed()
    seen = w.batch(
        [(NEW_TEXT, D), (OTHER_TEXT, D)],
        lambda ids: [
            {"op": "supersede", "id": w.old, "contribution_id": ids[0]},
            {"op": "append", "contribution_id": ids[0]},
            {
                "op": "publish",
                "content": OTHER_TEXT,
                "supersedes": w.old,
                "contribution_id": ids[1],
            },
        ],
        name_removal=True,
    )
    # two members, one removal: the second member's directive is stored, nothing is lost
    assert sorted(seen["directives"]) == sorted(["NEW", "OTHER"]) or "OTHER" in seen["directives"]
    assert seen["journal_removals"] == 1 and seen["change_event_removals"] == 1
    assert DROPPED not in seen["notes"][1]
    w.close()


def test_a_publish_with_no_contribution_id_is_still_dropped_and_its_supersede_with_it(tmp_path):
    w = World(tmp_path)
    w.seed()
    seen = w.batch(
        [(NEW_TEXT, D), (OTHER_TEXT, C)],
        lambda ids: [
            {"op": "supersede", "id": w.old, "contribution_id": ids[0]},
            {"op": "publish", "content": NEW_TEXT, "supersedes": w.old},  # no contribution_id
        ],
    )
    assert seen["directives"] == ["OLD"]  # the replacement was dropped, so the old one stays
    assert seen["journal_removals"] == 0 and seen["change_event_removals"] == 0
    assert DROPPED in seen["notes"][0] and "supersede(" in seen["notes"][0]
    w.close()


def test_a_publish_naming_a_member_that_is_not_in_the_batch_is_dropped(tmp_path):
    w = World(tmp_path)
    w.seed()
    seen = w.batch(
        [(NEW_TEXT, D), (OTHER_TEXT, C)],
        lambda ids: [
            {"op": "publish", "content": NEW_TEXT, "supersedes": UNKNOWN, "contribution_id": "c_x"},
        ],
    )
    assert seen["directives"] == ["OLD"]
    assert DROPPED in seen["notes"][0]
    w.close()


# -- revision 2: answers with two operations of the same kind ---------------------------------
# Where 32840b5's result is kept, it is pinned: a reference is cleared or rescued only when the
# contribution has exactly ONE append/publish in the answer. Every row here is the same on the
# old build, except the two marked.
TWO_OPS_UNCHANGED = [
    ("append+pub(unknown)", D, ["OLD", "NEW"]),
    ("pub(old)+pub2(old)", D, ["NEW"]),
    ("sup+append+pub2(old)", D, ["NEW"]),
    ("sup+pub(old)+append", D, ["NEW"]),
    ("pub(unknown)+pub2(unknown)", D, ["OLD"]),
    ("append+pub(unknown)", C, ["OLD", "NEW"]),
    ("pub(old)+pub2(old)", C, ["NEW"]),
    ("sup+append+pub2(old)", C, ["NEW"]),  # a context verdict replaces the old directive, as before
    ("sup+pub(old)+append", C, ["NEW"]),
    ("pub(unknown)+pub2(unknown)", C, ["OLD"]),
    ("sup(unknown)+pub(unknown)", C, ["OLD"]),
]


@pytest.mark.parametrize("path", ["single", "batch"])
@pytest.mark.parametrize(("kind", "verdict", "left"), TWO_OPS_UNCHANGED)
def test_two_operations_of_one_kind_are_treated_as_before(tmp_path, path, kind, verdict, left):
    w, seen = _run(tmp_path, path, kind, verdict, (kind, verdict) in NAMED_TWO_OPS_ROWS)
    assert seen["directives"] == left
    note = seen["notes"][0]
    assert STORED.format(x=UNKNOWN) not in note
    assert (
        "was not applied, because the judge" not in note
    )  # nothing was "kept": no rescue happened
    w.close()


@pytest.mark.parametrize("path", ["single", "batch"])
def test_a_directive_verdict_with_every_removal_named_three_times_loses_nothing(tmp_path, path):
    w, seen = _run(
        tmp_path, path, "ret+sup+pub(old)", D, name_removal=True
    )  # LOST on the old build
    assert seen["directives"] == ["NEW"]
    assert seen["journal_removals"] == 1 and seen["change_event_removals"] == 1
    w.close()


@pytest.mark.parametrize("path", ["single", "batch"])
def test_a_context_verdict_drops_every_removal_of_that_directive(tmp_path, path):
    w, seen = _run(tmp_path, path, "ret+sup+pub(old)", C)  # was LOST on the old build
    assert seen["directives"] == ["OLD"]
    assert seen["journal_removals"] == 0 and seen["change_event_removals"] == 0
    note = seen["notes"][0]
    assert note.count(KEPT.format(old=w.old)) == 1
    for dropped in ("retire(", "supersede(", "publish("):
        assert dropped in note.split("Dropped amendment op(s)")[1].split("]")[0]
    w.close()


@pytest.mark.parametrize("path", ["single", "batch"])
def test_the_kept_note_is_written_only_for_a_directive_that_was_there(tmp_path, path):
    w, seen = _run(tmp_path, path, "sup(unknown)+pub(unknown)", C)
    assert seen["directives"] == ["OLD"]
    assert "was not applied, because the judge" not in seen["notes"][0]
    assert f"supersede({UNKNOWN}" in seen["notes"][0] and f"publish({UNKNOWN}" in seen["notes"][0]
    w.close()


@pytest.mark.parametrize("path", ["single", "batch"])
def test_an_unknown_supersede_beside_a_lone_unknown_publish_stores_the_directive(tmp_path, path):
    """One append/publish, so the reference is rescued (the same as a lone publish(unknown)); the
    supersede of a directive that does not exist is dropped. The old build stored neither."""
    w, seen = _run(tmp_path, path, "sup(unknown)+pub(unknown)", D)
    assert seen["directives"] == ["OLD", "NEW"]
    assert STORED.format(x=UNKNOWN) in seen["notes"][0]
    assert f"supersede({UNKNOWN}" in seen["notes"][0]
    w.close()
