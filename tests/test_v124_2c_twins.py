"""Slice 2c: the condense-ON twins of the 2a/2b hold scenarios. The same situations on the DEFAULT
path (condense first), where the hold comes from the condense or the verdict after it."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from strata import pending
from strata.app import JudgeUnavailable, _judge_batch_and_record, _scope_lock
from strata.lineage import context_hash
from strata.metrics import format_memory_report, memory_report

from .lost_directive_world import contributor
from .v124_2c_support import CondenseWorld, condensed, resp, text, verdict

pytestmark = pytest.mark.usefixtures("relation_stub")

CONDENSE = "submit_condensed_context"


@pytest.fixture
def w(tmp_path):  # noqa: ANN001, ANN201
    world = CondenseWorld(tmp_path / "w")
    world.seed()
    yield world
    world.close()


def _health(w: CondenseWorld) -> list[dict]:
    block = pending.build_pending(
        w.rs, w.scope_id, session_id="s1", config_path=None, record_shown=False
    )
    items = [] if block is None else block["items"]
    return [i for i in items if i["kind"] == "memory_health"]


def _held(w: CondenseWorld) -> JudgeUnavailable:
    with pytest.raises(JudgeUnavailable) as caught:
        w.contribute()
    return caught.value


def _words(s: str) -> int:
    return len(s.split())


def _members(w: CondenseWorld, n: int = 2):  # noqa: ANN202
    return [
        w.rs.append_contribution(
            scope_id=w.scope_id,
            content=f"batch note {i}",
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=contributor(w.scope_id),
        )
        for i in range(n)
    ]


def _batch(w: CondenseWorld, members, **kw):  # noqa: ANN001, ANN003, ANN202
    with _scope_lock(w.scope_id):
        return _judge_batch_and_record(
            contributions=members,
            scope=w.scope,
            stratum=w.stratum,
            fleet=w.fleet,
            record_store=w.rs,
            summary_store=w.summaries,
            scope_manager=w.manager,
            summary_max_words=500,
            **kw,
        )


def _collapse(members) -> dict:  # noqa: ANN001
    return {
        "verdicts": [
            {"contribution_id": m.id, "decision": "accept_as_context", "reasoning": "r"}
            for m in members
        ],
        "directive_ops": [],
        "new_context": text(40, "v"),
    }


# -- 2a twins -----


def test_g_arch_twin_a_condense_to_500_then_the_verdict_admits(w):
    """twin of test_g_arch_replay_a_cut_off_then_a_condensed_500_word_answer_is_admitted"""
    w.set_context(text(1741))
    w.condense_script = [resp(condensed(500))]
    w.script = [resp(verdict("accept_as_context", text(510, "v")))]
    outcome = w.contribute()
    assert outcome.decision == "accept_as_context"
    assert _words(w.context()) == 510 and w.order[0] == CONDENSE


def test_g_arch_twin_a_condense_answering_20_words_is_held_and_nothing_is_written(w):
    """twin of test_g_arch_replay_a_cut_off_then_the_33_word_answer_is_held"""
    old = text(1741)
    w.set_context(old)
    w.condense_script = [resp(condensed(20))]
    err = _held(w)
    assert err.error_class == "CondenseFailed" and "ContextLossHold" in str(err)
    assert w.context() == old and w.rs.get_judgment(err.contribution_id) is None
    (attempt,) = [
        a
        for a in w.rs.list_judgment_attempts(scope_id=w.scope_id)
        if a.contribution_id == err.contribution_id
    ]
    assert attempt.error_class == "CondenseFailed"
    (row,) = w.rs.list_metric_events(kind="context_loss_hold")
    assert (row["detail"]["old_words"], row["detail"]["new_words"]) == (1741, 20)
    assert row["detail"]["source"] == "condense"


def test_an_ordinary_condensation_twin_a_condense_to_the_budget_passes(w):
    """twin of test_an_ordinary_condensation_to_the_budget_passes"""
    w.set_context(text(700))
    w.condense_script = [resp(condensed(500))]
    w.script = [resp(verdict("accept_as_context", text(500, "v")))]
    assert w.contribute().decision == "accept_as_context"
    assert not w.rows("context_loss_hold") and not w.rows("condense_failed")


def test_batch_twin_a_condense_answering_20_holds_every_member_and_skips_the_batch(w):
    """twin of test_batch_twin_a_batch_that_would_collapse_the_context_holds_every_member"""
    old = text(900)
    w.set_context(old)
    members = _members(w)
    w.reset_calls()
    w.condense_script = [resp(condensed(20))]
    results = _batch(w, members)
    assert [r.contribution_id for r in results] == [m.id for m in members]
    assert {r.error_class for r in results} == {"CondenseFailed"}
    assert "submit_batch_judgment" not in w.order and w.context() == old


def test_batch_twin_a_good_condense_then_a_batch_that_collapses_it_holds_every_member(w):
    members = _members(w)
    w.set_context(text(900))
    w.reset_calls()
    w.condense_script = [resp(condensed(300))]
    w.script = [resp(_collapse(members))]
    results = _batch(w, members)
    assert {r.error_class for r in results} == {"ContextLossHold"}
    assert _words(w.context()) == 300  # the condensed context stays


def test_refresh_twin_a_condense_answering_20_holds_the_refresh(w):
    """twin of test_refresh_twin_a_refresh_that_would_collapse_the_context_holds"""
    old = text(900)
    w.set_context(old)
    members = _members(w)
    w.reset_calls()
    w.condense_script = [resp(condensed(20))]
    results = _batch(w, members, mode="input_change_refresh", input_changes=[], change_ids=[])
    assert {r.error_class for r in results} == {"CondenseFailed"} and w.context() == old


def test_refresh_twin_a_good_condense_then_a_refresh_that_collapses_it_holds(w):
    members = _members(w)
    w.set_context(text(900))
    w.reset_calls()
    w.condense_script = [resp(condensed(300))]
    w.script = [resp(_collapse(members))]
    results = _batch(w, members, mode="input_change_refresh", input_changes=[], change_ids=[])
    assert {r.error_class for r in results} == {"ContextLossHold"}
    assert _words(w.context()) == 300


def test_the_hold_is_visible_in_stats_memory_twin(w):
    """twin of test_the_hold_is_visible_in_stats_memory"""
    w.set_context(text(1741))
    w.condense_script = [resp(condensed(20))]
    _held(w)
    report = memory_report(w.rs, since_days=30)
    assert {t["kind"] for t in report["totals"]} >= {"context_loss_hold", "condense_failed"}
    shown = format_memory_report(report)
    assert "context_loss_hold" in shown and "condense_failed" in shown


# -- 2b twins -----


def test_memory_health_opens_on_the_first_condense_hold(w):
    """twin of test_it_opens_on_the_first_context_loss_hold"""
    w.set_context(text(900))
    w.condense_script = [resp(condensed(20))]
    _held(w)
    (item,) = _health(w)
    assert "context" in item["reason"] and "900" in item["reason"] and "20" in item["reason"]
    assert "the contribution is pending" in item["reason"]


def test_g_arch_twin_three_condense_holds_open_memory_health_and_the_stats_show_it(w):
    """twin of test_g_arch_replay_three_holds_open_memory_health_and_the_stats_show_it"""
    w.set_context(text(1741))
    for _ in range(3):
        w.condense_script = [resp(condensed(20))]
        assert _held(w).error_class == "CondenseFailed"
    (item,) = _health(w)
    assert "context" in item["reason"] and "1741" in item["reason"]
    report = memory_report(w.rs, since_days=30, now=datetime.now(UTC))
    scope = report["scopes"][w.scope_id]
    assert scope["failures_since_success"] == {"CondenseFailed": 3}
    assert scope["context_loss_holds_since_success"] == 3
    assert "CondenseFailed" in format_memory_report(report)


def test_a_condense_hold_item_is_read_from_the_record_too(w):
    """twin of test_a_loss_hold_item_is_read_from_the_record_too"""
    w.set_context(text(900))
    w.condense_script = [resp(condensed(20))]
    _held(w)
    w.rs._conn.execute("DELETE FROM metrics_events")  # noqa: SLF001
    w.rs._conn.commit()  # noqa: SLF001
    (item,) = _health(w)
    assert "900→20" in item["reason"]


def test_a_condense_hold_writes_one_failed_outcome_row_named_for_the_condense(w):
    """twin of test_a_context_loss_hold_writes_one_failed_row_named_for_it"""
    w.set_context(text(900))
    before = len(w.rows("judgment_outcome"))
    w.condense_script = [resp(condensed(20))]
    _held(w)
    (row,) = w.rows("judgment_outcome")[before:]
    assert row["detail"]["error_class"] == "CondenseFailed" and row["detail"]["outcome"] == "failed"


def test_a_successful_verdict_closes_the_memory_health_item_a_condense_hold_opened(w):
    w.set_context(text(900))
    w.condense_script = [resp(condensed(20))]
    _held(w)
    assert len(_health(w)) == 1
    w.condense_script = [resp(condensed(400))]
    w.script = [resp(verdict("accept_as_context", text(410, "v")))]
    w.contribute("later")
    assert _health(w) == []


# -- the CEO's extra twin -----


def test_a_good_condense_then_a_collapsing_verdict_is_held_and_the_condensed_context_stays(w):
    w.set_context(text(1741))
    w.condense_script = [resp(condensed(300))]
    w.script = [resp(verdict("accept_as_context", text(33, "v")))]
    err = _held(w)
    assert err.error_class == "ContextLossHold"  # 300 -> 33: lost 267 >= 100, 33 < 0.5 x 300
    assert _words(w.context()) == 300  # the condensed context stays written (2c.3)
    assert w.context().startswith("n0 n1 n2")
    assert w.rs.get_judgment(err.contribution_id) is None  # still pending
    assert w.rs.context_lineage_for(w.scope_id, context_hash(text(300, "n"))) is not None
    (item,) = _health(w)
    assert "300" in item["reason"] and "33" in item["reason"]
