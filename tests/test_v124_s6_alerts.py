"""1.24.0 slice 5a (ADR 0020 D10): the alert triggers. One OPEN alert per (scope, trigger);
repeats update the count; an alert closes when its condition clears or is acknowledged with a
reason. Real engine paths where the row is written; thresholds are documented settings."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from strata import alerts, judge_usage, memory_settings
from tests.test_v124_2a_truncation import cut
from tests.v124_s6_support import (
    ArchWorld,
    _answer,
    _no_condense,
    _run,
    _set_context,
    fail_once,
    open_alerts,
    text,
    use_config,
)

pytestmark = pytest.mark.usefixtures("relation_stub")


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    world = ArchWorld(tmp_path / "w")
    world.seed()
    world.manager.config_path = _no_condense(tmp_path)
    monkeypatch.chdir(tmp_path)  # no project config: every setting at its default
    yield world
    alerts.wait_for_commands()
    world.close()


def _metric(w: ArchWorld, kind: str, **detail: object) -> None:
    from strata.metrics import MetricEvent

    w.rs.record_metric_events(
        [MetricEvent(kind, scope_id=w.scope_id, detail=dict(detail))], retention_days=3650
    )


# -- the settings --------------------------------------------------------------------------------

SETTINGS = [
    ("alert_failures_in_row", 3, "int", 0),
    ("alert_no_success_hours", 24, "int", 0),
    ("alert_context_loss_hold", True, "bool", "yes"),
    ("alert_over_budget_after_reask", 3, "int", 0),
    ("alert_daily_token_cap", True, "bool", "yes"),
    ("alert_condense_partial_streak", 3, "int", 0),
    ("alert_banner_scopes", [], "strlist", "g_a"),
    ("alert_command", [], "strlist", "touch /tmp/x"),
    ("alert_command_timeout_s", 10, "int", 0),
    ("alert_eval_min_interval_s", 600, "int", -1),
]


@pytest.mark.parametrize(("name", "default", "kind", "bad"), SETTINGS)
def test_each_alert_setting_is_registered_with_its_default(name, default, kind, bad) -> None:  # noqa: ANN001
    spec = memory_settings.REGISTRY[name]
    assert (spec.section, spec.default, spec.kind) == ("alerts", default, kind)


@pytest.mark.parametrize(("name", "default", "kind", "bad"), SETTINGS)
def test_an_invalid_alert_setting_falls_back_to_its_default(  # noqa: ANN001
    tmp_path: Path, name, default, kind, bad
) -> None:
    value = json.dumps(bad)
    cfg = tmp_path / f"{name}.toml"
    cfg.write_text(f"[alerts]\n{name} = {value}\n", encoding="utf-8")
    assert memory_settings.read(cfg, memory_settings.REGISTRY[name]) == default


# -- failures in a row ---------------------------------------------------------------------------


def test_failures_in_a_row_fires_at_n_and_not_at_n_minus_one(w: ArchWorld) -> None:
    fail_once(w)
    fail_once(w)
    assert open_alerts(w, "failures_in_row") == []  # 2 of 3
    fail_once(w)
    (alert,) = open_alerts(w, "failures_in_row")
    assert (alert["scope_id"], alert["count"], alert["state"]) == (w.scope_id, 1, "open")
    assert alert["first_seen"] and alert["detail"]["failures"] == 3


def test_the_threshold_is_a_setting(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_config(monkeypatch, tmp_path / "cfg", "[alerts]\nalert_failures_in_row = 2\n")
    fail_once(w)
    assert open_alerts(w, "failures_in_row") == []
    fail_once(w)
    assert len(open_alerts(w, "failures_in_row")) == 1


def test_repeats_update_the_count_and_never_stack(w: ArchWorld) -> None:
    for _ in range(3):
        fail_once(w)
    (first,) = open_alerts(w, "failures_in_row")
    fail_once(w)
    fail_once(w)
    (again,) = open_alerts(w, "failures_in_row")
    assert again["id"] == first["id"] and again["count"] == 3
    assert again["last_seen"] >= first["last_seen"] and again["first_seen"] == first["first_seen"]


def test_it_closes_when_a_verdict_clears_the_condition(w: ArchWorld) -> None:
    for _ in range(3):
        fail_once(w)
    (alert,) = open_alerts(w, "failures_in_row")
    _run(w, [_answer(None)])  # a verdict
    assert open_alerts(w, "failures_in_row") == []
    (closed,) = [a for a in alerts.list_alerts(w.rs, include_closed=True) if a["id"] == alert["id"]]
    assert closed["state"] == "closed" and closed["closed_at"]


# -- context loss hold ---------------------------------------------------------------------------


def _hold(w: ArchWorld) -> None:
    from strata.app import JudgeUnavailable

    _set_context(w, text(1741))
    with pytest.raises(JudgeUnavailable):
        _run(w, [cut(), _answer(text(33, "n"))])


def test_a_context_loss_hold_fires_an_alert(w: ArchWorld) -> None:  # acceptance
    _hold(w)
    (alert,) = open_alerts(w, "context_loss_hold")
    assert alert["scope_id"] == w.scope_id and alert["detail"]["rule"] == "A"


def test_a_second_hold_updates_the_same_alert(w: ArchWorld) -> None:
    _hold(w)
    _hold(w)
    (alert,) = open_alerts(w, "context_loss_hold")
    assert alert["count"] == 2


def test_the_hold_alert_closes_on_a_verdict(w: ArchWorld) -> None:
    _hold(w)
    _set_context(w, text(50))
    _run(w, [_answer(None)])
    assert open_alerts(w, "context_loss_hold") == []


def test_the_hold_alert_can_be_switched_off(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_config(monkeypatch, tmp_path / "cfg", "[alerts]\nalert_context_loss_hold = false\n")
    _hold(w)
    assert open_alerts(w, "context_loss_hold") == []


def test_a_notice_hold_is_a_context_loss_hold_too(w: ArchWorld) -> None:
    alerts.on_hold(w.rs, w.scope_id, {"rule": "notice", "source": "condense"})
    (alert,) = open_alerts(w, "context_loss_hold")
    assert alert["detail"]["rule"] == "notice"


# -- over budget after re-ask, partial condense streak -------------------------------------------


def _size(w: ArchWorld, over: bool) -> None:
    _metric(w, "context_size", words=700 if over else 300, budget=500, over=over)


def test_over_budget_after_reask_fires_at_n(w: ArchWorld) -> None:
    for _ in range(2):
        _size(w, True)
        alerts.on_context(w.rs, w.scope_id, over=True)
    assert open_alerts(w, "over_budget_after_reask") == []
    _size(w, True)
    alerts.on_context(w.rs, w.scope_id, over=True)
    (alert,) = open_alerts(w, "over_budget_after_reask")
    assert alert["scope_id"] == w.scope_id and alert["detail"]["streak"] == 3


def test_over_budget_closes_when_the_context_fits(w: ArchWorld) -> None:
    for _ in range(3):
        _size(w, True)
        alerts.on_context(w.rs, w.scope_id, over=True)
    _size(w, False)
    alerts.on_context(w.rs, w.scope_id, over=False)
    assert open_alerts(w, "over_budget_after_reask") == []


def _partial(w: ArchWorld) -> None:
    _metric(w, "context_shrink", old_words=900, new_words=600, source="condense", partial=True)
    _metric(w, "condense_partial", old_words=900, new_words=600, budget=500)


def test_a_partial_condense_streak_fires_at_n(w: ArchWorld) -> None:
    _size(w, True)
    for _ in range(2):
        _partial(w)
        alerts.on_partial(w.rs, w.scope_id)
    assert open_alerts(w, "condense_partial_streak") == []
    _partial(w)
    alerts.on_partial(w.rs, w.scope_id)
    (alert,) = open_alerts(w, "condense_partial_streak")
    assert alert["detail"]["streak"] == 3


def test_the_partial_alert_closes_when_the_context_fits(w: ArchWorld) -> None:
    _size(w, True)
    for _ in range(3):
        _partial(w)
        alerts.on_partial(w.rs, w.scope_id)
    _size(w, False)
    alerts.on_context(w.rs, w.scope_id, over=False)
    assert open_alerts(w, "condense_partial_streak") == []


# -- the daily token cap: fleet-wide -------------------------------------------------------------


def test_a_daily_cap_hit_fires_one_fleet_wide_alert(w: ArchWorld) -> None:  # acceptance
    request = {"metadata": {"scope_id": w.scope_id}}
    judge_usage._record_cap_reached(w.db, request, 1200, 1000)  # noqa: SLF001
    judge_usage._record_cap_reached(w.db, request, 1300, 1000)  # noqa: SLF001
    (alert,) = open_alerts(w, "daily_token_cap")
    assert alert["scope_id"] is None and alert["count"] == 2
    assert alert["detail"]["cap"] == 1000


def test_the_cap_alert_can_be_switched_off(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_config(monkeypatch, tmp_path / "cfg", "[alerts]\nalert_daily_token_cap = false\n")
    judge_usage._record_cap_reached(w.db, None, 1200, 1000)  # noqa: SLF001
    assert open_alerts(w, "daily_token_cap") == []


def test_the_cap_alert_closes_on_the_next_day(w: ArchWorld) -> None:
    judge_usage._record_cap_reached(w.db, None, 1200, 1000)  # noqa: SLF001
    alerts.evaluate_time_triggers(w.rs, now=datetime.now(UTC) + timedelta(days=1, hours=1))
    assert open_alerts(w, "daily_token_cap") == []


# -- no success while contributions wait: evaluated at READ time ---------------------------------


def _later(hours: float) -> datetime:
    return datetime.now(UTC) + timedelta(hours=hours)


def test_no_success_fires_at_n_hours_only_while_something_waits(w: ArchWorld) -> None:
    alerts.evaluate_time_triggers(w.rs, now=_later(30))
    assert open_alerts(w, "no_success_hours", own=True) == []  # a success 30h ago, nothing waiting
    fail_once(w)  # one waiting contribution
    alerts.evaluate_time_triggers(w.rs, now=_later(23))
    assert open_alerts(w, "no_success_hours", own=True) == []  # 23 of 24 hours
    alerts.evaluate_time_triggers(w.rs, now=_later(25))
    (alert,) = open_alerts(w, "no_success_hours", own=True)
    assert alert["scope_id"] == w.scope_id and alert["detail"]["waiting"] == 1


def test_the_hours_are_a_setting(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_config(monkeypatch, tmp_path / "cfg", "[alerts]\nalert_no_success_hours = 1\n")
    fail_once(w)
    alerts.evaluate_time_triggers(w.rs, now=_later(2))
    assert len(open_alerts(w, "no_success_hours", own=True)) == 1


def test_it_closes_when_a_verdict_lands(w: ArchWorld) -> None:
    fail_once(w)
    alerts.evaluate_time_triggers(w.rs, now=_later(25))
    _run(w, [_answer(None)])  # a verdict
    alerts.evaluate_time_triggers(w.rs, now=_later(1))  # a day's worth of hours is not up
    assert open_alerts(w, "no_success_hours", own=True) == []


# -- engine events evaluate the time triggers, rate-limited --------------------------------------


def test_an_event_after_the_interval_evaluates_and_one_inside_it_does_not(w: ArchWorld) -> None:
    fail_once(w)
    t0 = _later(25)
    alerts.on_engine_event(w.rs, now=t0)
    (alert,) = open_alerts(w, "no_success_hours", own=True)
    alerts.ack(w.rs, alert["id"], reason="seen")
    alerts.on_engine_event(w.rs, now=t0 + timedelta(seconds=60))  # inside the 600 s interval
    assert open_alerts(w, "no_success_hours", own=True) == []
    alerts.on_engine_event(w.rs, now=t0 + timedelta(seconds=601))  # after it
    assert len(open_alerts(w, "no_success_hours", own=True)) == 1


def test_the_last_evaluation_time_is_stored(w: ArchWorld) -> None:
    t0 = _later(1)
    alerts.on_engine_event(w.rs, now=t0)
    (row,) = w.rs._conn.execute("SELECT last_eval_at FROM alert_eval_state").fetchall()  # noqa: SLF001
    assert row["last_eval_at"].startswith(t0.strftime("%Y-%m-%d %H:%M"))


def test_the_interval_is_a_setting(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_config(monkeypatch, tmp_path / "cfg", "[alerts]\nalert_eval_min_interval_s = 0\n")
    fail_once(w)
    t0 = _later(25)
    alerts.on_engine_event(w.rs, now=t0)
    (alert,) = open_alerts(w, "no_success_hours", own=True)
    alerts.ack(w.rs, alert["id"], reason="seen")
    alerts.on_engine_event(w.rs, now=t0 + timedelta(seconds=1))  # no interval: evaluates
    assert len(open_alerts(w, "no_success_hours", own=True)) == 1


def test_an_evaluation_error_is_swallowed_and_logged(
    w: ArchWorld, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("the aggregate query failed")

    monkeypatch.setattr(alerts, "evaluate_time_triggers", boom)
    with caplog.at_level(logging.WARNING):
        alerts.on_engine_event(w.rs, now=_later(1))  # does not raise
    assert "alert" in caplog.text.lower() and "aggregate query failed" in caplog.text


@pytest.mark.parametrize("event", ["judgment attempt", "contribution"])
def test_the_engine_paths_call_the_event_hook(
    w: ArchWorld, monkeypatch: pytest.MonkeyPatch, event: str
) -> None:
    seen: list[object] = []
    monkeypatch.setattr(alerts, "on_engine_event", lambda rs, **_k: seen.append(rs))
    if event == "contribution":
        _run(w, [_answer(None)])
    else:
        fail_once(w)
    assert seen, f"{event} never called alerts.on_engine_event"


def test_an_event_through_the_engine_opens_the_alert(
    w: ArchWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_once(w)
    monkeypatch.setattr(alerts, "_now", lambda: _later(25))
    fail_once(w)  # an engine event 25 h on
    assert len(open_alerts(w, "no_success_hours", own=True)) == 1


# -- ack ----------------------------------------------------------------------------------------


def test_ack_closes_with_a_reason(w: ArchWorld) -> None:
    for _ in range(3):
        fail_once(w)
    (alert,) = open_alerts(w)
    done = alerts.ack(w.rs, alert["id"], reason="known, the vendor is down")
    assert done["state"] == "acked" and done["ack_reason"] == "known, the vendor is down"
    assert open_alerts(w) == []
    (again,) = alerts.list_alerts(w.rs, include_closed=True)
    assert again["state"] == "acked" and again["closed_at"]


def test_ack_needs_a_reason_and_an_open_alert(w: ArchWorld) -> None:
    for _ in range(3):
        fail_once(w)
    (alert,) = open_alerts(w)
    with pytest.raises(ValueError, match="reason"):
        alerts.ack(w.rs, alert["id"], reason="  ")
    alerts.ack(w.rs, alert["id"], reason="ok")
    with pytest.raises(ValueError, match="not open"):
        alerts.ack(w.rs, alert["id"], reason="again")
    with pytest.raises(ValueError, match="no such alert"):
        alerts.ack(w.rs, "al_missing", reason="x")


def test_list_is_newest_first_and_all_includes_closed(w: ArchWorld) -> None:
    alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3})
    alerts.raise_alert(w.rs, "g_b", "context_loss_hold", {"rule": "A"})
    first, second = alerts.list_alerts(w.rs)
    assert (first["scope_id"], second["scope_id"]) == ("g_b", "g_a")
    alerts.ack(w.rs, first["id"], reason="seen")
    assert [a["scope_id"] for a in alerts.list_alerts(w.rs)] == ["g_a"]
    assert len(alerts.list_alerts(w.rs, include_closed=True)) == 2


# -- the operator's read: the CLI ----------------------------------------------------------------


def _cli_env(w: ArchWorld, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from strata.settings import get_settings

    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(w.root / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", w.db)
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(w.root / "summaries"))
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()


def test_the_cli_lists_json_and_text_newest_first(
    w: ArchWorld,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from strata.__main__ import main

    alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3})
    alerts.raise_alert(w.rs, "g_b", "context_loss_hold", {"rule": "A"})
    _cli_env(w, monkeypatch, tmp_path)
    assert main(["operator", "alerts", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["scope_id"] for r in rows] == ["g_b", "g_a"]
    assert main(["operator", "alerts"]) == 0
    out = capsys.readouterr().out
    assert "context_loss_hold" in out and out.index("g_b") < out.index("g_a")


def test_the_cli_ack_needs_a_reason_and_all_shows_it(
    w: ArchWorld,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from strata.__main__ import main

    alert = alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3})
    _cli_env(w, monkeypatch, tmp_path)
    with pytest.raises(SystemExit):
        main(["operator", "alerts", "ack", alert["id"]])  # --reason is required
    capsys.readouterr()
    assert main(["operator", "alerts", "ack", alert["id"], "--reason", "known"]) == 0
    capsys.readouterr()
    assert main(["operator", "alerts", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert main(["operator", "alerts", "--all", "--json"]) == 0
    (row,) = json.loads(capsys.readouterr().out)
    assert row["state"] == "acked" and row["ack_reason"] == "known"


@pytest.mark.parametrize("command", [["operator", "alerts"], ["digest"]])
def test_operator_reads_evaluate_the_time_triggers(
    w: ArchWorld,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: list[str],
) -> None:
    from strata.__main__ import main

    fail_once(w)
    w.rs._conn.execute(  # noqa: SLF001
        "UPDATE contributions SET created_at = '2020-01-01 00:00:00'"
    )
    w.rs._conn.execute("UPDATE judgments SET created_at = '2020-01-01 00:00:00'")  # noqa: SLF001
    w.rs._conn.commit()  # noqa: SLF001
    _cli_env(w, monkeypatch, tmp_path)
    assert main(command) == 0
    capsys.readouterr()
    assert len(open_alerts(w, "no_success_hours", own=True)) == 1


def test_the_digest_still_lists_a_large_condense_drop(w: ArchWorld) -> None:  # acceptance
    from strata import digest

    _metric(w, "context_shrink", old_words=900, new_words=100, drastic=True, source="condense")
    report = digest.build_digest(w.rs, w.fleet, w.summaries, now=datetime.now(UTC))
    assert [d["new_words"] for d in report["condense_drops"]] == [100]
