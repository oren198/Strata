"""A push command found from the working directory runs only for that project's own store."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from strata import alerts
from tests.v124_s6_support import ArchWorld, _no_condense, hook_command, write_config

pytestmark = pytest.mark.usefixtures("relation_stub")


@pytest.fixture
def w(tmp_path: Path):  # noqa: ANN201
    world = ArchWorld(tmp_path / "w")
    world.seed()
    world.manager.config_path = _no_condense(tmp_path)
    yield world
    alerts.wait_for_commands()
    world.close()


def _store(w: ArchWorld) -> Path:
    (db,) = [Path(row[2]) for row in w.rs._conn.execute("PRAGMA database_list") if row[1] == "main"]
    return db


def _project(root: Path, db: Path, tmp_path: Path) -> Path:
    command, log = hook_command(tmp_path / "hook")
    write_config(
        root,
        f'db = "{db.as_posix()}"\nfleet_yaml = "fleet.yaml"\nsummaries_dir = "summaries"\n'
        f"[alerts]\n{command}",
    )
    return log


def _runs(log: Path) -> list[dict]:
    alerts.wait_for_commands()
    return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []


def test_the_projects_own_store_runs_the_push(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = _project(tmp_path / "proj", _store(w), tmp_path)
    monkeypatch.chdir(tmp_path / "proj")
    alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3})
    assert len(_runs(log)) == 1


def test_another_store_never_runs_this_projects_push(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    log = _project(tmp_path / "proj", tmp_path / "real" / "strata.db", tmp_path)
    monkeypatch.chdir(tmp_path / "proj")
    with caplog.at_level(logging.WARNING, logger="strata.alerts"):
        alert = alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3})
    assert alert is not None  # the alert itself is still recorded in its own store
    assert _runs(log) == []
    assert "not run" in caplog.text


def test_an_explicit_config_is_the_callers_choice(w: ArchWorld, tmp_path: Path) -> None:
    command, log = hook_command(tmp_path / "hook")
    cfg = write_config(tmp_path / "cfg", f"[alerts]\n{command}")
    alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3}, config_path=cfg)
    assert len(_runs(log)) == 1


def test_a_store_named_in_the_environment_still_pushes_for_its_project(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A store variable in the environment doesn't matter: the project config wins over it (ADR
    0005), so an engine started here writes to the config's store, and that store's alerts push.
    (A config without storage fields already stops the engine in 1.26: `missing_field`.)"""
    log = _project(tmp_path / "proj", _store(w), tmp_path)
    monkeypatch.setenv("STRATA_DB_PATH", str(tmp_path / "elsewhere.db"))
    monkeypatch.chdir(tmp_path / "proj")
    alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3})
    assert len(_runs(log)) == 1


def test_a_trigger_for_another_store_never_runs_this_projects_push(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through a real trigger, which resolves the working directory's config and passes it on."""
    from datetime import UTC, datetime, timedelta

    from tests.v124_s6_support import fail_once

    log = _project(tmp_path / "proj", tmp_path / "real" / "strata.db", tmp_path)
    monkeypatch.chdir(tmp_path / "proj")
    fail_once(w)
    alerts.on_engine_event(w.rs, now=datetime.now(UTC) + timedelta(hours=25))
    assert alerts.list_alerts(w.rs)  # the alerts are still raised in their own store
    assert _runs(log) == []


def test_a_trigger_for_the_projects_own_store_runs_its_push(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime, timedelta

    from tests.v124_s6_support import fail_once

    log = _project(tmp_path / "proj", _store(w), tmp_path)
    monkeypatch.chdir(tmp_path / "proj")
    fail_once(w)
    alerts.on_engine_event(w.rs, now=datetime.now(UTC) + timedelta(hours=25))
    assert _runs(log)


def test_an_unreadable_project_config_never_fails_the_alert(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = write_config(tmp_path / "proj", "")
    cfg.write_bytes(b'db = "\xff\xfe"\n')  # not UTF-8
    monkeypatch.chdir(tmp_path / "proj")
    alert = alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3})
    assert alert is not None


@pytest.mark.parametrize("error", [OSError, RuntimeError])
def test_a_working_folder_that_cannot_be_found_never_fails_the_alert(
    w: ArchWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    def gone() -> Path:
        raise error("the working directory is gone")

    monkeypatch.setattr(alerts._settings, "project_config_path", gone)
    command, log = hook_command(tmp_path / "hook")
    explicit = write_config(tmp_path / "other", f"[alerts]\n{command}")
    assert alerts.raise_alert(w.rs, "g_a", "failures_in_row", {"failures": 3}) is not None
    # An explicit config is still the caller's choice, as in 1.26.
    assert alerts._push_cfg(explicit, str(_store(w))) == explicit


@pytest.mark.parametrize("error", [OSError, RuntimeError])
def test_a_trigger_never_raises_when_the_working_folder_is_gone(
    w: ArchWorld, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    def gone() -> Path:
        raise error("the working directory is gone")

    monkeypatch.setattr(alerts._settings, "project_config_path", gone)
    alerts.on_outcomes(w.rs, "g_a")
    alerts.on_hold(w.rs, "g_a", {"rule": "x"})
    alerts.on_context(w.rs, "g_a", over=True)
    alerts.on_partial(w.rs, "g_a")
