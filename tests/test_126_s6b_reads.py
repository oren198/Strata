"""S6b (#304, #136): the reads behind a scope's page and the search.

One invented store (``tests/v126_s6b_support.py``): three layers, a reference edge, notes with and
without subjects. Every read is checked for its answer, for the same JSON from its route and its
command, for writing nothing, and for asking no judge."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from mcp.server.fastmcp import FastMCP

from strata import memory_search, perspective_view, scope_reads
from strata.__main__ import main
from strata.app import create_app
from strata.console_guard import protect_console
from strata.memory_search import LimitOutOfRange, QueryTooLong, QueryTooShort, search
from strata.perspective import compose_perspective
from strata.record_store import RecordStore
from strata.scope_reads import UnknownDirective, UnknownScope, binds, knowledge, scopes_report
from strata.session_state import SessionStateStore, sessions_dir_for
from strata.settings import Settings, get_settings
from strata.settings_view import view
from strata.summary_store import Directive, SummaryStore
from tests.test_mcp_server import _load_mcp_module
from tests.v124_s7_support import tree_bytes, write_config_file
from tests.v126_s6b_support import UNRECORDED, build, fleet_of

GOLDEN = Path(__file__).parent / "fixtures" / "perspective_1251"
SCOPES = ["g_org", "g_shop", "g_farm", "g_till", "g_site"]
NOW = datetime(2026, 12, 20, 12, tzinfo=UTC)
PARTS = ("own_directives", "inherited", "operator", "context", "publications", "notices")


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    """The invented store, opened, and the project the commands and routes find."""
    db = build(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(tmp_path / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", db)
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(tmp_path / "summaries"))
    get_settings.cache_clear()
    store = RecordStore(db)
    yield SimpleNamespace(
        root=tmp_path,
        db=db,
        store=store,
        summaries=SummaryStore(str(tmp_path / "summaries")),
        fleet=fleet_of(tmp_path),
    )
    store.close()
    get_settings.cache_clear()


def _kw(w: Any) -> dict[str, Any]:
    return {"fleet": w.fleet, "record_store": w.store, "summary_store": w.summaries}


def _sessions(w: Any) -> SessionStateStore:
    return SessionStateStore(sessions_dir_for(w.summaries.summaries_dir))


def _counts(w: Any, now: datetime = NOW, config: Path | None = None) -> dict[str, Any]:
    report = scopes_report(
        **_kw(w), session_store=_sessions(w), settings=Settings(), config_path=config, now=now
    )
    return {row["id"]: row["counts"] for row in report["scopes"]}


# -- what a scope holds, by subject --------------------------------------------------------------


def test_knowledge_groups_directives_by_their_own_subject(world: Any) -> None:
    with_subject, without = knowledge("g_till", **_kw(world))["directives"]
    assert (with_subject["group"], with_subject["subject"]) == ("subject", "receipts")
    assert [(d["id"], d["text"]) for d in with_subject["items"]] == [
        ("c_receipts", "Print a receipt for every sale.")
    ]
    assert (without["group"], without["subject"]) == ("no_subject", None)
    assert [(d["id"], d["reason"]) for d in without["items"]] == [("c_float", "not_given")]


def test_a_line_from_two_notes_goes_by_the_newest_and_names_the_other(world: Any) -> None:
    first = knowledge("g_till", **_kw(world))["context"][0]
    assert (first["group"], first["subject"]) == ("subject", "heating")
    (line,) = first["items"]
    assert line["text"] == "The cold slows the printer."
    assert line["rests_on"] == ["c_old", "c_new"]
    assert line["also_about"] == ["receipts"]


def test_the_last_group_says_why_each_line_has_no_subject(world: Any) -> None:
    last = knowledge("g_till", **_kw(world))["context"][-1]
    assert (last["group"], last["subject"]) == ("no_subject", None)
    assert [(i["text"], i["reason"], i["reason_text"]) for i in last["items"]] == [
        (UNRECORDED, "source_not_recorded", "Source not recorded"),
        ("The drawer sticks on Mondays.", "not_given", "The note had no subject"),
        ("A second till comes in January.", "operator", "Set by the operator"),
    ]
    assert last["items"][0]["rests_on"] == [] and last["items"][0]["also_about"] == []


def test_a_line_keeps_its_group_once_the_engine_has_given_it_an_id(world: Any) -> None:
    before = knowledge("g_till", **_kw(world))
    summary = world.summaries.read("g_till")
    world.store.sync_context_lines("g_till", summary.version, summary.context)
    after = knowledge("g_till", **_kw(world))
    ids = [i.pop("line_id") for g in after["context"] for i in g["items"]]
    assert all(i.startswith("l_") for i in ids) and len(set(ids)) == 4
    assert {i.pop("line_id") for g in before["context"] for i in g["items"]} == {None}
    assert after == before


def test_a_directive_the_operator_wrote_is_set_by_the_operator(world: Any) -> None:
    summary = world.summaries.read("g_farm")
    mine = Directive(
        id="c_gate", content="Shut the gate.", source_scope_id="operator",
        source_skill="operator", created_at="2026-12-02T08:00:00+00:00",
    )  # fmt: skip
    world.summaries.write(
        "g_farm", summary.model_copy(update={"directives": [*summary.directives, mine]})
    )
    last = knowledge("g_farm", **_kw(world))["directives"][-1]
    assert [(d["id"], d["by_operator"], d["reason"]) for d in last["items"]] == [
        ("c_gate", True, "operator")
    ]


def test_a_scope_with_no_memory_holds_nothing_and_an_unknown_one_is_refused(world: Any) -> None:
    (world.summaries.summaries_dir / "g_farm.md").unlink()
    report = knowledge("g_farm", **_kw(world))
    assert (report["directives"], report["context"]) == ([], [])
    with pytest.raises(UnknownScope):
        knowledge("g_nowhere", **_kw(world))


# -- search ----------------------------------------------------------------------------------------


def _marked(result: dict[str, Any]) -> list[str]:
    return [result["snippet"][start:end] for start, end in result["marks"]]


def test_search_finds_what_a_scope_holds(world: Any) -> None:
    held = search("PRINTER", **_kw(world))["held"]
    assert [(r["scope_id"], r["scope"], r["kind"], r["subject"]) for r in held] == [
        ("g_till", "Till", "context", "heating")
    ]
    assert held[0]["snippet"] == "The cold slows the printer." and _marked(held[0]) == ["printer"]
    (directive,) = search("every sale", **_kw(world))["held"]
    assert (directive["id"], directive["kind"]) == ("c_receipts", "directive")
    assert _marked(directive) == ["every sale"]


def test_search_names_the_scope_that_a_received_result_comes_from(world: Any) -> None:
    received = search("card", scope_id="g_site", **_kw(world))["received"]
    assert [(r["id"], r["kind"], r["source_scope_id"], r["source_scope"]) for r in received] == [
        ("c_root", "directive", "g_org", "Org"),
        ("pub_card", "publication", "g_till", "Till"),
    ]
    assert {r["scope_id"] for r in received} == {"g_site"}
    everywhere = search("both doors", **_kw(world))["received"]
    assert [(r["scope_id"], r["id"], r["kind"], r["source_scope_id"]) for r in everywhere] == [
        (scope, "op_doors", "operator_directive", "g_shop")
        for scope in ("g_shop", "g_till", "g_site")
    ]


def test_search_finds_what_is_only_on_record_with_its_state(world: Any) -> None:
    report = search("printer", **_kw(world))
    assert [(r["id"], r["scope_id"], r["state"]) for r in report["record"]] == [
        ("c_waits", "g_till", "waiting"),
        ("c_refused", "g_till", "declined"),
    ]
    # c_old and c_new match too; a line in memory rests on them, so they are not here
    assert all(_marked(r) == ["printer"] for r in report["record"])


def test_a_note_whose_memory_is_gone_is_in_the_record_group(world: Any) -> None:
    summary = world.summaries.read("g_till")
    world.summaries.write(
        "g_till",
        summary.model_copy(
            update={"directives": [d for d in summary.directives if d.id != "c_receipts"]}
        ),
    )
    report = search("every sale", **_kw(world))
    assert report["held"] == []
    assert [(r["id"], r["state"]) for r in report["record"]] == [("c_receipts", "no_longer_held")]


def test_search_matches_words_apart_parts_of_words_and_subjects(world: Any) -> None:
    (apart,) = search("printer cold", scope_id="g_till", **_kw(world))["held"]
    assert _marked(apart) == ["cold", "printer"]
    assert search("printer eggs", **_kw(world))["held"] == []  # every word has to be there
    (part,) = search("draw", **_kw(world))["held"]
    assert _marked(part) == ["draw"]
    (by_subject,) = search("Opening Hours", scope_id="g_shop", **_kw(world))["held"]
    assert (by_subject["id"], by_subject["marks"]) == ("c_hours", [])
    assert by_subject["subject_marks"] == [[0, 13]]


def test_a_long_text_is_cut_around_the_match(world: Any) -> None:
    found = memory_search.Query("needle").snippet(f"{'hay ' * 60}needle{' hay' * 60}")
    assert found["snippet"].startswith("…hay ") and found["snippet"].endswith(" hay…")
    assert len(found["snippet"]) < 180 and _marked(found) == ["needle"]


@pytest.mark.parametrize("q", ["", " ", "p", " p "])
def test_a_short_query_is_refused(world: Any, q: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(QueryTooShort):
        search(q, **_kw(world))
    with TestClient(create_app(settings=get_settings())) as http:
        refused = http.get("/search", params={"q": q})
        assert refused.status_code == 422
        assert refused.json()["detail"] == "Type at least 2 characters to search for."
        assert http.get("/search").status_code == 422
    capsys.readouterr()
    assert main(["search", q, "--json"]) == 1
    printed = capsys.readouterr()
    assert printed.out == "" and "at least 2 characters" in printed.err


def test_a_query_over_200_characters_is_refused(
    world: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    longest = "till " * 39 + "tills"
    assert search(longest, **_kw(world))["counts"] == {"held": 0, "received": 0, "record": 0}
    with pytest.raises(QueryTooLong):
        search(longest + "x", **_kw(world))
    with TestClient(create_app(settings=get_settings())) as http:
        assert http.get("/search", params={"q": longest}).status_code == 200
        refused = http.get("/search", params={"q": longest + "x"})
        assert refused.status_code == 422
        assert refused.json()["detail"] == "Search for 200 characters or fewer."
    capsys.readouterr()
    assert main(["search", longest + "x"]) == 1
    printed = capsys.readouterr()
    assert printed.out == "" and "200 characters or fewer" in printed.err


def _many_notes(world: Any, count: int) -> None:
    """*count* notes that wait for the judge, a minute apart, in g_till and g_farm by turns."""
    first = datetime(2026, 12, 8, tzinfo=UTC)
    world.store._conn.executemany(  # noqa: SLF001
        "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
        "contributor_scope_id, contributor_session_id, contributor_ts, created_at) "
        "VALUES (?, ?, 'The ladder is wet.', 'context', 'g_till', 's_many', 't', ?)",
        [
            (
                f"c_n{n}",
                ("g_till", "g_farm")[n % 2],
                (first + timedelta(minutes=n)).strftime("%Y-%m-%d %H:%M:%S"),
            )
            for n in range(count)
        ],
    )
    world.store._conn.commit()  # noqa: SLF001


def test_each_group_gives_its_newest_100_and_its_full_count(world: Any) -> None:
    _many_notes(world, 620)
    report = search("ladder", **_kw(world))
    assert (report["limit"], report["counts"]) == (100, {"held": 0, "received": 0, "record": 620})
    # the newest of every scope together, not scope by scope
    assert [r["id"] for r in report["record"]] == [f"c_n{n}" for n in range(619, 519, -1)]
    assert len(search("ladder", limit=500, **_kw(world))["record"]) == 500
    assert [r["id"] for r in search("ladder", limit=2, **_kw(world))["record"]] == [
        "c_n619",
        "c_n618",
    ]


@pytest.mark.parametrize("limit", [0, -1, 501])
def test_a_limit_out_of_range_is_refused(
    world: Any, limit: int, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(LimitOutOfRange):
        search("printer", limit=limit, **_kw(world))
    with TestClient(create_app(settings=get_settings())) as http:
        refused = http.get("/search", params={"q": "printer", "limit": limit})
    assert refused.status_code == 422
    assert refused.json()["detail"] == "The limit is a number from 1 to 500."
    capsys.readouterr()
    assert main(["search", "printer", "--limit", str(limit)]) == 1
    assert "from 1 to 500" in capsys.readouterr().err


def test_the_command_says_when_it_shows_only_the_newest(
    world: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    _many_notes(world, 3)
    assert main(["search", "ladder", "--limit", "2"]) == 0
    assert "agents do not see these (the newest 2 of 3)" in capsys.readouterr().out
    assert main(["search", "ladder"]) == 0
    assert "agents do not see these (3)" in capsys.readouterr().out


def test_what_a_scope_holds_is_newest_first_too(world: Any) -> None:
    summary = world.summaries.read("g_till")
    older, newer = summary.directives[0], summary.directives[1]
    world.summaries.write(
        "g_till",
        summary.model_copy(
            update={
                "directives": [
                    older.model_copy(
                        update={"content": "Old rule.", "created_at": "2026-12-01 08:00:00"}
                    ),
                    # the same day in the form that the record writes, an hour later
                    newer.model_copy(
                        update={"content": "New rule.", "created_at": "2026-12-01T09:00:00+00:00"}
                    ),
                ]
            }
        ),
    )
    held = search("rule", **_kw(world))["held"]
    assert [r["id"] for r in held] == [newer.id, older.id]


def test_a_context_line_is_as_new_as_its_newest_note(world: Any) -> None:
    (printer,) = search("printer", scope_id="g_till", **_kw(world))["held"]
    assert printer["created_at"] == "2026-12-04 08:00:00"
    # and one whose note is not recorded comes last
    lines = search("till", scope_id="g_till", **_kw(world))["held"]
    assert [(r["snippet"], r["created_at"]) for r in lines] == [
        ("A second till comes in January.", "2026-12-05 08:00:00"),
        (UNRECORDED, None),
    ]


def test_an_unknown_scope_is_refused(world: Any) -> None:
    with pytest.raises(UnknownScope):
        search("printer", scope_id="g_nowhere", **_kw(world))


# -- whom a directive binds ------------------------------------------------------------------------


def _readers_of(w: Any, directive_id: str) -> list[str]:
    """The scopes whose own perspective, composed as an agent gets it, binds them to the id."""
    found = []
    for scope in SCOPES:
        composed = perspective_view.composed_for_viewer(scope, **_kw(w))
        binding = json.dumps([layer for layer in composed["layers"] if layer["binding"]])
        if f'"id": "{directive_id}"' in binding:
            found.append(scope)
    return found


@pytest.mark.parametrize(
    ("directive_id", "set_in", "reached"),
    [
        ("c_root", "g_org", SCOPES),
        ("c_hours", "g_shop", ["g_shop", "g_till", "g_site"]),
        ("c_receipts", "g_till", ["g_till"]),  # not g_site, which only reads its publication
        ("c_photos", "g_site", ["g_site"]),
        ("c_eggs", "g_farm", ["g_farm"]),
        ("op_doors", "g_shop", ["g_shop", "g_till", "g_site"]),
    ],
)
def test_binds_is_what_the_perspectives_carry(
    world: Any, directive_id: str, set_in: str, reached: list[str]
) -> None:
    report = binds(directive_id, **_kw(world))
    assert (report["set_in"], report["standing"]) == (set_in, True)
    assert report["by_operator"] is (directive_id == "op_doors")
    assert [s["id"] for s in report["scopes"]] == reached == _readers_of(world, directive_id)
    assert [s["id"] for s in report["scopes"] if s["own"]] == [set_in]


def test_a_directive_that_no_longer_stands_binds_nobody(world: Any) -> None:
    summary = world.summaries.read("g_till")
    world.summaries.write("g_till", summary.model_copy(update={"directives": []}))
    report = binds("c_receipts", **_kw(world))
    assert (report["set_in"], report["standing"], report["scopes"]) == ("g_till", False, [])


@pytest.mark.parametrize("not_one", ["c_nothing", "c_plain", "c_waits", "pub_card"])
def test_an_id_that_is_no_directive_is_refused(world: Any, not_one: str) -> None:
    with pytest.raises(UnknownDirective):
        binds(not_one, **_kw(world))


# -- the numbers beside each scope -----------------------------------------------------------------


def test_each_scope_has_its_counts(world: Any) -> None:
    counts = _counts(world)
    assert list(counts) == SCOPES
    assert counts["g_till"] == {
        "own_directives": 2,
        "inherited_directives": {"total": 3, "operator": 1, "parent": 2},
        "context_words": 5 + 5 + 5 + 6,
        "last_learned": "2026-12-05 08:00:00",
        "read": {"sessions": 0, "window_days": 7},
    }
    assert counts["g_org"]["inherited_directives"] == {"total": 0, "operator": 0, "parent": 0}
    assert counts["g_shop"]["inherited_directives"] == {"total": 2, "operator": 1, "parent": 1}
    assert counts["g_org"]["last_learned"] is None


def test_the_read_count_is_the_sessions_inside_the_window(world: Any) -> None:
    sessions = _sessions(world)
    for session, scope, days in (
        ("s_today", "g_till", 0), ("s_today", "g_till", 1), ("s_week", "g_till", 6.9),
        ("s_old", "g_till", 7.1), ("s_today", "g_site", 0),
    ):  # fmt: skip
        sessions.record_read(session, scope, now=NOW - timedelta(days=days))
    # a session that read long ago and again now counts once
    sessions.record_read("s_back", "g_till", now=NOW - timedelta(days=30))
    sessions.record_read("s_back", "g_till", now=NOW)
    counts = _counts(world)
    assert counts["g_till"]["read"] == {"sessions": 3, "window_days": 7}
    assert counts["g_site"]["read"]["sessions"] == 1 and counts["g_org"]["read"]["sessions"] == 0
    config = write_config_file(world.root / "p", "[console]\nread_window_days = 30\n")
    assert _counts(world, config=config)["g_till"]["read"] == {"sessions": 4, "window_days": 30}


def test_the_window_is_a_setting_on_the_settings_page(world: Any) -> None:
    row = next(row for row in view() if row["key"] == "[console] read_window_days")
    assert (row["value"], row["default"], row["source"]) == ("7", "7", "default")


def test_the_console_that_strata_start_serves_lists_the_scopes(world: Any) -> None:
    """``strata start`` serves the module's ``app``, which is made without settings."""
    code = (
        "from fastapi.testclient import TestClient\n"
        "from strata.app import app\n"
        "with TestClient(app) as http:\n"
        "    print(http.get('/scopes').json()['scopes'][3]['counts']['own_directives'])\n"
    )
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], cwd=world.root, capture_output=True, text=True, check=False
    )
    assert (done.returncode, done.stdout.strip()) == (0, "2"), done.stderr


# -- how big what an agent reads is (#136) ---------------------------------------------------------


async def _agent_answer(w: Any, scope: str) -> tuple[str, dict[str, Any]]:
    """``(text, sizes)`` of an agent's perspective read, through the MCP server."""
    module = _load_mcp_module(w.db, str(w.root / "summaries"), str(w.root / "fleet.yaml"))
    with (
        patch.object(module, "_AGENT_SCOPE", scope),
        patch.object(module, "_AGENT_SESSION_ID", "sess_golden"),
    ):
        answer = await module.mcp.call_tool("strata_read_perspective", {})
    sent = answer.model_dump(mode="json", by_alias=True, exclude_none=True)
    (content,) = sent["content"]
    assert content["type"] == "text" and "structuredContent" not in sent and not sent["isError"]
    return content["text"], sent["_meta"]["strata/sizes"]


@pytest.mark.parametrize("scope", SCOPES)
async def test_the_three_surfaces_give_the_same_sizes(
    world: Any, scope: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with TestClient(create_app(settings=get_settings())) as http:
        over_http = http.get(f"/scopes/{scope}/perspective").json()["sizes"]
    capsys.readouterr()
    assert main(["perspective", scope, "--sizes", "--json"]) == 0
    printed = json.loads(capsys.readouterr().out)
    _, over_mcp = await _agent_answer(world, scope)
    assert over_http == printed == over_mcp
    assert tuple(printed["parts"]) == PARTS
    for measure in ("words", "bytes", "tokens"):
        total = printed["total"][measure]
        assert total == sum(part[measure] for part in printed["parts"].values())
        assert total == sum(layer[measure] for layer in printed["layers"])


def test_each_part_is_measured_on_its_own_memory(world: Any) -> None:
    report = perspective_view.sizes(perspective_view.composed_for_viewer("g_site", **_kw(world)))
    assert {name: part["words"] for name, part in report["parts"].items()} == {
        "own_directives": 6, "inherited": 4 + 5, "operator": 5, "context": 3,
        "publications": 8, "notices": 0,
    }  # fmt: skip
    context = report["parts"]["context"]
    text = json.dumps("What g_site knows.")
    assert (context["bytes"], context["tokens"]) == (len(text), -(-len(text) // 4))
    share = report["parts"]["operator"]["tokens"] / report["total"]["tokens"]
    assert report["operator_share"] == round(share, 4) > 0
    assert "estimate" in report["method"]


def test_a_letter_outside_english_counts_as_one_character(world: Any) -> None:
    composed = perspective_view.composed_for_viewer("g_site", **_kw(world))
    (own,) = [layer for layer in composed["layers"] if layer["relation"] == "self"]
    own["summary"]["context"] = "é" * 38
    context = perspective_view.sizes(composed)["parts"]["context"]
    assert (context["tokens"], context["bytes"]) == ((38 + 2) // 4, 38 * 2 + 2)


def test_a_notice_of_a_change_is_its_own_part(world: Any) -> None:
    composed = perspective_view.composed_for_viewer("g_site", **_kw(world))
    before = perspective_view.sizes(composed)
    event = {"before": "Old rule here.", "after": None, "retirement": {"notice": "It ended."}}
    after = perspective_view.sizes({**composed, "input_changes": [event]})
    assert after["parts"]["notices"]["words"] == 3 + 2
    assert after["parts"]["notices"]["bytes"] == len(json.dumps([event], sort_keys=True))
    assert {**after["parts"], "notices": None} == {**before["parts"], "notices": None}


@pytest.mark.parametrize("scope", ["g_farm", "g_till", "g_site"])
async def test_an_agent_reads_the_same_bytes_as_in_1251(world: Any, scope: str) -> None:
    """The golden texts are 1.25.1's own answers (``fixtures/perspective_1251/generate.py``)."""
    text, _ = await _agent_answer(world, scope)
    assert text.encode("utf-8") == (GOLDEN / f"{scope}.json").read_bytes()


async def test_the_text_is_what_the_server_writes_for_a_plain_tool(world: Any) -> None:
    text, _ = await _agent_answer(world, "g_site")
    plain = FastMCP("plain")

    async def read() -> dict:
        return json.loads(text)

    plain.tool()(read)
    (content,) = await plain.call_tool("read", {})
    assert content.text == text


async def test_a_read_that_cannot_be_measured_is_still_answered(
    world: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    module = _load_mcp_module(
        world.db, str(world.root / "summaries"), str(world.root / "fleet.yaml")
    )

    def broken(perspective: Any) -> dict[str, Any]:
        raise RuntimeError("no measure")

    monkeypatch.setattr(module._perspective_view, "sizes", broken)  # noqa: SLF001
    monkeypatch.setattr(module, "_AGENT_SCOPE", "g_site")
    with caplog.at_level(logging.WARNING):
        answer = await module.mcp.call_tool("strata_read_perspective", {})
    (content,) = answer
    assert json.loads(content.text)["scope_id"] == "g_site"


# -- every new read --------------------------------------------------------------------------------

#: each read: its command and its route
READS = [
    (["scopes"], "/scopes"),
    (["knowledge", "g_till"], "/scopes/g_till/knowledge"),
    (["knowledge", "g_farm"], "/scopes/g_farm/knowledge"),
    (["search", "printer"], "/search?q=printer"),
    (["search", "card", "--scope", "g_site"], "/search?q=card&scope=g_site"),
    (["search", "printer", "--limit", "1"], "/search?q=printer&limit=1"),
    (["binds", "c_root"], "/directives/c_root/binds"),
    (["binds", "op_doors"], "/directives/op_doors/binds"),
]


@pytest.fixture
def no_judge(monkeypatch: pytest.MonkeyPatch) -> Callable[[], int]:
    """Counts the judge clients that are constructed; constructing one also fails."""
    made: list[str] = []

    def refuse(*args: Any, **kwargs: Any) -> None:
        made.append("client")
        raise AssertionError("a read constructed a judge client")

    monkeypatch.setattr("anthropic.Anthropic.__init__", refuse)
    monkeypatch.setattr("strata.scope_manager.ScopeManager.__init__", refuse)
    return lambda: len(made)


@pytest.mark.parametrize(("command", "route"), READS)
def test_the_command_and_the_route_give_the_same_json_with_no_judge(
    world: Any,
    capsys: pytest.CaptureFixture[str],
    no_judge: Callable[[], int],
    command: list[str],
    route: str,
) -> None:
    _sessions(world).record_read("s_now", "g_till", now=datetime.now(UTC))
    with TestClient(create_app(settings=get_settings())) as http:
        response = http.get(route)
    assert response.status_code == 200
    capsys.readouterr()
    assert main([*command, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == response.json()
    assert main(command) == 0  # and it prints for a person too
    assert capsys.readouterr().out.strip()
    assert no_judge() == 0


async def test_measuring_a_read_asks_no_judge(world: Any, no_judge: Callable[[], int]) -> None:
    await _agent_answer(world, "g_site")
    assert main(["perspective", "g_site", "--sizes"]) == 0
    assert no_judge() == 0


def test_the_reads_write_nothing(world: Any) -> None:
    before, rows = tree_bytes(world.root / "summaries"), list(world.store._conn.iterdump())
    for scope in SCOPES:
        knowledge(scope, **_kw(world))
    search("printer", **_kw(world))
    search("card", **_kw(world))
    binds("c_root", **_kw(world))
    _counts(world)
    assert tree_bytes(world.root / "summaries") == before
    assert list(world.store._conn.iterdump()) == rows


@pytest.mark.parametrize(
    ("command", "route"),
    [
        (["knowledge", "g_nowhere"], "/scopes/g_nowhere/knowledge"),
        (["search", "printer", "--scope", "g_nowhere"], "/search?q=printer&scope=g_nowhere"),
        (["binds", "c_nothing"], "/directives/c_nothing/binds"),
        (["perspective", "g_nowhere", "--sizes"], "/scopes/g_nowhere/perspective"),
    ],
)
def test_what_does_not_exist_is_refused(
    world: Any, capsys: pytest.CaptureFixture[str], command: list[str], route: str
) -> None:
    with TestClient(create_app(settings=get_settings())) as http:
        assert http.get(route).status_code == 404
    capsys.readouterr()
    assert main([*command, "--json"]) == 1
    printed = capsys.readouterr()
    assert printed.out == "" and "There is no" in printed.err


@pytest.mark.parametrize("route", [route for _, route in READS])
def test_the_new_routes_are_behind_the_consoles_request_checks(world: Any, route: str) -> None:
    token = "k" * 43
    guarded = protect_console(create_app(settings=get_settings()), token=token)
    allowed = {"authorization": f"Bearer {token}"}
    with TestClient(guarded, base_url="http://127.0.0.1:8000") as http:
        assert http.get(route).status_code == 401
        assert http.get(route, headers={**allowed, "host": "evil.example"}).status_code == 403
        cross_site = {**allowed, "sec-fetch-site": "cross-site", "origin": "http://evil.example"}
        assert http.get(route, headers=cross_site).status_code == 403
        assert http.get(route, headers=allowed).status_code == 200


def test_the_printed_text_says_what_the_answer_says(
    world: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    def printed(*command: str) -> str:
        capsys.readouterr()
        assert main(list(command)) == 0
        return capsys.readouterr().out

    held = printed("knowledge", "g_till")
    assert "(also about receipts)" in held and "(Source not recorded)" in held
    found = printed("search", "card", "--scope", "g_site")
    assert "from g_org" in found and "Never store [card] numbers." in found
    assert "declined" in printed("search", "blue")
    assert "Nothing matches 'zebra'" in printed("search", "zebra")
    bound = printed("binds", "op_doors")
    assert "set by the operator in g_shop" in bound and "Binds 3 scope(s)" in bound
    sizes = printed("perspective", "g_site", "--sizes")
    assert "tokens (est.)" in sizes and "Tokens are an estimate" in sizes


def test_reading_the_record_once_is_enough_for_many_scopes(world: Any) -> None:
    """``CachedSummaries`` gives the composition what the store gives it."""
    cached = scope_reads.CachedSummaries(world.summaries)
    for scope in SCOPES:
        assert compose_perspective(
            scope, fleet=world.fleet, summary_store=cached
        ) == compose_perspective(scope, fleet=world.fleet, summary_store=world.summaries)
