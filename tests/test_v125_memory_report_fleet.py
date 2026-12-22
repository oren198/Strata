"""1.25: `metrics.memory_report` filters its per-scope rows by the fleet it is GIVEN.

The report keeps only scopes that are in fleet.yaml (`health.fleet_scope_ids`). When the
caller holds a fleet (`strata stats memory` passes the one it opened), that fleet decides,
not the one the environment would load: here the environment names a fleet with two scopes
and the caller passes a fleet with one, so the report lists that one."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from strata import metrics
from strata.fleet_config import FleetConfig
from strata.migrator import run_migrations
from strata.record_store import ContributorRef, RecordStore


def _fleet(scope_ids: list[str]) -> dict:
    return {
        "strata": [{"id": "L0", "name": "executive", "ordinal": 0}],
        "scopes": [{"id": s, "name": s, "stratum_id": "L0"} for s in scope_ids],
        "edges": [],
    }


@pytest.fixture(autouse=True)
def _clear_settings_cache():  # noqa: ANN202
    from strata.settings import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_memory_report_uses_the_fleet_it_is_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = str(tmp_path / "record.db")
    run_migrations(db_path)
    store = RecordStore(db_path)
    for scope_id in ("g_one", "g_two"):
        store.append_contribution(
            scope_id=scope_id,
            content=f"a note in {scope_id}",
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=ContributorRef(
                scope_id=scope_id, skill=None, session_id="s1", ts="2026-12-20T00:00:00Z"
            ),
        )

    env_fleet = tmp_path / "env-fleet.yaml"  # what the environment would load: both scopes
    env_fleet.write_text(yaml.dump(_fleet(["g_one", "g_two"])), encoding="utf-8")
    given_path = tmp_path / "given-fleet.yaml"  # what the caller holds: one scope
    given_path.write_text(yaml.dump(_fleet(["g_one"])), encoding="utf-8")
    monkeypatch.chdir(tmp_path)  # no .strata/config.toml above: the environment decides
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(env_fleet))

    report = metrics.memory_report(store, since_days=30, fleet=FleetConfig.load(given_path))
    assert sorted(report["scopes"]) == ["g_one"]
    # Without a fleet the report still loads the environment's, as before.
    assert sorted(metrics.memory_report(store, since_days=30)["scopes"]) == ["g_one", "g_two"]
    store.close()
