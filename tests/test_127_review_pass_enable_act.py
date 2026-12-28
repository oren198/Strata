"""#319: turning the review pass on or off records the operator's act from every door, so enabling
starts no catch-up pass. Fake spawn; no judge is called."""

# ruff: noqa: F811 (pytest fixtures imported from another test file)
from __future__ import annotations

from pathlib import Path

import pytest

from strata import review_pass as rp
from strata.__main__ import main
from strata.migrator import run_migrations
from strata.record_store import RecordStore
from tests.test_126_settings_engine import _client, project  # noqa: F401
from tests.test_1241_review_pass import _judgments

KEY = "[review_pass] enabled"


@pytest.fixture
def store(project: Path):  # noqa: ANN201, F811
    db = project.parent / "strata.db"
    run_migrations(str(db))
    opened = RecordStore(str(db))
    yield opened
    opened.close()


def _acts(store: RecordStore) -> list[str]:
    rows = store._conn.execute("SELECT action FROM review_pass_acts ORDER BY rowid")  # noqa: SLF001
    return [r[0] for r in rows]


def _turn(project: Path, how: str, on: bool) -> None:
    value = "true" if on else "false"
    if how == "console":
        with _client(project) as client:
            answer = client.post("/settings", json={"action": "set", "key": KEY, "value": value})
            assert answer.status_code == 200, answer.text
    elif how == "config set":
        assert main(["config", "set", KEY, value]) == 0
    else:
        assert main(["review-pass", "enable" if on else "disable"]) == 0


@pytest.mark.parametrize("how", ["console", "config set", "review-pass"])
def test_enabling_records_the_act_and_the_next_judgment_starts_no_catch_up(
    project: Path,
    store: RecordStore,
    monkeypatch: pytest.MonkeyPatch,
    how: str,
) -> None:
    started: list[str] = []
    monkeypatch.setattr(rp, "spawn_detached", lambda pass_id, **_kw: started.append(pass_id))
    _judgments(store, 250, "datetime('now', '-3 days')")

    _turn(project, how, on=True)
    _judgments(store, 1, "datetime('now', '+1 minute')")
    rp.maybe_trigger(store, config_path=project)

    assert started == []
    assert store._conn.execute("SELECT COUNT(*) FROM review_passes").fetchone()[0] == 0  # noqa: SLF001
    assert _acts(store) == ["enable"]

    _turn(project, how, on=False)
    assert _acts(store) == ["enable", "disable"]


def test_unset_records_a_disable_only_when_the_pass_was_on(
    project: Path,
    store: RecordStore,
) -> None:
    assert main(["config", "unset", KEY]) == 0  # it was off: nothing changes
    assert _acts(store) == []

    assert main(["config", "set", KEY, "true"]) == 0
    with _client(project) as client:
        answer = client.post("/settings", json={"action": "unset", "key": KEY})
        assert answer.status_code == 200, answer.text
    assert _acts(store) == ["enable", "disable"]

    assert main(["config", "set", KEY, "true"]) == 0
    assert main(["config", "unset", KEY]) == 0
    assert _acts(store) == ["enable", "disable", "enable", "disable"]


def test_another_setting_and_a_refused_write_record_no_act(
    project: Path,
    store: RecordStore,
) -> None:
    assert main(["config", "set", "[review_pass] every", "7"]) == 0
    assert main(["config", "set", KEY, "maybe"]) != 0
    with _client(project) as client:
        answer = client.post("/settings", json={"action": "set", "key": KEY, "value": "maybe"})
        assert answer.status_code == 400, answer.text
    assert _acts(store) == []


def test_setting_it_on_while_it_is_on_records_nothing_and_keeps_a_due_pass(
    project: Path,
    store: RecordStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[str] = []
    monkeypatch.setattr(rp, "spawn_detached", lambda pass_id, **_kw: started.append(pass_id))
    assert main(["config", "set", KEY, "true"]) == 0
    _judgments(store, 100, "datetime('now', '+1 minute')")  # a pass is due

    assert main(["config", "set", KEY, "true"]) == 0
    with _client(project) as client:
        answer = client.post("/settings", json={"action": "set", "key": KEY, "value": "true"})
        assert answer.status_code == 200, answer.text
    assert _acts(store) == ["enable"]

    rp.maybe_trigger(store, config_path=project)
    assert len(started) == 1
