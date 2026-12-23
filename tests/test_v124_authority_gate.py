"""ADR 0020 D1 / #209: the judge does not remove a scope's directive on its own say-so.

A removal stands only when the contribution it belongs to came from the owning scope in ordinary
mode and names the directive (``supersedes`` or ``fulfils``). Otherwise the removal is dropped,
the verdict is kept, and the removal is filed as a ``judge_proposal`` retirement candidate. No live
judge: a scripted one answers every call.
"""

from __future__ import annotations

import json

import pytest

from strata.app import _judge_batch_and_record, _scope_lock, run_contribution

from .lost_directive_world import (
    NEW_TEXT,
    OLD_TEXT,
    OTHER_TEXT,
    REASON,
    World,
    _single,
    contributor,
)

pytestmark = pytest.mark.usefixtures("relation_stub")


@pytest.fixture
def w(tmp_path):  # noqa: ANN001, ANN201
    world = World(tmp_path / "w")
    world.seed()
    yield world
    world.close()


def _rows(w: World) -> list:
    return [
        c for c in w.rs.list_retirement_candidates(scope_id=w.scope_id) if c.directive_id == w.old
    ]


def _retirements(w: World) -> list:
    return [r for r in w.rs.list_retirements(scope_id=w.scope_id) if r.directive_id == w.old]


def _named(w: World, **extra: object) -> dict:
    kw = w._kw(NEW_TEXT)
    kw.update(extra)
    return kw


# -- the three paths: an unnamed removal does not stand ----------------------------------


def test_a_status_note_cannot_retire_a_directive(w) -> None:  # noqa: ANN001
    w.script = [_single("accept_as_context", [w.retire()])]
    kw = w._kw("The release train moved to Fridays.")
    kw["proposed_classification"] = "context"
    run_contribution(**kw)
    assert [d.content for d in w._directives()] == [OLD_TEXT]
    (row,) = _rows(w)
    assert row.ground == "judge_proposal" and row.state == "open"
    assert row.note == "the source was wrong"
    assert not _retirements(w)


def test_a_directive_that_names_nothing_cannot_retire_one(w) -> None:  # noqa: ANN001
    obs = w.single([w.retire(), {"op": "append"}])
    assert obs["directives"] == ["OLD", "NEW"]  # the new directive is admitted, OLD stays
    (row,) = _rows(w)
    assert row.ground == "judge_proposal"
    assert json.loads(row.evidence_ids) == [w.rs.list_contributions(scope_id=w.scope_id)[-1].id]
    assert not _retirements(w)


def test_a_supersede_of_an_unnamed_directive_does_not_stand(w) -> None:  # noqa: ANN001
    obs = w.single([w.supersede(), {"op": "append"}])
    assert obs["directives"] == ["OLD", "NEW"]
    (row,) = _rows(w)
    assert row.ground == "judge_proposal" and row.note.startswith("superseded by ")


def test_a_refresh_cannot_retire_a_directive(w) -> None:  # noqa: ANN001
    note = w.rs.append_contribution(
        scope_id=w.scope_id,
        content="The parent withdrew an item.",
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=contributor(w.scope_id),
    )
    w.script = [_single("accept_as_context", [w.retire()])]  # one member: the single shape
    with _scope_lock(w.scope_id):
        _judge_batch_and_record(
            contributions=[note],
            scope=w.scope,
            stratum=w.stratum,
            fleet=w.fleet,
            record_store=w.rs,
            summary_store=w.summaries,
            scope_manager=w.manager,
            summary_max_words=500,
            mode="input_change_refresh",
            input_changes=[],
            change_ids=[],
            hop=1,
        )
    assert [d.content for d in w._directives()] == [OLD_TEXT]
    (row,) = _rows(w)
    assert row.ground == "judge_proposal"


def test_the_overflow_reask_cannot_retire_a_directive(w) -> None:  # noqa: ANN001
    over = _single("accept_as_context", [])
    over["new_context"] = "word " * 600  # over the 500-word budget: the engine re-asks once
    w.script = [over, _single("accept_as_context", [w.retire()])]
    kw = w._kw("A note.")
    kw["proposed_classification"] = "context"
    run_contribution(**kw)
    assert any("over the BUDGET" in str(c.get("messages")) for c in w.calls)  # re-asked
    assert [d.content for d in w._directives()] == [OLD_TEXT]
    (row,) = _rows(w)
    assert row.ground == "judge_proposal"


# -- what does stand ----------------------------------


def test_supersedes_plus_retire_stands_with_a_reason_even_when_the_judge_gave_none(w) -> None:  # noqa: ANN001
    op = {"op": "retire", "id": w.old}  # no changed_circumstance at all
    w.script = [_single("accept_as_directive", [op, {"op": "append"}])]
    run_contribution(**_named(w, supersedes=w.old))
    assert [d.content for d in w._directives()] == [NEW_TEXT]
    (retirement,) = _retirements(w)
    assert retirement.changed_circumstance and NEW_TEXT[:40] in retirement.changed_circumstance
    assert not _rows(w)


def test_a_judge_given_circumstance_is_kept_as_the_reason(w) -> None:  # noqa: ANN001
    w.script = [_single("accept_as_directive", [w.retire(), {"op": "append"}])]
    run_contribution(**_named(w, supersedes=w.old))
    (retirement,) = _retirements(w)
    assert retirement.changed_circumstance == "the source was wrong"


def test_the_reason_is_collapsed_and_capped_at_200_characters(w) -> None:  # noqa: ANN001
    long = "A rule.\n\n" + "very long " * 60
    op = {"op": "retire", "id": w.old}
    w.script = [_single("accept_as_directive", [op, {"op": "append"}])]
    kw = w._kw(long)
    kw["supersedes"] = w.old
    run_contribution(**kw)
    (retirement,) = _retirements(w)
    assert "\n" not in retirement.changed_circumstance
    assert 0 < len(retirement.changed_circumstance) <= 200


def test_a_publish_that_supersedes_an_unnamed_directive_adds_but_does_not_remove(w) -> None:  # noqa: ANN001
    obs = w.single([w.publish(supersedes=w.old)])
    assert obs["directives"] == ["OLD", "NEW"]
    stored = [d for d in w._directives() if d.content == NEW_TEXT]
    assert len(stored) == 1
    (row,) = _rows(w)
    assert row.ground == "judge_proposal"


def test_a_publish_that_names_what_it_supersedes_removes_it(w) -> None:  # noqa: ANN001
    w.script = [_single("accept_as_directive", [w.publish(supersedes=w.old)])]
    run_contribution(**_named(w, supersedes=w.old))
    assert [d.content for d in w._directives()] == [NEW_TEXT]
    assert not _rows(w)


# -- fulfils is unchanged ----------------------------------


def _seed_judged(w: World) -> str:
    before = {d.id for d in w._directives()}
    w.script = [_single("accept_as_directive", [{"op": "append"}])]
    run_contribution(**w._kw(NEW_TEXT, ends={"when": "the audit closes"}))
    (made,) = [d.id for d in w._directives() if d.id not in before]
    w.calls.clear()
    return made


def _fulfil(w: World, target: str, *, scope_id: str, evidence: str | None) -> None:
    op = {"op": "retire", "id": target, "changed_circumstance": evidence}
    w.script = [_single("accept_as_directive", [op])]
    kw = w._kw("The audit closed.")
    kw["fulfils"] = target
    kw["contributor"] = contributor(scope_id)
    run_contribution(**kw)


def test_fulfils_from_the_owning_scope_with_evidence_still_retires(w) -> None:  # noqa: ANN001
    target = _seed_judged(w)
    _fulfil(w, target, scope_id=w.scope_id, evidence="The note reports the audit closed.")
    assert target not in {d.id for d in w._directives()}
    assert not [c for c in w.rs.list_retirement_candidates(scope_id=w.scope_id)]


def test_fulfils_from_another_scope_is_the_unchanged_refusal(w) -> None:  # noqa: ANN001
    target = _seed_judged(w)
    _fulfil(w, target, scope_id=f"{w.scope_id}_kid", evidence="The note reports the audit closed.")
    assert target in {d.id for d in w._directives()}


def test_fulfils_without_evidence_is_the_unchanged_refusal(w) -> None:  # noqa: ANN001
    target = _seed_judged(w)
    _fulfil(w, target, scope_id=w.scope_id, evidence=None)
    assert target in {d.id for d in w._directives()}


# -- the batch path ----------------------------------


def test_batch_removes_what_a_member_names_and_keeps_the_rest(tmp_path) -> None:  # noqa: ANN001
    world = World(tmp_path / "b")
    try:
        x = world.seed()
        y = world.seed(OTHER_TEXT)
        contributions = [
            world.rs.append_contribution(
                scope_id=world.scope_id,
                content=text,
                proposed_classification="directive",
                subject=None,
                supersedes=sup,
                contributor=contributor(world.scope_id),
            )
            for text, sup in ((NEW_TEXT, x), ("Another status line.", None))
        ]
        ids = [c.id for c in contributions]
        world.script = [
            lambda: {
                "verdicts": [
                    {"contribution_id": i, "decision": d, "reasoning": REASON}
                    for i, d in zip(ids, ("accept_as_directive", "accept_as_context"), strict=True)
                ],
                "directive_ops": [
                    {
                        "op": "retire",
                        "id": x,
                        "contribution_id": ids[0],
                        "changed_circumstance": "c",
                    },
                    {
                        "op": "retire",
                        "id": y,
                        "contribution_id": ids[1],
                        "changed_circumstance": "d",
                    },
                    {"op": "append", "contribution_id": ids[0]},
                ],
                "new_context": None,
            }
        ]
        with _scope_lock(world.scope_id):
            _judge_batch_and_record(
                contributions=contributions,
                scope=world.scope,
                stratum=world.stratum,
                fleet=world.fleet,
                record_store=world.rs,
                summary_store=world.summaries,
                scope_manager=world.manager,
                summary_max_words=500,
            )
        left = {d.id for d in world._directives()}
        assert x not in left and y in left
        rows = world.rs.list_retirement_candidates(scope_id=world.scope_id)
        assert [(r.directive_id, r.ground) for r in rows] == [(y, "judge_proposal")]
        assert json.loads(rows[0].evidence_ids) == [ids[1]]
    finally:
        world.close()


# -- flag_directives ----------------------------------


def test_a_flagged_directive_becomes_a_proposal_and_is_not_removed(w) -> None:  # noqa: ANN001
    answer = _single("accept_as_context", [])
    answer["flag_directives"] = [{"id": w.old, "reason": "The release moved to Fridays."}]
    w.script = [answer]
    kw = w._kw("The release train moved to Fridays.")
    kw["proposed_classification"] = "context"
    run_contribution(**kw)
    assert [d.content for d in w._directives()] == [OLD_TEXT]
    (row,) = _rows(w)
    assert row.ground == "judge_proposal" and row.note == "The release moved to Fridays."


def test_a_flag_on_an_unknown_directive_is_ignored(w) -> None:  # noqa: ANN001
    answer = _single("accept_as_context", [])
    answer["flag_directives"] = [{"id": "c_nope", "reason": "x"}]
    w.script = [answer]
    kw = w._kw("A note.")
    kw["proposed_classification"] = "context"
    run_contribution(**kw)
    assert not w.rs.list_retirement_candidates(scope_id=w.scope_id)


# -- the prompts ----------------------------------


def test_the_prompts_say_flag_not_retire() -> None:
    from strata import scope_manager as sm

    system = sm._SYSTEM_PROMPT
    assert "flag_directives" in system
    assert "do not supersede or retire" in system
    assert "`retire` directives that no longer earn their words" not in system
