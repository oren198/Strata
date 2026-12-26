"""S20: an accepted note that was allowed to store nothing is not one that left memory."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from strata.app import run_contribution
from strata.history import format_history, history_of
from strata.left_memory import format_left_memory, left_memory
from strata.memory_search import format_search, search
from strata.record_store import ContributorRef
from strata.scope_manager import ScopeManager
from strata.settings import get_settings
from tests.test_126_s6a_attention import _note
from tests.test_126_s9_history_page import _open
from tests.test_scope_manager import _fake_response
from tests.v121_126_support import World

LABEL = "Accepted; nothing was added to memory."
RULE = "Deploy from the release branch."
LINE = "The staging box is slow on Mondays."
REPORT = "I deployed from the release branch and it worked."
AGAIN = "Deploy from the release branch, as I did today."


def _answer(decision: str = "accept_as_context", **extra: Any) -> dict[str, Any]:
    return {
        "decision": decision,
        "reasoning": "ok",
        "directive_ops": [],
        "context_ops": [],
        **extra,
    }


def _send(
    w: World, content: str, answer: dict[str, Any], *, kind: str = "context", acted_on=None
) -> str:
    client = MagicMock()
    client.messages.create.return_value = _fake_response(answer)
    scope = w.fleet.get_scope("g_web")
    outcome = run_contribution(
        scope=scope,
        stratum=next(s for s in w.fleet.strata if s.id == scope.stratum_id),
        content=content,
        proposed_classification=kind,  # type: ignore[arg-type]
        subject=None,
        supersedes=None,
        contributor=ContributorRef(scope_id="g_web", skill=None, session_id="s_1", ts="t"),
        fleet=w.fleet,
        record_store=w.store,
        summary_store=w.summaries,
        scope_manager=ScopeManager(client=client),
        summary_max_words=500,
        acted_on=acted_on,
    )
    return outcome.contribution_id


def _rule(w: World) -> str:
    return _send(
        w, RULE, _answer("accept_as_directive", directive_ops=[{"op": "append"}]),
        kind="directive",
    )  # fmt: skip


def _rewrite(decision: str, context: str) -> dict[str, Any]:
    return {"decision": decision, "reasoning": "ok", "directive_ops": [], "new_context": context}


def _report(w: World, rule_id: str, *, adds: str | None = None) -> str:
    answer = _answer("held") if adds is None else _rewrite("held", adds)
    return _send(w, REPORT, answer, acted_on=rule_id)


def _views(w: World, note_id: str, query: str) -> tuple[dict, dict, dict]:
    """The note's row of left-memory, its history, and its search result."""
    rows = left_memory(**w.kw())["rows"]
    found = search(query, **w.kw())["record"]
    return (
        next(r for r in rows if r["id"] == note_id),
        history_of(note_id, record_store=w.store, summary_store=w.summaries),
        next(r for r in found if r["id"] == note_id),
    )


def _is_not_added(w: World, note_id: str, query: str, note: str) -> None:
    row, history, result = _views(w, note_id, query)
    assert (row["state"], row["state_note"]) == ("not_added", note)
    assert (result["state"], result["state_note"]) == ("not_added", note)
    last = history["steps"][-1]
    assert (last["step"], last["reason"]) == ("not_added", f"{LABEL} {note}".strip())
    assert history["complete"]
    assert not [s for s in history["steps"] if s["step"] == "gap"]
    counts = left_memory(**w.kw())["counts"]
    assert (counts["removed"], counts["not_added"]) == (0, 1)
    printed = format_left_memory(left_memory(**w.kw()))
    assert LABEL in printed and "no removal is on record" not in printed
    assert f"{LABEL[:-1]}: 1" in printed.splitlines()[0] and ".:" not in printed
    assert LABEL in format_history(history) and "Incomplete" not in format_history(history)
    assert LABEL in format_search(search(query, **w.kw()))


def _is_as_before(w: World, note_id: str, query: str) -> None:
    row, history, result = _views(w, note_id, query)
    assert (row["state"], row["removed_by"]) == ("removed", None)
    assert result["state"] == "no_longer_held"
    assert not history["complete"] and history["steps"][-1]["step"] == "gap"
    assert "no removal is on record" in format_left_memory(left_memory(**w.kw()))
    assert "Incomplete" in format_history(history)
    assert "accepted, no longer in memory" in format_search(search(query, **w.kw()))


@pytest.fixture
def world(tmp_path: Path, relation_stub: dict[str, str]) -> Iterator[World]:
    w = World(tmp_path)
    yield w
    w.close()


def test_a_report_that_added_nothing(world: World) -> None:
    rule_id = _rule(world)
    note_id = _report(world, rule_id)
    _is_not_added(world, note_id, "it worked", f"It reports on {rule_id}.")


def test_a_note_that_was_already_held(world: World) -> None:
    _send(world, LINE, _answer(context_ops=[{"op": "add", "text": LINE}]))
    note_id = _send(world, LINE, _answer())
    _is_not_added(world, note_id, "staging box", f'Already held: "{LINE}".')


def test_an_admit_filed_as_not_stored(world: World) -> None:
    _note(world, "c_ns", "Stamp the forms.", decision="accept_as_context")
    (judged,) = world.store._conn.execute(
        "SELECT id FROM judgments WHERE contribution_id = 'c_ns'"
    ).fetchone()
    world.store._conn.execute(
        "UPDATE judgments SET created_at = datetime('now') WHERE contribution_id = 'c_ns'"
    )
    world.store._conn.execute(
        "INSERT INTO pending_notices (id, scope_id, kind, contribution_id, judgment_id, reason) "
        "VALUES ('pn_1', 'g_web', 'not_stored', 'c_ns', ?, 'withheld')",
        (judged,),
    )
    world.store._conn.commit()
    _is_not_added(world, "c_ns", "Stamp the forms", "")


def test_a_report_whose_line_later_left_is_still_removed(world: World) -> None:
    note_id = _report(world, _rule(world), adds=AGAIN)
    _send(world, LINE, _rewrite("accept_as_context", LINE))

    rows = left_memory(**world.kw())["rows"]
    row = next(r for r in rows if r["rests_on"] == [note_id])
    assert (row["state"], row["removed_by"]) == ("removed", "judge")
    history = history_of(note_id, record_store=world.store, summary_store=world.summaries)
    assert "dropped" in [s["step"] for s in history["steps"]]
    assert LABEL not in format_history(history)


_DROP_ROWS = {
    "line": "INSERT INTO context_line_drops (id, scope_id, line_id, text, rests_on, dropped_ids, "
    "version, removed_by, created_at) VALUES ('ld_1', 'g_web', 'l_1', 'x', '[]', "
    "json_array(?), 1, 'judge', datetime('now'))",
    "condensation": "INSERT INTO condensation_drops (id, scope_id, summary_version, "
    "contribution_id, state_at_drop, words_before, words_after, budget) "
    "VALUES ('cd_1', 'g_web', 1, ?, 'unexamined', 2, 1, 1)",
}


@pytest.mark.parametrize("table", _DROP_ROWS)
def test_a_note_that_a_drop_row_names_is_not_called_never_added(world: World, table: str) -> None:
    note_id = _report(world, _rule(world))
    world.store._conn.execute(_DROP_ROWS[table], (note_id,))
    world.store._conn.commit()
    rows = left_memory(**world.kw())["rows"]
    assert "not_added" not in [r["state"] for r in rows]
    history = history_of(note_id, record_store=world.store, summary_store=world.summaries)
    assert "not_added" not in [s["step"] for s in history["steps"]]
    (result,) = [r for r in search("it worked", **world.kw())["record"] if r["id"] == note_id]
    assert result["state"] == "no_longer_held"


@pytest.mark.parametrize("seen", ["2999-01-01 00:00:00", None], ids=["judged before", "no row"])
def test_a_judgment_from_before_drops_were_written(world: World, seen: str | None) -> None:
    note_id = _report(world, _rule(world))
    if seen is None:
        world.store._conn.execute("DELETE FROM engine_versions")
    else:
        world.store._conn.execute("UPDATE engine_versions SET first_seen_at = ?", (seen,))
    world.store._conn.commit()
    _is_as_before(world, note_id, "it worked")


def test_an_ordinary_note_that_is_missing_keeps_todays_words(world: World) -> None:
    _note(world, "c_lost", "Tag every build.", decision="accept_as_context")
    world.store._conn.execute(
        "UPDATE judgments SET created_at = datetime('now') WHERE contribution_id = 'c_lost'"
    )
    world.store._conn.commit()
    _is_as_before(world, "c_lost", "Tag every build")


def test_a_file_edited_by_hand_keeps_todays_words(world: World) -> None:
    """The report's line was deleted by hand, so no row records it: the file and the stored lines
    disagree, and the note must not be called one that never got in."""
    note_id = _report(world, _rule(world), adds=AGAIN)
    summary = world.summaries.read("g_web")
    world.summaries.write("g_web", summary.model_copy(update={"context": ""}))
    version = world.summaries.read("g_web").version
    assert [x.text for x in world.store.context_lines_at("g_web", version)] != [""]
    _is_as_before(world, note_id, "it worked")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_pages_say_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relation_stub: dict[str, str]
) -> None:
    world = World(tmp_path)
    rule_id = _rule(world)
    _report(world, rule_id)
    world.close()
    for shop in _open(tmp_path, monkeypatch):
        history = shop.history(
            """const list_ = list(); const row_ = cells()[0]; await row(row_[3].slice(0, 20));
            const chips = page.all(".ds-chips button").map((b) => b.textContent);
            return { chips, list: list_, row: row_, item: panel() };"""
        )
        found = shop.page(
            """await page.set(page.one(".shell-search"), "it worked");
            await page.until(() => !page.text(".ds-panel").includes("Loading"), "the results");
            await idle();
            return page.text(".ds-panel");"""
        )
    get_settings.cache_clear()

    assert "Nothing added 1" in history["chips"] and history["row"][2].startswith("Nothing added")
    assert LABEL not in history["row"][2]
    assert history["row"][4].startswith(f"{LABEL} It reports on {rule_id}.")
    assert "Removed" not in history["row"][2] and "no act records why" not in history["list"]
    assert LABEL in history["item"] and f"It reports on {rule_id}." in history["item"]
    assert "not recorded" not in history["item"]
    assert f"{LABEL} It reports on {rule_id}." in found
    assert "no longer in memory" not in found
