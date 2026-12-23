"""Slice 2b: every judgment ATTEMPT leaves exactly one outcome row (success or a named failure),
plus the context rows, the daily-cap row, and retention for every 2b kind."""

from __future__ import annotations

import sqlite3

import pytest

from strata.app import JudgeUnavailable, _judge_batch_and_record, _scope_lock, rejudge_contribution
from strata.judge_usage import bind_usage_db, unbind_usage_db

from .lost_directive_world import contributor
from .v124_2b_support import OutcomeWorld, answer, cut, resp, text

pytestmark = pytest.mark.usefixtures("relation_stub")


def _no_condense(tmp_path):  # noqa: ANN001, ANN202
    """The verdict-path guard is what these tests exercise: switch condense-first off."""
    cfg = tmp_path / "no_condense" / ".strata" / "config.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("[memory]\ncondense_enabled = false\n")
    return cfg


@pytest.fixture
def w(tmp_path):  # noqa: ANN001, ANN201
    world = OutcomeWorld(tmp_path / "w")
    world.seed()
    world.manager.config_path = _no_condense(tmp_path)
    yield world
    world.close()


def _outcomes(w: OutcomeWorld) -> list[dict]:
    return w.rows("judgment_outcome")


def test_a_success_writes_exactly_one_outcome_row_with_the_call_facts(w):
    before = len(_outcomes(w))
    w.script = [resp(answer("accept_as_context", text(20)), input_tokens=120, output_tokens=40)]
    outcome = w.contribute()
    rows = _outcomes(w)[before:]
    assert len(rows) == 1
    detail = rows[0]["detail"]
    assert detail["outcome"] == outcome.decision == "accept_as_context"
    assert detail["error_class"] is None
    assert detail["contribution_id"] == outcome.contribution_id
    assert detail["stop_reasons"] and set(detail["stop_reasons"]) == {"tool_use"}
    assert detail["judge_calls"] == len(detail["stop_reasons"])
    assert detail["input_tokens"] >= 120 and detail["output_tokens"] >= 40
    assert detail["judge_calls"] >= 1 and detail["batch_size"] == 1


def test_a_scripted_accept_writes_exactly_one_outcome_and_a_context_size_and_nothing_else(w):
    seen = {r["id"] for r in w.rs.list_metric_events()}
    w.script = [resp(answer("accept_as_context", text(20)))]
    w.contribute()
    new = [r for r in w.rs.list_metric_events() if r["id"] not in seen]
    # the scripted judge answers new_context, so the 1.25 fallback is counted once
    assert sorted(r["kind"] for r in new) == [
        "context_size",
        "judgment_outcome",
        "new_context_fallback",
    ]


def test_a_decline_is_an_outcome_not_a_failure(w):
    before = len(_outcomes(w))
    w.script = [resp(answer("decline"))]
    w.contribute()
    (row,) = _outcomes(w)[before:]
    assert row["detail"]["outcome"] == "decline" and row["detail"]["error_class"] is None


@pytest.mark.parametrize(
    ("script", "error_class"),
    [
        ([cut(), cut(output_tokens=8192)], "JudgeOutputTruncated"),
        ([resp({})], None),
        ([RuntimeError("connection reset")], "RuntimeError"),
    ],
    ids=["truncated_twice", "malformed", "transport"],
)
def test_each_named_failure_writes_one_row_with_its_class(w, script, error_class):
    before = len(_outcomes(w))
    w.script = script
    with pytest.raises(JudgeUnavailable) as caught:
        w.contribute()
    (row,) = _outcomes(w)[before:]
    assert row["detail"]["outcome"] == "failed"
    assert row["detail"]["error_class"] == caught.value.error_class
    if error_class:
        assert row["detail"]["error_class"] == error_class
    assert row["detail"]["contribution_id"] == caught.value.contribution_id


def test_a_truncated_failure_counts_both_calls_and_their_stop_reasons(w):
    w.script = [cut(), cut(output_tokens=8192)]
    with pytest.raises(JudgeUnavailable):
        w.contribute()
    detail = _outcomes(w)[-1]["detail"]
    assert detail["judge_calls"] == 2
    assert detail["stop_reasons"] == ["max_tokens", "max_tokens"]
    assert detail["output_tokens"] == 4096 + 8192


def test_a_context_loss_hold_writes_one_failed_row_named_for_it(w):
    w.set_context(text(900))
    before = len(_outcomes(w))
    w.script = [resp(answer(new_context=text(30, "n")))]
    with pytest.raises(JudgeUnavailable):
        w.contribute()
    (row,) = _outcomes(w)[before:]
    assert row["detail"]["error_class"] == "ContextLossHold"


def _members(w, n=2):  # noqa: ANN001, ANN202
    return [
        w.rs.append_contribution(
            scope_id=w.scope_id,
            content=f"note {i}",
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=contributor(w.scope_id),
        )
        for i in range(n)
    ]


def _batch(w, members):  # noqa: ANN001, ANN202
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
        )


def _batch_answer(members) -> dict:  # noqa: ANN001
    return {
        "verdicts": [
            {"contribution_id": m.id, "decision": "accept_as_context", "reasoning": "r"}
            for m in members
        ],
        "directive_ops": [],
        "new_context": None,
    }


def test_a_batch_writes_one_row_per_member_with_the_batch_size(w):
    members = _members(w, 3)
    before = len(_outcomes(w))
    w.script = [_batch_answer(members)]
    _batch(w, members)
    rows = _outcomes(w)[before:]
    assert sorted(r["detail"]["contribution_id"] for r in rows) == sorted(m.id for m in members)
    assert {r["detail"]["batch_size"] for r in rows} == {3}
    assert {r["detail"]["outcome"] for r in rows} == {"accept_as_context"}


def test_a_failed_batch_writes_one_failed_row_per_member(w):
    members = _members(w, 2)
    before = len(_outcomes(w))
    w.script = [RuntimeError("down")]
    results = _batch(w, members)
    assert all(isinstance(r, JudgeUnavailable) for r in results)
    rows = _outcomes(w)[before:]
    assert len(rows) == 2 and {r["detail"]["outcome"] for r in rows} == {"failed"}


def test_a_rejudge_writes_its_own_outcome_row(w):
    w.script = [RuntimeError("down")]
    with pytest.raises(JudgeUnavailable) as caught:
        w.contribute()
    before = len(_outcomes(w))
    w.script = [resp(answer("accept_as_context", text(20)))]
    rejudge_contribution(
        caught.value.contribution_id,
        fleet=w.fleet,
        record_store=w.rs,
        summary_store=w.summaries,
        scope_manager=w.manager,
        summary_max_words=500,
    )
    (row,) = _outcomes(w)[before:]
    assert row["detail"]["outcome"] == "accept_as_context"


def test_outcome_rows_equal_attempts_over_a_mixed_run(w):
    w.script = [resp(answer("accept_as_context"))]
    w.contribute()
    w.script = [resp(answer("decline"))]
    w.contribute()
    w.fail(3)
    w.script = [cut(), cut()]
    with pytest.raises(JudgeUnavailable):
        w.contribute()
    judged = len(w.rs.list_judgments(scope_id=w.scope_id))
    failed = len(w.rs.list_judgment_attempts(scope_id=w.scope_id))
    assert len(_outcomes(w)) == judged + failed


def test_a_metrics_table_that_cannot_be_written_never_changes_the_judgment(w):
    w.rs._conn.execute("DROP TABLE metrics_events")  # noqa: SLF001
    w.rs._conn.commit()  # noqa: SLF001
    w.script = [resp(answer("accept_as_context", new_context=text(20)))]
    outcome = w.contribute()
    assert outcome.decision == "accept_as_context" and w.context() == text(20)


# -- the context rows ----------------------------------------------------------------------------


def test_a_context_write_writes_context_size_with_words_budget_and_over(w):
    w.script = [resp(answer(new_context=text(120)))]
    w.contribute()
    row = w.rows("context_size")[-1]
    assert row["detail"] == {"words": 120, "budget": 500, "over": False}


def test_context_shrink_is_written_when_new_is_smaller_and_flags_drastic(w):
    w.set_context(text(300))
    w.script = [resp(answer(new_context=text(250, "n")))]
    w.contribute()
    mild = w.rows("context_shrink")[-1]["detail"]
    assert (mild["old_words"], mild["new_words"], mild["drastic"]) == (300, 250, False)
    assert mild["ratio"] == pytest.approx(250 / 300, abs=0.01)


def test_context_shrink_marks_a_drastic_one_even_when_nothing_held_it(w, monkeypatch):
    # rule A's predicate evaluated on the write itself: the guard is bypassed here, as it is on a
    # path that never reaches it, and the row still says drastic
    monkeypatch.setattr("strata.app._check_context_write", lambda *a, **k: None)
    w.set_context(text(400))
    w.script = [resp(answer(new_context=text(120, "n")))]
    w.contribute()
    row = w.rows("context_shrink")[-1]["detail"]
    assert (row["old_words"], row["new_words"], row["drastic"]) == (400, 120, True)


def test_no_shrink_row_when_the_context_grows(w):
    w.set_context(text(50))
    n = len(w.rows("context_shrink"))
    w.script = [resp(answer(new_context=text(80, "n")))]
    w.contribute()
    assert len(w.rows("context_shrink")) == n


def test_over_budget_after_reask_when_the_written_context_is_still_over(w):
    w.script = [resp(answer(new_context=text(700)))]  # the re-ask repeats the same long answer
    w.contribute()
    row = w.rows("over_budget_after_reask")[-1]["detail"]
    assert row["words"] == 700 and row["budget"] == 500
    assert w.rows("context_size")[-1]["detail"]["over"] is True


def test_no_over_budget_row_when_the_context_fits(w):
    n = len(w.rows("over_budget_after_reask"))
    w.script = [resp(answer(new_context=text(100)))]
    w.contribute()
    assert len(w.rows("over_budget_after_reask")) == n


# -- the daily cap ---------------------------------------------------------------------------------


def test_the_daily_cap_refusal_writes_one_fleet_row_and_a_failed_outcome(w, monkeypatch):
    monkeypatch.setenv("STRATA_JUDGE_DAILY_TOKEN_CAP", "0")
    previous = bind_usage_db(w.db)
    try:
        w.script = [resp(answer("accept_as_context"))]
        with pytest.raises(JudgeUnavailable) as caught:
            w.contribute()
    finally:
        unbind_usage_db(previous)
    assert caught.value.error_class == "JudgeDailyCapReached"
    rows = w.rs.list_metric_events(kind="daily_token_cap_reached")
    assert len(rows) == 1
    assert rows[0]["detail"]["cap"] == 0 and "used" in rows[0]["detail"]
    assert _outcomes(w)[-1]["detail"]["error_class"] == "JudgeDailyCapReached"


# -- retention ---------------------------------------------------------------

KINDS_2B = (
    "judgment_outcome",
    "context_size",
    "context_shrink",
    "over_budget_after_reask",
    "daily_token_cap_reached",
    "memory_health_dismissed",
)


def test_every_2b_row_kind_falls_under_the_retention_purge(tmp_path):
    from strata.metrics import MetricEvent

    world = OutcomeWorld(tmp_path / "ret")
    try:
        conn = sqlite3.connect(world.db)
        for kind in KINDS_2B:
            conn.execute(
                "INSERT INTO metrics_events (kind, scope_id, value, detail, at) "
                "VALUES (?, 's', 1, '{}', datetime('now', '-200 days'))",
                (kind,),
            )
        conn.commit()
        conn.close()
        assert world.rs.record_metric_events([MetricEvent("x")], retention_days=90)
        left = {r["kind"] for r in world.rs.list_metric_events()}
        assert not left & set(KINDS_2B)
    finally:
        world.close()


def test_the_app_outcome_write_applies_the_retention_setting(w):
    conn = sqlite3.connect(w.db)
    conn.execute(
        "INSERT INTO metrics_events (kind, scope_id, value, detail, at) "
        "VALUES ('judgment_outcome', 'old', 1, '{}', datetime('now', '-400 days'))"
    )
    conn.execute("DELETE FROM metrics_purge_state")
    conn.commit()
    conn.close()
    w.script = [resp(answer("accept_as_context"))]
    w.contribute()
    assert [
        r for r in w.rs.list_metric_events(kind="judgment_outcome") if r["scope_id"] == "old"
    ] == []
