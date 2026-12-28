"""#319: turning the review pass on or off records the operator's act from every door, so enabling
starts no catch-up pass. Fake spawn; no judge is called."""

# ruff: noqa: F811 (pytest fixtures imported from another test file)
from __future__ import annotations

import sqlite3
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


def _break(project: Path, how: str) -> None:
    """Make the store unopenable: a file that is no database, or a directory in its place."""
    db = project.parent / "strata.db"
    for path in (db, db.with_name("strata.db-wal"), db.with_name("strata.db-shm")):
        path.unlink(missing_ok=True)
    if how == "garbage":
        db.write_bytes(b"not a database " * 300)
    else:
        db.mkdir()


@pytest.mark.parametrize("how", ["garbage", "directory"])
def test_config_writes_the_switch_and_warns_when_the_store_cannot_be_opened(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    how: str,
) -> None:
    assert main(["config", "set", KEY, "true"]) == 0
    opened = capsys.readouterr()
    assert opened.err == ""
    assert main(["config", "set", KEY, "false"]) == 0
    capsys.readouterr()
    _break(project, how)

    assert main(["config", "set", KEY, "true"]) == 0
    broken = capsys.readouterr()

    assert broken.out == opened.out  # what 1.26 prints, and nothing more
    assert broken.err.startswith("Warning: the setting was saved, but")
    assert "could not be recorded" in broken.err and "catch-up" in broken.err
    assert len(broken.err.strip().splitlines()) == 1
    assert rp.switch_is_on(project)

    assert main(["config", "unset", KEY]) == 0
    unset = capsys.readouterr()
    assert "could not be recorded" in unset.err and "catch-up" not in unset.err
    assert not rp.switch_is_on(project)

    assert main(["config", "unset", KEY]) == 0  # nothing changes: nothing to warn of
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("how", ["garbage", "directory"])
def test_the_console_saves_the_switch_and_says_it_was_not_recorded(project: Path, how: str) -> None:
    with _client(project) as client:
        _break(project, how)
        one = client.post("/settings", json={"action": "set", "key": KEY, "value": "true"})
        assert one.status_code == 200 and one.json()["recorded"] is False, one.text
        assert rp.switch_is_on(project)
        two = client.post("/review-pass/settings", json={"enabled": False, "every": 7})
        assert two.status_code == 200 and two.json() == {"recorded": False}, two.text
        assert not rp.switch_is_on(project) and "every = 7" in project.read_text()


def test_an_act_that_cannot_be_written_does_not_refuse_the_setting(
    project: Path,
    store: RecordStore,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def locked(*_args: object) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(rp, "record_act", locked)

    assert main(["config", "set", KEY, "true"]) == 0
    warned = capsys.readouterr().err
    assert "(OperationalError)" in warned and "locked" not in warned
    with _client(project) as client:
        answer = client.post("/review-pass/settings", json={"enabled": False})
        assert answer.status_code == 200, answer.text
        assert (answer.json()["recorded"], answer.json()["enabled"]) == (False, False)
    assert _acts(store) == []


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (
            (2, "No such file or directory", "/home/x/{secret}/strata.db"),
            "(FileNotFoundError: No such file or directory)",
        ),
        ((2, "failure at /home/x/{secret}"), "(FileNotFoundError: No such file or directory)"),
        (("failure at /home/x/{secret}",), "(FileNotFoundError)"),
    ],
    ids=["filename", "strerror", "message"],
)
def test_the_warning_and_the_answers_name_no_path(
    args: tuple,
    said: str,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "sk-live-9f3c2a71d0"

    def missing(*_args: object) -> None:
        raise FileNotFoundError(
            *(a.format(secret=secret) if isinstance(a, str) else a for a in args)
        )

    with _client(project) as client:
        monkeypatch.setattr(rp, "record_act", missing)
        one = client.post("/settings", json={"action": "set", "key": KEY, "value": "true"})
        two = client.post("/review-pass/settings", json={"enabled": False})
    assert one.json()["recorded"] is False and two.json()["recorded"] is False
    assert secret not in one.text + two.text + caplog.text

    assert main(["config", "set", KEY, "true"]) == 0
    at_act = capsys.readouterr()
    monkeypatch.setattr("strata.migrator.run_migrations", missing)  # the store does not open
    assert main(["config", "unset", KEY]) == 0
    at_open = capsys.readouterr()

    for printed in (at_act, at_open):
        assert said in printed.err
        assert secret not in printed.out + printed.err and "/home/x" not in printed.err
