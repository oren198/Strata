"""1.24.1 S1 (spec-1241 section 4): T1-T4 and T8, the no_success_hours alert. Each is RED on 1.24.0
(af13775) except T8, a GUARD. Real engine paths where a row is written; rows seeded for the aged
shapes (g_ceo, g_fe_dev, g_active, "quiet time alone")."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from strata import alerts, health, memory_settings
from strata.app import JudgeUnavailable
from strata.metrics import format_memory_report, memory_report
from strata.record_store import judge_queue
from tests.fixtures.aged_store import PINNED, AgedStore, build_aged_store
from tests.test_v124_2a_truncation import cut
from tests.v124_s6_support import ArchWorld, _no_condense, open_alerts

NO_SUCCESS = "no_success_hours"


@pytest.fixture
def aged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    a = build_aged_store(tmp_path / "aged")
    a.env(monkeypatch)
    yield a
    a.close()


def _open(a: AgedStore, scope: str) -> list[dict]:
    return [r for r in alerts.list_alerts(a.store) if r["scope_id"] == scope]


def _evaluate(a: AgedStore, *, hours: float = 0) -> None:
    alerts.evaluate_time_triggers(a.store, now=PINNED + timedelta(hours=hours))


def test_t1_processed_refresh_and_engine_note_rows_raise_no_alert_and_close_an_open_one(
    aged: AgedStore,
) -> None:
    """g_ceo shape: a scope whose only unjudged rows are processed manager-refresh rows (and an
    engine note)."""
    from tests.lost_directive_world import contributor  # noqa: PLC0415

    aged.store.append_contribution(
        scope_id="g_quiet", content="a notice could not be written",
        proposed_classification="context", subject="change-emission-failed", supersedes=None,
        contributor=contributor("g_quiet"),
    )  # fmt: skip
    assert _open(aged, "g_quiet")  # the alert 1.24.0 left open is there to start with
    _evaluate(aged)
    assert _open(aged, "g_quiet") == []  # nothing waits for a judge: no alert, the open one closed


def test_t2_refresh_queue_rows_on_an_idle_scope_raise_no_alert_and_stats_shows_them_apart(
    aged: AgedStore,
) -> None:
    """g_fe_dev shape: 5 refresh-queue rows on an idle scope. PROPOSED names (Aron to confirm):
    the stats JSON key ``refresh_queue`` (scope -> depth, scopes with a queue only) and a text
    line that says "refresh queue"."""
    _evaluate(aged)
    assert _open(aged, "g_idle") == []
    report = memory_report(aged.store, since_days=30)
    assert report["scopes"]["g_idle"]["waiting"] == 0  # a refresh row is not "waiting for a judge"
    assert report["refresh_queue"] == {"g_idle": 5}
    text = format_memory_report(report)
    (line,) = [ln for ln in text.splitlines() if "refresh queue" in ln.lower()]
    assert "g_idle" in line and "5" in line


def test_t3_a_scope_removed_from_the_fleet_raises_no_alert_and_the_open_one_closes(
    aged: AgedStore,
) -> None:
    """g_active shape: unjudged rows in a scope that is no longer in fleet.yaml; 12 re-fires."""
    assert aged.fleet.get_scope("g_gone") is None
    assert [r["count"] for r in _open(aged, "g_gone")] == [12]  # what 1.24.0 left open
    _evaluate(aged)
    assert _open(aged, "g_gone") == []
    (closed,) = [
        r for r in alerts.list_alerts(aged.store, include_closed=True)
        if r["scope_id"] == "g_gone" and r["trigger"] == NO_SUCCESS
    ]  # fmt: skip
    assert closed["state"] == "closed" and closed["ack_reason"] == "scope not in fleet"


def test_t4_quiet_time_alone_does_not_fire_until_the_waiting_row_is_n_hours_old(
    aged: AgedStore,
) -> None:
    """A scope quiet for 120 days with ONE real row created a minute ago: no alert until THAT row
    has waited ``alert_no_success_hours`` (24); the clock is the row's, not the last success's."""
    from tests.lost_directive_world import contributor  # noqa: PLC0415

    c = aged.store.append_contribution(
        scope_id="g_quiet", content="a fresh note", proposed_classification="context",
        subject=None, supersedes=None, contributor=contributor("g_quiet"),
    )  # fmt: skip
    stamp = (PINNED - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")
    with aged.store._conn:  # noqa: SLF001
        aged.store._conn.execute(  # noqa: SLF001
            "UPDATE contributions SET created_at = ? WHERE id = ?", (stamp, c.id)
        )
    assert memory_settings.REGISTRY["alert_no_success_hours"].default == 24
    _evaluate(aged)
    assert _open(aged, "g_quiet") == []  # the row is a minute old
    _evaluate(aged, hours=23)
    assert _open(aged, "g_quiet") == []  # 23 hours
    _evaluate(aged, hours=25)
    (alert,) = _open(aged, "g_quiet")
    assert alert["detail"]["waiting"] == 1


# -- T8: a GUARD (expected to pass on 1.24.0) ---------------------------------------------------


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    world = ArchWorld(tmp_path / "w")
    world.seed()
    world.manager.config_path = _no_condense(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(world.root / "fleet.yaml"))
    from strata.settings import get_settings  # noqa: PLC0415

    get_settings.cache_clear()
    yield world
    alerts.wait_for_commands()
    world.close()
    get_settings.cache_clear()


def _truncated_twice(w: ArchWorld) -> str:
    w.script = [cut(), cut()]
    w.calls.clear()
    kw = w._kw("The deploy calendar moved to Tuesdays.")  # noqa: SLF001
    kw["proposed_classification"] = "context"
    from strata.app import run_contribution  # noqa: PLC0415

    with pytest.raises(JudgeUnavailable) as held:
        run_contribution(**kw)
    assert held.value.error_class == "JudgeOutputTruncated"
    return held.value.contribution_id


def test_t8_guard_truncated_twice_is_recorded_and_the_row_keeps_waiting(w: ArchWorld) -> None:
    from datetime import UTC, datetime  # noqa: PLC0415

    ids = [_truncated_twice(w) for _ in range(3)]
    # 1.24.0 writes ONE judge_output_truncated row per contribution cut off twice (retried=True)
    # and ONE judge_retry_higher_limit row (succeeded=False); the spec's "2 events" is one call each
    events = w.rs.list_metric_events(kind="judge_output_truncated")
    assert len(events) == 3 and all(e["detail"]["retried"] for e in events)
    retries = w.rs.list_metric_events(kind="judge_retry_higher_limit")
    assert len(retries) == 3 and not any(r["detail"]["succeeded"] for r in retries)
    outcomes = [
        r["detail"] for r in w.rs.list_metric_events(kind="judgment_outcome")
        if r["detail"]["outcome"] == "failed"
    ]  # fmt: skip
    assert [o["error_class"] for o in outcomes] == ["JudgeOutputTruncated"] * 3
    assert {r["id"] for r in health.waiting_contributions(w.rs, scope_id=w.scope_id)} >= set(ids)
    assert set(ids) <= {r["id"] for r in judge_queue(w.rs._conn, w.scope_id)}  # noqa: SLF001
    (alert,) = open_alerts(w, "failures_in_row", own=True)  # the threshold is 3
    assert alert["detail"]["failures"] == 3
    alerts.evaluate_time_triggers(w.rs, now=datetime.now(UTC) + timedelta(hours=25))
    (waiting,) = open_alerts(w, NO_SUCCESS, own=True)
    assert waiting["detail"]["waiting"] >= 3  # no_success_hours counts the truncated rows
