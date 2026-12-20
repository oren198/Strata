"""1.24.1 S2: ``record_store.judge_queue`` is the one answer to "is it waiting for a judge?", and
the fleet is consulted fail-safe. New in S2 (the S1 tests are red-on-1.24.0 evidence)."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from strata import alerts, health
from strata.record_store import judge_queue
from tests.fixtures.aged_store import PINNED, AgedStore, build_aged_store


@pytest.fixture
def aged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    a = build_aged_store(tmp_path / "aged")
    a.env(monkeypatch)
    yield a
    a.close()


def _ids(rows) -> set[str]:  # noqa: ANN001
    return {r["id"] for r in rows}


def test_the_judge_queue_is_real_unjudged_rows_only(aged: AgedStore) -> None:
    conn = aged.store._conn  # noqa: SLF001
    live = _ids(judge_queue(conn, "g_live"))
    assert live == {aged.ids["new"], aged.ids["old"], aged.ids["never"]}
    assert judge_queue(conn, "g_quiet") == [] and judge_queue(conn, "g_idle") == []
    everything = _ids(judge_queue(conn))
    assert _ids(judge_queue(conn, scope_ids={"g_live"})) == live
    assert set(aged.ids["gone"]) <= everything  # no fleet given: nothing is filtered
    assert not (set(aged.ids["engine_notes"]) | set(aged.ids["idle_refresh"])) & everything


def test_the_alert_takes_a_fleet_argument_for_a_caller_that_holds_one(aged: AgedStore) -> None:
    alerts.evaluate_time_triggers(aged.store, now=PINNED, fleet=aged.fleet)
    rows = alerts.list_alerts(aged.store)
    assert [(r["scope_id"], r["detail"]["waiting"]) for r in rows] == [("g_live", 3)]
    (alert,) = rows
    assert alert["detail"]["hours"] >= 24 * 150  # the oldest row's age, not the last success's
    assert "oldest of 3" in alert["text"] if "text" in alert else True


def test_when_the_fleet_cannot_be_loaded_nothing_is_skipped_or_closed_for_it(
    aged: AgedStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail-safe: no "scope not in fleet" decision without a fleet. g_gone's rows still count and
    its open alert stays open; the manager-refresh and engine-note rows are still not counted."""
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(aged.root / "missing.yaml"))
    assert health.fleet_scope_ids() is None
    alerts.evaluate_time_triggers(aged.store, now=PINNED)
    by_scope = {r["scope_id"]: r for r in alerts.list_alerts(aged.store)}
    assert set(by_scope) == {"g_live", "g_gone"}
    assert by_scope["g_gone"]["count"] >= 12 and by_scope["g_gone"]["state"] == "open"


def test_a_fleet_that_raises_while_loading_is_the_same_as_no_fleet() -> None:
    with patch("strata.fleet_config.FleetConfig.load", side_effect=ValueError("bad yaml")):
        assert health.fleet_scope_ids() is None


def test_the_oldest_row_sets_the_hours_not_the_newest(aged: AgedStore) -> None:
    alerts.evaluate_time_triggers(aged.store, now=PINNED + timedelta(hours=1), fleet=aged.fleet)
    (alert,) = alerts.list_alerts(aged.store)
    assert (
        alert["detail"]["oldest_at"]
        == aged.store._conn.execute(  # noqa: SLF001
            "SELECT created_at FROM contributions WHERE id = ?", (aged.ids["never"],)
        ).fetchone()[0]
    )


def test_a_stale_cached_settings_fleet_does_not_hide_a_scope_that_is_in_the_current_fleet(
    aged: AgedStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A long-lived process cached get_settings() when fleet.yaml named other scopes. The fleet is
    resolved fresh, so g_live (in the CURRENT fleet) still fires and nothing is closed as 'not in
    fleet'."""
    import yaml  # noqa: PLC0415

    from strata.settings import get_settings  # noqa: PLC0415

    other = tmp_path / "other.yaml"
    other.write_text(
        yaml.dump(
            {
                "strata": [{"id": "L0", "name": "x", "ordinal": 0}],
                "scopes": [{"id": "g_elsewhere", "name": "E", "stratum_id": "L0"}],
                "edges": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(other))
    get_settings.cache_clear()
    get_settings()  # cached, naming the other fleet
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(aged.fleet_path))  # the cache is NOT cleared
    assert health.fleet_scope_ids() == {"g_live", "g_quiet", "g_idle", "g_full"}
    alerts.evaluate_time_triggers(aged.store, now=PINNED)
    assert [r["scope_id"] for r in alerts.list_alerts(aged.store)] == ["g_live"]
