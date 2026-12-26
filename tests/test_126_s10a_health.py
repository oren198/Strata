"""S10a (#292): a daily health series from rows the engine writes, and the versions seen."""

from __future__ import annotations

import json
import shutil
import sqlite3
import time
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from itertools import count
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import strata
from strata import health_series as hs
from strata.__main__ import main
from strata.app import create_app
from strata.console_guard import protect_console
from strata.migrator import run_migrations
from strata.session_state import SessionState, SessionStateStore, sessions_dir_for
from strata.settings import get_settings
from tests.test_126_s6a_attention import _note
from tests.test_126_s8_actions import _env
from tests.v121_126_support import World

DAY = "2026-12-10"
NEXT = "2026-12-11"
_ids = count()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    w = World(tmp_path)
    _env(monkeypatch, tmp_path, tmp_path / "fleet.yaml", str(tmp_path / "strata.db"),
         str(tmp_path / "summaries"))  # fmt: skip
    monkeypatch.delenv("STRATA_JUDGE_PRICE_TABLE", raising=False)
    monkeypatch.delenv("STRATA_JUDGE_DAILY_TOKEN_CAP", raising=False)
    w.store._conn.execute("DELETE FROM engine_versions")
    w.store._conn.commit()
    yield w
    w.close()
    get_settings.cache_clear()


def _sessions(w: World) -> SessionStateStore:
    return SessionStateStore(sessions_dir_for(w.summaries.summaries_dir))


def _series(w: World, since: str = DAY, until: str = NEXT, scope_id: str | None = None) -> dict:
    return hs.health_series(
        since=since, until=until, scope_id=scope_id, fleet=w.fleet, record_store=w.store,
        session_store=_sessions(w),
    )  # fmt: skip


def _sql(w: World, sql: str, *params: Any) -> None:  # noqa: ANN401
    w.store._conn.execute(sql, params)
    w.store._conn.commit()


def _usage(w: World, at: str, model: str = "m-1", scope: str | None = "g_web") -> None:
    _sql(
        w,
        "INSERT INTO judge_usage (id, created_at, scope_id, call_kind, model, input_tokens, "
        "output_tokens) VALUES (?, ?, ?, 'judgment', ?, 1000000, 500000)",
        f"ju_{next(_ids)}", at, scope, model,
    )  # fmt: skip


def _day(report: dict, day: str) -> dict:
    return next(d for d in report["days"] if d["day"] == day)


def _session(w: World, name: str, at: str, **more: Any) -> None:  # noqa: ANN401
    folder = sessions_dir_for(w.summaries.summaries_dir)
    Path(folder).mkdir(parents=True, exist_ok=True)
    state = SessionState(session_id=name, updated_at=at, **more)
    (Path(folder) / f"{name}.json").write_text(state.model_dump_json(), encoding="utf-8")


def _notes(w: World) -> None:
    at = f"{DAY} 09:00:00"
    for note_id, decision in (("c_yes", "accept_as_context"), ("c_no", "decline"),
                              ("c_held", "accept_as_context"), ("c_rej", "accept_as_context"),
                              ("c_lap", "accept_as_context")):  # fmt: skip
        _note(w, note_id, note_id, decision=decision, at=at)
    for note_id, disposition in (("c_held", "held"), ("c_rej", "rejected"), ("c_lap", "lapsed")):
        _sql(w, "UPDATE judgments SET disposition = ? WHERE contribution_id = ?",
             disposition, note_id)  # fmt: skip
    _note(w, "c_waiting", "w", at=at)
    _note(w, "c_failed", "f", at=at)
    w.store.record_judgment_attempt(
        contribution_id="c_failed", error_class="APIError", outcome="judge_failed"
    )


def test_each_note_is_counted_once_on_the_day_it_was_sent_by_its_state_now(world: World) -> None:
    _notes(world)

    (row,) = _day(_series(world), DAY)["notes"]

    assert row == {
        "scope_id": "g_web", "kind": "directive", "sent": 7, "accepted": 1, "declined": 1,
        "held": 1, "rejected": 1, "lapsed": 1, "judge_failed": 1, "waiting": 1,
    }  # fmt: skip
    states = world.store.list_contribution_states(scope_id="g_web")
    assert row["accepted"] == sum(s.accepted for s in states)
    assert row["waiting"] == sum(s.state == "pending" for s in states)

    _sql(world, "UPDATE judgments SET disposition = 'approved' WHERE contribution_id = 'c_held'")
    (later,) = _day(_series(world), DAY)["notes"]
    assert (later["accepted"], later["held"]) == (2, 0)


def test_removals_are_counted_on_the_day_of_the_drop(world: World) -> None:
    _notes(world)
    _sql(
        world,
        "INSERT INTO directive_drops (id, scope_id, directive_id, summary_version, path, "
        "created_at) VALUES ('d1', 'g_web', 'c_x', 2, 'retire', ?)",
        f"{NEXT} 10:00:00",
    )
    _sql(
        world,
        "INSERT INTO context_line_drops (id, scope_id, line_id, text, rests_on, "
        "dropped_ids, version, removed_by, created_at) VALUES ('l1', 'g_web', 'ln', 't', '[]', "
        "'[]', 2, 'condense', ?)",
        f"{NEXT} 10:00:00",
    )

    rows = _day(_series(world), NEXT)["notes"]

    assert [(r["kind"], r["sent"], r["removed"]) for r in rows] == [
        ("context", 0, 1), ("directive", 0, 1),
    ]  # fmt: skip


def test_a_day_before_a_source_has_rows_leaves_it_out_and_names_it(world: World) -> None:
    _notes(world)
    _usage(world, f"{NEXT} 01:00:00")

    report = _series(world)

    first, second = _day(report, DAY), _day(report, NEXT)
    assert "judge" not in first and "judge_usage" in first["not_kept"]
    assert second["judge"][0]["calls"] == 1 and "judge_usage" not in second.get("not_kept", [])
    assert report["coverage"]["record"] == DAY and report["coverage"]["judge_usage"] == NEXT
    assert report["coverage"]["sessions"] is None and "sessions" not in second
    assert "removed" not in first["notes"][0] and "removals" in first["not_kept"]


def test_judge_rows_are_priced_from_the_table_and_null_without_a_price(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    table = tmp_path / "prices.json"
    table.write_text(json.dumps({"m-1": {"input_per_million": 1, "output_per_million": 2}}))
    _usage(world, f"{DAY} 01:00:00", "m-1", "g_web")
    _usage(world, f"{DAY} 02:00:00", "m-2", None)

    unpriced = _series(world)
    monkeypatch.setenv("STRATA_JUDGE_PRICE_TABLE", str(table))
    monkeypatch.setenv("STRATA_JUDGE_DAILY_TOKEN_CAP", "900")
    priced = _series(world)

    assert [r["cost_usd"] for r in _day(unpriced, DAY)["judge"]] == [None, None]
    assert "No price table" in unpriced["price_note"] and unpriced["token_limit"] is None
    by_scope = {r["scope_id"]: r for r in _day(priced, DAY)["judge"]}
    assert (by_scope["g_web"]["cost_usd"], by_scope[None]["cost_usd"]) == (2.0, None)
    assert by_scope["g_web"] == {
        "scope_id": "g_web", "call_kind": "judgment", "calls": 1, "input_tokens": 1000000,
        "output_tokens": 500000, "cost_usd": 2.0,
    }  # fmt: skip
    assert priced["token_limit"] == 900


def test_each_session_is_counted_once_by_its_outcome(world: World) -> None:
    _note(world, "c_mine", "m", session="s_wrote", at=f"{DAY} 09:00:00")
    read = {"g_api": {"count": 3, "last_read_at": f"{DAY}T10:00:00+00:00"}}
    _session(world, "s_wrote", f"{DAY}T10:00:00+00:00", submitted=1, reads_by_scope=read)
    _session(world, "s_closed", f"{DAY}T11:00:00+00:00", declines=1, reads_by_scope=read)
    _session(world, "s_silent", f"{DAY}T12:00:00+00:00")

    rows = _day(_series(world), DAY)["sessions"]

    assert rows == [
        {"scope_id": None, "contributed": 0, "closed_out": 0, "silent": 1},
        {"scope_id": "g_api", "contributed": 0, "closed_out": 1, "silent": 0},
        {"scope_id": "g_web", "contributed": 1, "closed_out": 0, "silent": 0},
    ]


def test_freshness_lists_every_scope_and_a_scope_that_never_learned(world: World) -> None:
    _note(world, "c_yes", "y", decision="accept_as_context", at=f"{DAY} 09:00:00")
    now = datetime.now(tz=UTC).isoformat()
    _session(world, "s_1", now, reads_by_scope={"g_api": {"count": 1, "last_read_at": now}})

    rows = _series(world)["freshness"]

    assert [r["scope_id"] for r in rows] == ["g_api", "g_org", "g_web"]
    assert rows[0] == {
        "scope_id": "g_api", "name": "Api", "last_learned_at": None, "days_since": None,
        "sessions_read_since": 1,
    }  # fmt: skip
    web = rows[-1]
    assert web["last_learned_at"].startswith(DAY) and web["days_since"] >= 0


def test_the_series_has_every_day_and_a_scope_filters_every_list(world: World) -> None:
    _notes(world)
    _usage(world, f"{DAY} 01:00:00", scope="g_api")

    report = _series(world, since="2026-12-09", until="2026-12-12", scope_id="g_api")

    assert [d["day"] for d in report["days"]] == ["2026-12-09", DAY, NEXT, "2026-12-12"]
    assert report["scope_id"] == "g_api" and report["timezone"] == "UTC"
    assert _day(report, DAY)["notes"] == [] and _day(report, DAY)["judge"][0]["scope_id"] == "g_api"
    assert _day(report, NEXT)["judge"] == []
    assert [r["scope_id"] for r in report["freshness"]] == ["g_api"]


@pytest.mark.parametrize(
    ("since", "until"), [("2025-01-01", "2026-12-01"), (NEXT, DAY), ("soon", DAY)]
)
def test_a_range_that_is_too_long_or_wrong_is_refused(world: World, since: str, until: str) -> None:
    with pytest.raises(hs.HealthRefused):
        _series(world, since=since, until=until)


def test_the_version_is_written_once_and_updated_at_most_daily(world: World) -> None:
    db = str(world.tmp_path / "strata.db")
    rows = "SELECT version, first_seen_at, last_seen_at FROM engine_versions"

    def stored() -> list[tuple]:
        return [tuple(r) for r in world.store._conn.execute(rows).fetchall()]

    run_migrations(db)
    (first,) = stored()
    run_migrations(db)
    assert stored() == [first] and first[0] == strata.__version__

    _sql(
        world,
        "UPDATE engine_versions SET first_seen_at = '2026-01-01 00:00:00', "
        "last_seen_at = '2026-01-01 00:00:00'",
    )
    run_migrations(db)
    ((_, first_seen, last_seen),) = stored()
    assert first_seen == "2026-01-01 00:00:00" and last_seen > "2026-01-01 00:00:00"


def test_a_failure_to_record_the_version_never_stops_the_store(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    _sql(world, "DROP TABLE engine_versions")

    run_migrations(str(world.tmp_path / "strata.db"))
    run_migrations(str(world.tmp_path / "strata.db"))

    assert len([r for r in caplog.records if "version" in r.getMessage()]) <= 1


def test_the_migration_adds_one_table_and_changes_nothing(tmp_path: Path) -> None:
    from strata.migrator import _default_migrations_dir  # noqa: PLC0415

    before = tmp_path / "before"
    before.mkdir()
    for path in _default_migrations_dir().glob("*.sql"):
        if path.name != "0051_engine_versions.sql":
            shutil.copy(path, before / path.name)
    db = str(tmp_path / "s.db")
    run_migrations(db, migrations_dir=before)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO judge_usage (id, created_at, call_kind) VALUES ('a','t','k')")

    def dump() -> list[str]:
        with sqlite3.connect(db) as conn:
            lines = conn.iterdump()
            return [x for x in lines if "engine_versions" not in x and "0051_" not in x]

    old = dump()
    assert run_migrations(db) == ["0051_engine_versions.sql"]
    assert dump() == old


def test_the_days_name_the_versions_that_cover_them(world: World) -> None:
    _sql(
        world,
        "INSERT INTO engine_versions VALUES ('1.25.1', '2026-12-01 00:00:00', "
        "'2026-12-10 23:00:00'), ('1.26.0', '2026-12-10 12:00:00', '2026-12-25 00:00:00')",
    )

    report = _series(world, since="2026-11-30", until=NEXT)

    assert _day(report, "2026-11-30")["engine_versions"] == []
    assert _day(report, DAY)["engine_versions"] == ["1.25.1", "1.26.0"]
    assert _day(report, NEXT)["engine_versions"] == ["1.26.0"]
    assert report["coverage"]["engine_versions"] == "2026-12-01"


URL = "http://127.0.0.1:8000"


def test_the_route_and_the_command_give_the_same_answer(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    _notes(world)
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        answer = http.get("/health", params={"since": DAY, "until": NEXT})
        default = http.get("/health").json()
        refused = http.get("/health", params={"since": "2025-01-01", "until": "2026-12-01"})

    assert answer.status_code == 200 and refused.status_code == 422
    assert "366" in refused.json()["detail"]
    assert len(default["days"]) == 30
    assert main(["health", "--since", DAY, "--until", NEXT, "--json"]) == 0
    assert capsys.readouterr().out.strip() == answer.text

    assert main(["health", "--since", DAY, "--until", NEXT]) == 0
    text = capsys.readouterr().out
    assert DAY in text and "sent 7" in text and "Api" in text


def _upgraded(world: World) -> None:
    _sql(
        world,
        "INSERT INTO engine_versions VALUES ('1.26.0', '2026-12-11 00:00:00', "
        "'2026-12-20 00:00:00')",
    )
    _note(world, "c_old", "o", decision="decline", at=f"{DAY} 09:00:00")
    _note(world, "c_new", "n", decision="accept_as_context", at=f"{NEXT} 09:00:00")
    _usage(world, f"{NEXT} 01:00:00")


def test_the_command_compares_both_sides_of_a_version_or_a_date(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    _upgraded(world)

    assert main(["health", "--compare-version", "1.26.0", "--days", "2", "--json"]) == 0
    by_version = json.loads(capsys.readouterr().out)
    assert main(["health", "--compare-date", NEXT, "--days", "2", "--json"]) == 0
    by_date = json.loads(capsys.readouterr().out)

    assert by_version["before"] == by_date["before"] and by_version["after"] == by_date["after"]
    before, after = by_version["before"], by_version["after"]
    assert (before["since"], before["until"]) == ("2026-12-09", DAY)
    assert (before["sent"], before["declined_share"]) == (1, 1.0)
    assert (after["sent"], after["accepted_share"], after["judge_calls"]) == (1, 1.0, 1)
    assert after["tokens_per_accepted_note"] == 1500000
    assert any("judge_usage" in line for line in by_version["warnings"])

    assert main(["health", "--compare-version", "1.26.0", "--days", "2"]) == 0
    assert "accepted share" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (["--compare-version", "9.9.9"], "--compare-date"),
        (["--compare-version", "1.26.0", "--compare-date", NEXT], "not both"),
    ],
)
def test_a_comparison_that_cannot_be_made_is_refused(
    world: World, capsys: pytest.CaptureFixture[str], args: list[str], said: str
) -> None:
    _upgraded(world)

    assert main(["health", *args]) == 1
    assert said in capsys.readouterr().err


def test_thirty_days_of_a_large_store_answer_quickly(world: World) -> None:
    start = date(2026, 11, 26)
    conn = world.store._conn
    for n in range(9000):
        at = f"{start + timedelta(days=n % 30)} 09:00:00"
        conn.execute(
            "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
            "contributor_scope_id, contributor_session_id, contributor_ts, created_at) VALUES "
            "(?, 'g_web', 'x', 'context', 'g_web', 's', 't', ?)",
            (f"c_{n}", at),
        )
        conn.execute(
            "INSERT INTO judgments (id, contribution_id, decision, judged_by, notes, created_at) "
            "VALUES (?, ?, 'accept_as_context', 'judge', '', ?)",
            (f"j_{n}", f"c_{n}", at),
        )
    for n in range(2000):
        _usage(world, f"{start + timedelta(days=n % 30)} {n % 24:02d}:{n % 60:02d}:{n // 1440}")
    conn.commit()
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        began = time.perf_counter()
        answer = http.get("/health", params={"since": "2026-11-26", "until": "2026-12-25"})
        took = time.perf_counter() - began

    assert answer.status_code == 200
    print(f"GET /health took {took:.3f} s")
    # 0.33 s measured alone; 1.18 s once under a loaded -n 8 run.
    assert took < 3.0
