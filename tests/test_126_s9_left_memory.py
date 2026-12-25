"""1.26 S9 (#291): what left memory or never got in is one list, with the cause of each, a full
count of each kind, and nothing cut without saying so."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from strata import history
from strata.__main__ import main
from strata.app import create_app
from strata.left_memory import STATES, format_left_memory, left_memory
from strata.memory_search import SearchRefused
from strata.record_store import RecordStore
from strata.scope_reads import UnknownScope
from strata.settings import get_settings
from strata.summary_store import ScopeSummary, SummaryStore, _render_summary
from tests import v126_s9_support as bakery

#: Everything that left or never got in, newest first: (id, state, removed by).
EXPECTED = [
    ("c_late", "lapsed", None),
    ("c_free", "rejected", None),
    ("c_test", "dismissed", None),
    ("c_dup", "dismissed", None),
    ("c_card", "judge_failed", None),
    ("c_gold", "declined", None),
    ("c_bags", "removed", "unexplained"),
    ("c_rye2", "removed", "supersede"),
    ("c_queue", "removed", "operator"),
    ("c_august", "removed", "lapse"),
    ("c_taste", "removed", "fulfils"),
    ("c_apron", "removed", "retire"),
    ("c_till", "removed", "retire"),
    ("L6", "removed", "unexplained"),
    ("L5", "removed", "rewrite"),
    ("L4", "removed", "operator"),
    ("L3", "removed", "refresh"),
    ("L2", "removed", "condense"),
    ("L1", "removed", "judge"),
    ("c_rye1", "removed", "supersede"),
    ("cd_yeast", "removed", "condense"),
    ("c_chalk", "removed", "retire"),
    ("c_wrap1", "removed", "supersede"),
    ("c_lost", "removed", None),
]


@pytest.fixture
def shop(tmp_path: Path):
    bakery.build(tmp_path)
    with RecordStore(str(tmp_path / "strata.db")) as store:
        yield {
            "fleet": bakery.fleet_of(tmp_path),
            "record_store": store,
            "summary_store": SummaryStore(str(tmp_path / "summaries")),
        }


def _ids(report: dict[str, Any]) -> list[str]:
    return [row["id"] for row in report["rows"]]


def test_every_way_out_is_listed_once_newest_first(shop: dict[str, Any]) -> None:
    report = left_memory(**shop)
    assert [(r["id"], r["state"], r["removed_by"]) for r in report["rows"]] == EXPECTED
    assert report["counts"] == {
        "removed": 18,
        "declined": 1,
        "rejected": 1,
        "lapsed": 1,
        "judge_failed": 1,
        "dismissed": 2,
    }
    assert (report["undated"], report["not_known"], report["next_before"]) == (1, 1, None)


def test_what_waits_and_what_the_engine_wrote_are_not_in_the_list(shop: dict[str, Any]) -> None:
    ids = {i for row in left_memory(**shop)["rows"] for i in (row["id"], *row["rests_on"])}
    assert not ids & {"c_wait", "c_held", "c_engine", "c_told", "c_maybe", "c_rye3", "c_fair"}


def test_each_row_says_who_when_and_why(shop: dict[str, Any]) -> None:
    rows = {row["id"]: row for row in left_memory(**shop)["rows"]}
    told = {i: (r["scope"], r["at"], r["by"], r["reason"]) for i, r in rows.items()}
    assert told["c_gold"] == (
        "Counter",
        "2026-11-10 08:00:05",
        "scope-manager",
        "Nobody asked for gold.",
    )
    assert told["c_free"] == (
        "Counter",
        "2026-11-20 10:00:00",
        "operator",
        "We can't afford it.",
    )
    assert told["c_late"][1:] == ("2026-11-21 10:00:00", "operator", None)
    assert told["c_card"][1:] == ("2026-11-13 08:01:00", None, "APITimeoutError")
    assert told["c_dup"][1:] == ("2026-11-14 09:00:00", "g_counter", "Said twice.")
    assert told["c_test"][1:] == ("2026-11-15 09:00:00", "operator", "Only a test.")
    # from before removals were recorded: what a replacement or a retirement says, else nothing
    assert told["c_wrap1"][1] == "2026-04-01 08:00:05" and rows["c_wrap1"]["ref"] == "c_wrap2"
    assert told["c_chalk"][1:] == ("2026-05-01 10:00:00", "operator", "It rains.")
    assert told["c_lost"][1:] == (None, None, None)


def test_a_row_says_when_its_note_was_sent_and_whether_it_is_back(shop: dict[str, Any]) -> None:
    rows = {row["id"]: row for row in left_memory(**shop)["rows"]}
    assert [i for i, row in rows.items() if row["stands"]] == ["c_apron"]  # retired, then restored
    for note_id in ("c_rye1", "c_gold", "c_lost", "c_dup"):
        _, _, subject, sent, _, _ = bakery.NOTES[note_id]
        assert (rows[note_id]["sent_at"], rows[note_id]["subject"]) == (sent, subject)
    assert rows["L1"]["sent_at"] == bakery.NOTES["c_heat"][3]


def test_a_removed_row_is_the_one_removals_gives(shop: dict[str, Any]) -> None:
    store = shop["record_store"]
    mine = {(r["id"], r["version"]): r for r in left_memory(**shop, states="removed")["rows"]}
    theirs = history.removals(store)
    assert len(theirs) == 15
    for row in theirs:
        same = mine[row["id"], row["version"]]
        assert same["at"] == row.pop("created_at")
        assert {k: same[k] for k in row} == row
    assert mine["L1", 5]["sentences"][0]["closest_new"] == bakery.HEAT_AFTER


@pytest.mark.parametrize("state", STATES)
def test_a_filter_gives_its_kind_and_every_count_stays(shop: dict[str, Any], state: str) -> None:
    report = left_memory(**shop, states=state)
    assert _ids(report) == [i for i, s, _ in EXPECTED if s == state]
    assert len(report["rows"]) == report["counts"][state]
    assert sum(report["counts"].values()) == len(EXPECTED)


def test_a_scope_and_a_range_of_dates(shop: dict[str, Any]) -> None:
    oven = left_memory(**shop, scope_id="g_oven")
    assert {row["scope_id"] for row in oven["rows"]} == {"g_oven"}
    assert sum(oven["counts"].values()) == 8 and oven["not_known"] == 0
    november = left_memory(**shop, since="2026-11-01", until="2026-11-13")
    assert _ids(november) == ["c_card", "c_gold", "c_bags", "c_rye2", "c_queue"]
    assert november["undated"] == 1, "what has no date is counted, not hidden"
    assert "no date for them: 1 that left" in format_left_memory(november)
    # a note that a removal outside the range names has a removal on record
    assert "c_rye1" not in _ids(november)


@pytest.mark.parametrize("size", [1, 5, 7, 500])
def test_the_pages_together_are_the_whole_list(shop: dict[str, Any], size: int) -> None:
    seen: list[str] = []
    before = None
    while True:
        page = left_memory(**shop, limit=size, before=before)
        assert sum(page["counts"].values()) == len(EXPECTED), "the count is of the whole list"
        seen += _ids(page)
        before = page["next_before"]
        if before is None:
            break
        assert len(page["rows"]) == size
    assert seen == [i for i, _, _ in EXPECTED]


def test_times_written_in_two_forms_are_in_one_order(shop: dict[str, Any]) -> None:
    """The record has "2026-10-10 10:00:00" and, from some writers, a "T" or a zone."""
    store = shop["record_store"]
    for table, column, key, at in (
        ("directive_drops", "directive_id", "c_apron", "2026-10-12T09:30:00+00:00"),
        ("directive_drops", "directive_id", "c_till", "2026-10-12T14:00:00+03:00"),
        ("context_line_drops", "line_id", "L6", "2026-10-12 10:00:00"),
    ):
        changed = store._conn.execute(  # noqa: SLF001
            f"UPDATE {table} SET created_at = ? WHERE {column} = ?", (at, key)
        )
        assert changed.rowcount == 1, key
    first = left_memory(**shop, since="2026-10-12", until="2026-10-12")
    assert [(r["id"], r["at"]) for r in first["rows"]] == [
        ("c_till", "2026-10-12 11:00:00"),
        ("L6", "2026-10-12 10:00:00"),
        ("c_apron", "2026-10-12 09:30:00"),
    ]
    ids, before = [], None
    while True:
        page = left_memory(**shop, limit=1, before=before)
        ids += _ids(page)
        before = page["next_before"]
        if before is None:
            break
    assert ids == _ids(left_memory(**shop)) and len(ids) == 24


def test_what_cannot_be_asked_for_is_refused(shop: dict[str, Any]) -> None:
    for asked in ({"since": "yesterday"}, {"states": "gone"}, {"limit": 0}, {"limit": 501}):
        with pytest.raises(SearchRefused):
            left_memory(**shop, **asked)
    with pytest.raises(UnknownScope):
        left_memory(**shop, scope_id="g_nope")


def test_a_scope_that_left_the_fleet_is_still_listed(shop: dict[str, Any]) -> None:
    fleet = shop["fleet"].model_copy(
        update={"scopes": [s for s in shop["fleet"].scopes if s.id != "g_oven"], "edges": []}
    )
    rows = left_memory(**{**shop, "fleet": fleet}, scope_id="g_oven")["rows"]
    assert rows[0]["scope"] == "g_oven", "it has no name any more, so its id stands for it"


def _files(root: Path) -> dict[str, bytes]:
    """Every file, but the two that SQLite itself keeps beside an open database."""
    return {
        str(p): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and not p.name.endswith(("-shm", "-wal"))
    }


@pytest.fixture
def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    bakery.build(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(tmp_path / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", str(tmp_path / "strata.db"))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(tmp_path / "summaries"))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def test_the_command_and_the_route_give_the_same(
    served: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cursor = "2026-11-10 08:00:05|g_counter|000000000|c_gold"
    pairs: list[tuple[list[str], dict[str, Any]]] = [
        ([], {}),
        (["--scope", "g_oven"], {"scope": "g_oven"}),
        (
            ["--since", "2026-10-01", "--until", "2026-10-31", "--states", "removed,declined"],
            {"since": "2026-10-01", "until": "2026-10-31", "states": "removed,declined"},
        ),
        (["--limit", "3", "--before", cursor], {"limit": 3, "before": cursor}),
    ]
    with TestClient(create_app(settings=get_settings())) as http:
        for argv, params in pairs:
            capsys.readouterr()
            assert main(["left-memory", *argv, "--json"]) == 0
            printed = json.loads(capsys.readouterr().out)
            assert http.get("/left-memory", params=params).json() == printed
            assert printed["rows"]
            assert main(["left-memory", *argv]) == 0
            assert printed["rows"][0]["id"] in capsys.readouterr().out
        for params in ({"since": "x"}, {"states": "gone"}, {"limit": 0}):
            assert http.get("/left-memory", params=params).status_code == 422
        assert http.get("/left-memory", params={"scope": "g_nope"}).status_code == 404
    assert main(["left-memory", "--states", "gone"]) == 1
    assert "The states are: removed, declined" in capsys.readouterr().err
    assert main(["left-memory", "--scope", "g_nope"]) == 1


def test_reading_the_list_writes_nothing_and_asks_no_judge(shop, tmp_path: Path) -> None:
    before = _files(tmp_path)
    changes = shop["record_store"]._conn.total_changes  # noqa: SLF001
    left_memory(**shop)
    left_memory(**shop, scope_id="g_oven", since="2026-01-01")
    assert shop["record_store"]._conn.total_changes == changes  # noqa: SLF001
    assert _files(tmp_path) == before


# -- a large store ---------------------------------------------------------------------------------


def fill_with_many(
    root: Path, notes: int = 9000, scopes: tuple[str, ...] = ("g_mill", "g_oven", "g_counter")
) -> None:
    """*notes* in *scopes*, the bakery's three: of each ten, four declined, one failed, one waiting,
    and four accepted, of which three have left, each by a write of its own."""
    each = notes // len(scopes)
    words = "The baker wrote down one more thing about the day so that nobody forgets it."
    with RecordStore(str(root / "strata.db")) as store:
        conn = store._conn  # noqa: SLF001
        summaries = SummaryStore(str(root / "summaries"))
        for s, scope in enumerate(scopes):
            sent, judged, failed, drops, shots = [], [], [], [], []
            standing: list[tuple[str, str]] = []
            for n in range(each):
                i = f"c_{s}_{n:05}"
                at = f"2025-{n // 280 + 1:02}-{n // 10 % 28 + 1:02} {n % 10 + 8:02}:{s:02}:00"
                text = f"{words} Number {n}."
                sent.append((i, scope, text, "context", scope, "s", "t", at))
                kind = n % 10
                if kind < 4:
                    judged.append((f"j_{i}", i, "decline", "scope-manager", "Not needed.", at))
                elif kind == 4:
                    failed.append((f"ja_{i}", i, "APITimeoutError", "slow", at, "judge_failed"))
                elif kind > 5:
                    judged.append((f"j_{i}", i, "accept_as_context", "scope-manager", "Yes.", at))
                    if kind == 9:
                        standing.append((i, text))
                    else:
                        version = 1000 + len(drops)
                        drops.append(
                            (f"ld_{i}", scope, f"L{i}", text, json.dumps([i]), json.dumps([i]),
                             version, "judge", None, None, at)
                        )  # fmt: skip
                        if len(drops) > each * 0.3 - 80:  # the newest snapshots are kept
                            shots.append((scope, version, "\n".join(t for _, t in standing[-60:])))
            conn.executemany(
                "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
                "contributor_scope_id, contributor_session_id, contributor_ts, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                sent,
            )
            conn.executemany(
                "INSERT INTO judgments (id, contribution_id, decision, judged_by, notes, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?)",
                judged,
            )
            conn.executemany("INSERT INTO judgment_attempts VALUES (?, ?, ?, ?, ?, ?)", failed)
            conn.executemany(
                "INSERT INTO context_line_drops VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", drops
            )
            blank = ScopeSummary(
                scope_id=scope, directives=[], context="", updated_at="2026-11-30T09:00:00+00:00"
            )
            conn.executemany(
                "INSERT INTO summary_snapshots (scope_id, version, rendered) VALUES (?, ?, ?)",
                [
                    (scope, v, _render_summary(blank.model_copy(update={"context": t})))
                    for scope, v, t in shots
                ],
            )
            context = "\n".join(text for _, text in standing)
            now = summaries.write(scope, blank.model_copy(update={"context": context}))
            conn.executemany(
                "INSERT INTO context_lines VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (scope, now.version, n, f"S{i}", text, json.dumps([i]), 1)
                    for n, (i, text) in enumerate(standing)
                ],
            )
        conn.commit()


def test_the_first_page_of_a_large_store_is_served_in_under_a_second(served: Path) -> None:
    fill_with_many(served)
    with TestClient(create_app(settings=get_settings())) as http:
        took = []
        for _ in range(3):
            start = time.perf_counter()
            report = http.get("/left-memory").json()
            took.append(time.perf_counter() - start)
    # the bakery's own rows, and seven of each ten new notes plus one that failed
    assert sum(report["counts"].values()) > 7000 and len(report["rows"]) == 50
    assert report["next_before"]
    print(f"first page of {sum(report['counts'].values())} rows: {min(took):.3f} s")
    assert min(took) < 1, took
