"""S14b: a replaced directive in the removals names its replacement and the reason."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from strata import attention_actions, history
from strata.__main__ import main
from strata.app import create_app
from strata.attention_actions import Context
from strata.console_guard import protect_console
from strata.settings import get_settings
from tests.test_126_s8_actions import _env
from tests.v121_126_support import World, directive_answer
from tests.v124_s7_support import put_rules, rule

URL = "http://127.0.0.1:8000"


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    w = World(tmp_path)
    w.summaries.attach_directive_drops(w.store.directive_drop_sink())  # as the engine's stores do
    _env(monkeypatch, tmp_path, tmp_path / "fleet.yaml", str(tmp_path / "strata.db"),
         str(tmp_path / "summaries"))  # fmt: skip
    put_rules(w, "g_org", [rule("c_x", "Work at the dock.", "g_org")])
    w.store._conn.execute(
        "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
        "contributor_scope_id, contributor_session_id, contributor_ts) "
        "VALUES ('c_x', 'g_org', 'Work at the dock.', 'directive', 'g_org', 's_1', 't')"
    )
    w.store._conn.commit()
    yield w
    w.close()
    get_settings.cache_clear()


def _served(path: str) -> Any:  # noqa: ANN401
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        return http.get(path).json()


def test_an_operator_replace_shows_the_new_directive_and_the_reason(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        done = http.post(
            "/scopes/g_org/directives/c_x/supersede",
            json={"content": "Work at the dock at night.", "reason": "night work only"},
        )
    assert done.status_code == 200, done.text

    (row,) = [r for r in _served("/removals")["removals"] if r["id"] == "c_x"]
    steps = _served("/history/c_x")["steps"]

    (superseded,) = [s for s in steps if s["step"] == "superseded"]
    (said,) = [s for s in steps if s.get("action") == "replace_directive"]
    assert (row["replaced_by"], row["reason"]) == (superseded["ref"], said["reason"])
    assert row["reason"] == "night work only"
    assert main(["removals"]) == 0
    assert (
        f"replaced by you, the operator, with {superseded['ref']}: night work only"
        in capsys.readouterr().out
    )
    (left,) = [r for r in _served("/left-memory")["rows"] if r["id"] == "c_x"]
    assert (left["replaced_by"], left["reason"]) == (row["replaced_by"], row["reason"])


def test_an_agents_replacement_is_named_and_has_no_reason(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    result = world.propose(
        directive_answer([{"op": "supersede", "id": "c_x"}, {"op": "append"}]), supersedes="c_x"
    )

    (row,) = [r for r in history.removals(world.store) if r["id"] == "c_x"]

    new = result.contribution_id
    assert (row["id"], row["replaced_by"], row["reason"]) == ("c_x", new, None)
    assert f"replaced by an agent of g_org, with {new}\n" in history.format_removal(row)


def test_a_retirement_is_as_it_was(world: World) -> None:
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        http.post("/scopes/g_org/directives/c_x/retire", json={"reason": "The dock is shut."})

    (row,) = [r for r in _served("/removals")["removals"] if r["id"] == "c_x"]

    assert "replaced_by" not in row and row["reason"] == "The dock is shut."
    assert "replaced by" not in history.format_removal(row)


def test_use_sent_text_names_the_replacement_it_made(world: World) -> None:
    action = {
        "run": "use_sent_text",
        "needs": ("reason",),
        "args": {"scope_id": "g_org", "directive_id": "c_x", "content": "Work at the dock."},
    }
    item = {"fingerprint": "f", "kind": "text_differs", "scope_id": "g_org", "ids": ["c_x"],
            "actions": [action]}  # fmt: skip
    context = Context(world.fleet, world.store, world.summaries, None, 500, lambda: None, 5, 10)

    attention_actions.perform(
        [item], "f", "use_sent_text", reason="my own words", days=None, context=context
    )

    (row,) = [r for r in history.removals(world.store) if r["id"] == "c_x"]
    assert row["reason"] == "my own words"
    assert row["replaced_by"] in world.store.list_attention_acts("c_x")[-1]["ids"]


def test_the_reason_of_an_older_replacement_stays_with_it(world: World) -> None:
    world.store.record_attention_act(
        action="use_sent_text", kind="text_differs", scope_id="g_org",
        ids=["c_x", "c_older"], actor="operator", reason="an older one",
    )  # fmt: skip
    world.propose(
        directive_answer([{"op": "supersede", "id": "c_x"}, {"op": "append"}]), supersedes="c_x"
    )

    (row,) = [r for r in history.removals(world.store) if r["id"] == "c_x"]

    assert row["reason"] is None


def test_the_removals_of_a_large_store_answer_quickly(world: World) -> None:
    """300 replaced directives among 9,000 notes.

    Alone on this machine: 0.15 s (25 s with one read per row)."""
    conn = world.store._conn
    for n in range(9000):
        replaces = f"c_{n - 1}" if n % 30 == 1 else None
        conn.execute(
            "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
            "supersedes, contributor_scope_id, contributor_session_id, contributor_ts) "
            "VALUES (?, 'g_org', 'A rule.', 'directive', ?, 'g_org', 's_1', 't')",
            (f"c_{n}", replaces),
        )
        conn.execute(
            "INSERT INTO judgments (id, contribution_id, decision, judged_by, notes) "
            "VALUES (?, ?, 'accept_as_directive', 'm', 'ok')",
            (f"j_{n}", f"c_{n}"),
        )
    conn.commit()
    world.store.append_directive_drops(
        scope_id="g_org",
        summary_version=1,
        drops=[(f"c_{n}", "supersede", f"c_{n + 1}") for n in range(0, 9000, 30)],
    )

    started = time.monotonic()
    rows = _served("/removals")["removals"]
    took = time.monotonic() - started

    named = [r for r in rows if r.get("replaced_by") and r["id"] != "c_x"]
    assert len(named) == 300 and named[0]["replaced_by"].startswith("c_")
    assert took < 3.0, took
