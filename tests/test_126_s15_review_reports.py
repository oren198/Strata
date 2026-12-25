"""S15: what the review pass found about a scope's own rules, on its panel and in Needs you."""

from __future__ import annotations

import shutil
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient

from strata import review_pass as rp
from strata.__main__ import main
from strata.app import create_app
from strata.console_guard import protect_console
from strata.settings import get_settings
from tests.test_126_real_answers_pages import OPEN
from tests.test_126_s8_actions import _env
from tests.test_console_graph_shell import _node
from tests.v121_126_support import World
from tests.v124_s7_support import put_rules, rule

URL = "http://127.0.0.1:8000"
ONE = "g_org: 1 rule was accepted but is in no summary and was never retired. Please look."
THREE = "g_org: 3 rules were accepted but are in no summary and were never retired. Please look."


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    w = World(tmp_path)
    _env(monkeypatch, tmp_path, tmp_path / "fleet.yaml", str(tmp_path / "strata.db"),
         str(tmp_path / "summaries"))  # fmt: skip
    put_rules(w, "g_org", [])
    yield w
    w.close()
    get_settings.cache_clear()


@pytest.fixture
def http(world: World) -> Iterator[TestClient]:
    with TestClient(protect_console(create_app()), base_url=URL) as client:
        yield client


def _accept(w: World, rule_id: str, *, how: str = "") -> None:
    """A rule the judge accepted that no summary holds. *how* as ``append`` is what makes the
    attention list report it as a missing directive too."""
    w.store._conn.execute(
        "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
        "contributor_scope_id, contributor_session_id, contributor_ts) "
        "VALUES (?, 'g_org', ?, 'directive', 'g_org', 's_1', 't')",
        (rule_id, f"Rule {rule_id}."),
    )
    notes = f"[accept_as_directive; append {rule_id}] ok" if how == "append" else "seeded"
    w.store.record_judgment(
        contribution_id=rule_id, decision="accept_as_directive", judged_by="m", notes=notes
    )


def _wait(w: World) -> None:
    """A note no judge has looked at since long ago: the pass reports it as stuck."""
    w.store._conn.execute(
        "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
        "contributor_scope_id, contributor_session_id, contributor_ts, created_at) "
        "VALUES ('c_wait', 'g_org', 'Waiting.', 'context', 'g_org', 's_1', 't', "
        "'2026-01-01 10:00:00')"
    )
    w.store._conn.commit()


def _pass(w: World) -> None:
    rp.run(w.store, w.fleet, w.summaries, config_path=None)


def _lines(http: TestClient) -> list[dict[str, Any]]:
    return [i for i in http.get("/attention").json()["items"] if i["kind"] == "lost_rule"]


def _seen(http: TestClient) -> None:
    (line,) = _lines(http)
    done = http.post("/attention/act", json={"fingerprint": line["fingerprint"], "action": "seen"})
    assert done.status_code == 200, done.text


def _panel(http: TestClient) -> list[dict[str, Any]]:
    return http.get("/scopes/g_org/review-reports").json()["reports"]


def test_the_route_gives_every_field(world: World, http: TestClient) -> None:
    _accept(world, "c_a")
    _wait(world)
    _pass(world)
    _pass(world)  # files each open finding again

    reports = _panel(http)

    by_kind = {r["kind"]: r for r in reports}
    assert set(by_kind) == {"lost_rule", "stuck_item"} and len(reports) == 4
    lost = by_kind["lost_rule"]
    assert lost["item_ids"] == ["c_a"] and lost["items"] == [{"id": "c_a", "text": "Rule c_a."}]
    assert lost["reason"].startswith("admitted by the record")
    assert lost["created_at"] and lost["fingerprint"] and lost["id"].startswith("rr_")
    assert by_kind["stuck_item"]["items"] == [{"id": "c_wait", "text": "Waiting."}]


def test_an_unknown_scope_is_404_and_a_quiet_one_is_empty(world: World, http: TestClient) -> None:
    assert http.get("/scopes/g_none/review-reports").status_code == 404
    assert http.get("/scopes/g_web/review-reports").json() == {"reports": []}


def test_the_perspective_and_the_route_agree(world: World, http: TestClient) -> None:
    _accept(world, "c_a")
    _pass(world)

    seen = rp.reports_block(world.store, "g_org")["items"]

    keys = ("id", "kind", "created_at", "reason", "item_ids")
    assert seen == [{k: r[k] for k in keys} for r in _panel(http)]


def test_needs_you_has_one_line_for_a_scope(
    world: World, http: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    for n in ("a", "b", "c"):
        _accept(world, f"c_{n}")
    _wait(world)
    _pass(world)
    _pass(world)

    (line,) = _lines(http)

    assert line["what"] == THREE and line["scope_id"] == "g_org"
    assert all(i["kind"] != "stuck_item" for i in http.get("/attention").json()["items"])
    assert main(["attention"]) == 0
    assert THREE in capsys.readouterr().out


def test_seen_holds_until_a_rule_that_was_not_in_it(world: World, http: TestClient) -> None:
    _accept(world, "c_a")
    _pass(world)
    assert [i["what"] for i in _lines(http)] == [ONE]

    _seen(http)
    assert _lines(http) == []
    _pass(world)
    assert _lines(http) == []
    _accept(world, "c_b")
    _pass(world)
    assert len(_lines(http)) == 1


def test_the_command_shown_marks_it_seen(world: World, http: TestClient) -> None:
    _accept(world, "c_a")
    _pass(world)
    (line,) = _lines(http)
    (act,) = [a for a in line["actions"] if a.get("run") == "seen"]

    assert act["cli"] == "strata operator attention settle c_a --reason Seen"
    assert main(act["cli"].split()[1:]) == 0
    assert _lines(http) == []


def test_only_the_newest_seen_counts(world: World, http: TestClient) -> None:
    _accept(world, "c_a")
    _accept(world, "c_b")
    _pass(world)
    _seen(http)  # a and b
    put_rules(world, "g_org", [rule("c_b", "Rule c_b.", "g_org")])
    _accept(world, "c_c")
    _pass(world)
    _seen(http)  # a and c: b is back in the summary
    put_rules(world, "g_org", [])
    _pass(world)

    assert len(_lines(http)) == 1


def test_a_rule_that_was_seen_and_comes_back_is_not_new(world: World, http: TestClient) -> None:
    _accept(world, "c_a")
    _accept(world, "c_b")
    _pass(world)
    _seen(http)  # a and b
    put_rules(world, "g_org", [rule("c_b", "Rule c_b.", "g_org")])
    _pass(world)  # reports a
    put_rules(world, "g_org", [])
    _pass(world)  # reports a and b

    assert _lines(http) == []


def test_missing_directives_are_not_counted_a_second_time(world: World, http: TestClient) -> None:
    _accept(world, "c_listed", how="append")
    _pass(world)
    assert _lines(http) == [] and len(_panel(http)) == 1

    _accept(world, "c_a")
    _pass(world)

    (line,) = _lines(http)
    assert line["ids"] == ["c_a"]
    assert line["what"] == (
        "g_org: 1 more rule was accepted but is in no summary and was never retired "
        "(not counted under 'missing directives'). Please look."
    )
    assert len({r["fingerprint"] for r in _panel(http)}) == 2


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_page_shows_the_line_and_the_panel_section(world: World) -> None:
    for n in range(7):
        _accept(world, f"c_{n}")
    _pass(world)
    _pass(world)  # each finding is filed twice, and shown once
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(protect_console(create_app()), port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(500):
        if server.started:
            break
        time.sleep(0.01)

    out = _node(
        OPEN
        + """
        await page.click(page.one(".shell-top .ds-needs-you"));
        const line = '[data-item="lost_rule"]', part = '[data-part="review-reports"]';
        await page.until(() => page.all(line).length > 0, "the line");
        const said = page.text(line);
        const button = (within, name) =>
          page.all(within + " button").find((b) => b.textContent === name);
        await page.click(button(line, "See them"));
        await page.until(() => page.all(part + " li").length > 0, "the section");
        const first = page.all(part + " li").length;
        await page.click(button(part, "Show all 7"));
        const shown = { line: said, first, all: page.all(part + " li").length,
          text: page.text(part) };
        await page.click(button(part, "c_3"));
        await page.until(() => asked.some(([path]) => path === "/history/c_3"), "its history");
        return { ...shown, asked };
        """,
        base=f"http://127.0.0.1:{port}",
    )
    server.should_exit = True
    thread.join(timeout=10)

    assert "7 rules were accepted" in out["line"]
    assert (out["first"], out["all"]) == (5, 7)
    for words in (
        "The review pass found",
        "This scope's agents handle these reports.",
        "Accepted but in no summary and never retired",
        "Rule c_3.",
    ):
        assert words in out["text"]
    assert "undefined" not in out["text"] and "Invalid Date" not in out["text"]
    assert [a for a in out["asked"] if a[1] != 200] == []


@pytest.mark.parametrize(("found", "words"), [(1, "1 thing"), (2, "2 things")], ids=["one", "more"])
def test_the_alert_says_how_many_things_to_check(
    world: World, http: TestClient, found: int, words: str
) -> None:
    for n in range(found):
        _accept(world, f"c_{n}")
    _pass(world)

    said = [i["what"] for i in http.get("/attention").json()["items"] if i["kind"] == "alert"]

    assert said == [f"The last review pass found {words} to check in the fleet's memory."]
