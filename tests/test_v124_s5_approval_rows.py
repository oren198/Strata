"""1.24.0 slice 5 (plan-1240 acceptance): ``review.approve`` writes one ``rule_change`` metric row
per op it actually applies, naming the requester and the approver. A lapse, a refusal or a reject
writes none."""

from __future__ import annotations

from pathlib import Path

import pytest

from strata import review
from strata.app import drain_scope
from strata.record_store import ContributorRef
from strata.scope_manager import BatchVerdict, DirectiveOp, ScopeManagerBatchJudgment
from tests.v121_126_support import World, directive_answer

RETIRE = [{"op": "retire", "id": "c_tokens", "changed_circumstance": "No longer so."}]


@pytest.fixture
def world(tmp_path: Path):  # noqa: ANN201
    w = World(tmp_path, {"g_org": 1})
    yield w
    w.close()


def _rows(w: World) -> list[dict]:
    return w.store.list_metric_events(kind="rule_change", scope_id="g_org")


def test_nothing_is_written_while_the_ops_are_held(world: World) -> None:
    world.propose(
        directive_answer([{"op": "supersede", "id": "c_tokens"}, {"op": "append"}]),
        supersedes="c_tokens",
    )
    assert _rows(world) == []


def test_an_approval_of_n_ops_writes_n_rows_naming_requester_and_approver(world: World) -> None:
    outcome = world.propose(
        directive_answer([{"op": "supersede", "id": "c_tokens"}, {"op": "append"}]),
        supersedes="c_tokens",
    )
    review.approve(outcome.contribution_id, operator="oren", **world.kw())
    rows = _rows(world)
    assert sorted(r["detail"]["op"] for r in rows) == ["append", "supersede"]
    for row in rows:
        assert row["detail"]["requester"] == "g_org"
        assert row["detail"]["level"] == "own"
        assert row["detail"]["approved_by"] == "oren"
        assert row["detail"]["contribution_id"] == outcome.contribution_id


def test_a_single_retire_op_writes_one_row(world: World) -> None:
    outcome = world.propose(directive_answer(RETIRE), supersedes="c_tokens")
    review.approve(outcome.contribution_id, operator="oren", **world.kw())
    assert [r["detail"]["op"] for r in _rows(world)] == ["retire"]


def test_an_approved_session_retirement_request_writes_one_row_for_the_requester(
    world: World,
) -> None:
    request = review.request_retirement(
        "g_org",
        "c_tokens",
        "correction",
        "It was never right.",
        actor_session_id="sess_a",
        **world.kw(),
    )
    assert _rows(world) == []
    review.approve(request.id, operator="oren", **world.kw())
    (row,) = _rows(world)
    assert row["detail"]["op"] == "retire"
    assert row["detail"]["requester"] == "g_org" and row["detail"]["approved_by"] == "oren"


def test_a_lapse_writes_no_rows(world: World) -> None:
    outcome = world.propose(directive_answer(RETIRE), supersedes="c_tokens")
    world.replace_directive("c_tokens", "c_other", "Something else entirely.")
    act = review.approve(outcome.contribution_id, operator="oren", **world.kw())
    assert act.action == "lapse"
    assert _rows(world) == []


def test_a_refused_approval_writes_no_rows(world: World) -> None:
    outcome = world.propose(
        directive_answer([{"op": "supersede", "id": "c_tokens"}, {"op": "append"}]),
        supersedes="c_tokens",
    )
    world.replace_directive("c_tokens", "c_other", "Something else entirely.")
    with pytest.raises(review.ReviewRefusal):
        review.approve(outcome.contribution_id, operator="oren", **world.kw())
    assert _rows(world) == []


def test_a_reject_writes_no_rows(world: World) -> None:
    outcome = world.propose(directive_answer(RETIRE), supersedes="c_tokens")
    review.reject(outcome.contribution_id, "No.", operator="oren", **world.kw())
    assert _rows(world) == []


def test_a_repeat_approval_does_not_write_the_rows_twice(world: World) -> None:
    outcome = world.propose(directive_answer(RETIRE), supersedes="c_tokens")
    review.approve(outcome.contribution_id, operator="oren", **world.kw())
    with pytest.raises(review.ReviewRefusal):
        review.approve(outcome.contribution_id, operator="oren", **world.kw())
    assert len(_rows(world)) == 1


def test_the_batch_member_twin(world: World) -> None:
    """A batch member held at level 1 carries its own ops: approving it writes its rows only."""
    contributor = ContributorRef(
        scope_id="g_org",
        skill="scope-manager",
        session_id="change-event",
        ts="2026-11-21T00:00:00Z",
    )
    for change_id, item in (("chg_1", "pub_1"), ("chg_2", "pub_2")):
        world.store.append_change_notice(
            scope_id="g_org",
            content=f"[Input change {change_id}: {item} was withdrawn.]",
            contributor=contributor,
            change_id=change_id,
            source_scope_id="g_org",
            item_id=item,
            kind="withdrawn",
            hop=0,
        )

    class _Manager:
        def judge(self, **_kw):  # noqa: ANN003, ANN201
            raise AssertionError("a drain of several notices judges as a batch")

        def judge_batch(self, **kwargs):  # noqa: ANN003, ANN201
            members = kwargs["new_contributions"]
            summary = world.summaries.read("g_org")
            return ScopeManagerBatchJudgment(
                verdicts=[
                    BatchVerdict(
                        contribution_id=c.id, decision="accept_as_directive", reasoning="Refresh."
                    )
                    for c in members
                ],
                directive_ops=[
                    DirectiveOp(op="retire", id="c_tokens", contribution_id=members[0].id)
                ],
                new_summary=summary.model_copy(
                    update={"directives": [d for d in summary.directives if d.id != "c_tokens"]}
                ),
                change_ids=list(kwargs.get("change_ids") or []),
                hop=kwargs.get("hop", 0),
            )

    drain_scope("g_org", scope_manager=_Manager(), summary_max_words=500, **world.kw())
    held = [i for i in review.list_held(record_store=world.store).items if i.kind == "judgment"]
    assert held and _rows(world) == []
    review.approve(held[0].id, operator="oren", **world.kw())
    rows = _rows(world)
    assert [r["detail"]["op"] for r in rows] == ["retire"]
    assert rows[0]["detail"]["requester"] == "g_org" and rows[0]["detail"]["approved_by"] == "oren"
