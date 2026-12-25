"""#317: an input-change refresh also judges each pending notice in its own call, in order."""

from __future__ import annotations

from pathlib import Path

import pytest

from strata.app import DrainFailed
from strata.record_store import RecordStore
from tests.test_drain_scope import _drain, _emit, _ScriptedJudge, _setup


def _three(db_path: str) -> list[str]:
    with RecordStore(db_path) as rs:
        return [_emit(rs, change_id=f"chg_{n}", item_id=f"p_{n}").id for n in range(3)]


def _verdicts(db_path: str) -> list[str]:
    with RecordStore(db_path) as rs:
        return [j.contribution_id for j in rs.list_judgments(scope_id="g_drain")]


def test_three_pending_notices_are_three_calls_and_three_verdicts_in_order(tmp_path: Path) -> None:
    db_path, fleet, summaries = _setup(tmp_path)
    notices = _three(db_path)
    judge = _ScriptedJudge(new_context="Reconciled.")
    outcome = _drain(db_path, fleet, summaries, judge)

    assert judge.batch_calls == []
    assert [c["new_contribution"].id for c in judge.judge_calls] == notices
    # each call is told about its own notice's change, and no other
    assert [[e.change_id for e in c["input_changes"]] for c in judge.judge_calls] == [
        ["chg_0"],
        ["chg_1"],
        ["chg_2"],
    ]
    assert [c["change_id"] for c in judge.judge_calls] == ["chg_0", "chg_1", "chg_2"]
    assert sorted(_verdicts(db_path)) == sorted(notices)
    assert [o.contribution_id for o in outcome.outcomes] == notices
    assert outcome.events_processed == 3
    with RecordStore(db_path) as rs:
        assert rs.list_change_events(scope_id="g_drain", unprocessed_only=True) == []


def test_a_failure_stops_there_and_the_next_drain_judges_the_rest(tmp_path: Path) -> None:
    db_path, fleet, summaries = _setup(tmp_path)
    notices = _three(db_path)

    class _FailsSecond(_ScriptedJudge):
        def judge(self, **kwargs):  # noqa: ANN003, ANN201
            if kwargs["new_contribution"].id == notices[1]:
                raise RuntimeError("scope-manager is down")
            return super().judge(**kwargs)

    with pytest.raises(DrainFailed):
        _drain(db_path, fleet, summaries, _FailsSecond(new_context="Reconciled."))
    assert _verdicts(db_path) == notices[:1]

    judge = _ScriptedJudge(new_context="Reconciled.")
    _drain(db_path, fleet, summaries, judge)
    assert [c["new_contribution"].id for c in judge.judge_calls] == notices[1:]
    assert sorted(_verdicts(db_path)) == sorted(notices)
    with RecordStore(db_path) as rs:
        assert rs.list_change_events(scope_id="g_drain", unprocessed_only=True) == []
