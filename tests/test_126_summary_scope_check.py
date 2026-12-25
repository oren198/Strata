"""#282: a summary line that names a fleet scope none of its source notes names is flagged."""

from __future__ import annotations

import shutil
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata.app import _judge_and_record
from strata.attention import attention_items
from strata.migrator import run_migrations
from strata.publication import PublishedItem, _write_publication
from strata.record_store import ContributorRef, RecordStore
from strata.scope_manager import ScopeManager
from tests.test_scope_manager import _fake_response
from tests.v121_126_support import World

pytestmark = pytest.mark.usefixtures("relation_stub")

FLAG = "summary_line_unsourced_scope"
UNCHECKED = "summary_line_scope_unchecked"
MIGRATIONS = Path(__file__).resolve().parents[1] / "src" / "strata" / "_migrations"
NOTE = "Dana capped the staging pool at 40 connections."
ADDS = "Dana (g_api) capped the staging pool at 40 connections."


def _write(
    w: World,
    note: str,
    line: str,
    *,
    rests_on: str | None = None,
    by: str = "g_web",
    declares: list[str] | None = None,
) -> str:
    """Judge *note* into g_web with *line* added to its context; returns the note's id."""
    cid = w.store.append_contribution(
        scope_id="g_web",
        content=note,
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=ContributorRef(
            scope_id=by, skill=None, session_id="s", ts="2026-12-22T00:00:00Z"
        ),
    ).id
    client = MagicMock()
    client.messages.create.return_value = _fake_response(
        {
            "decision": "accept_as_context",
            "reasoning": "A fact.",
            "directive_ops": [],
            "context_sources": declares or [],
            "context_ops": [{"op": "add", "text": line, "rests_on": [rests_on or cid]}],
        }
    )
    scope = w.fleet.get_scope("g_web")
    _judge_and_record(
        contribution=w.store.get_contribution(cid),
        scope=scope,
        stratum=next(s for s in w.fleet.strata if s.id == scope.stratum_id),
        fleet=w.fleet,
        record_store=w.store,
        summary_store=w.summaries,
        scope_manager=ScopeManager(client=client),
        summary_max_words=500,
    )
    return cid


def _events(w: World, kind: str) -> list[tuple[float, str]]:
    return w.store._conn.execute(  # noqa: SLF001
        "SELECT value, detail FROM metrics_events WHERE kind = ?", (kind,)
    ).fetchall()


def _items(w: World, config: Path | None = None) -> list[dict]:
    items = attention_items(w.store, w.summaries, w.fleet, config_path=config)
    return [i for i in items if i["kind"] == FLAG]


def test_a_line_adding_a_scope_its_source_does_not_name_is_flagged(tmp_path: Path) -> None:
    w = World(tmp_path)
    _write(w, NOTE, ADDS)
    assert ADDS in w.summaries.read("g_web").context
    ((_value, detail),) = _events(w, FLAG)
    assert '"g_api"' in detail and '"version"' in detail and '"line"' in detail
    (item,) = _items(w)
    (line,) = [x for x in w.store.current_context_lines("g_web") if x.text == ADDS]
    assert (item["scope_id"], item["ids"], item["group"]) == ("g_web", [line.line_id], "waiting")
    assert "g_api" in item["what"]


@pytest.mark.parametrize(
    ("note", "line"),
    [
        ("Dana from g_api capped the pool.", "Dana (g_api) capped the pool."),
        (NOTE, "g_web caps the staging pool at 40 connections."),
        (NOTE, "The Api team and Org agreed a cap of 40."),
        (NOTE, "The g_api_v2 pool and xg_org are capped."),
    ],
    ids=["named-by-source", "own-id", "scope-names", "not-a-whole-token"],
)
def test_nothing_is_flagged(tmp_path: Path, note: str, line: str) -> None:
    w = World(tmp_path)
    _write(w, note, line)
    assert _events(w, FLAG) == [] and _items(w) == []


def test_a_line_with_unknown_sources_is_counted_not_checked(tmp_path: Path) -> None:
    w = World(tmp_path)
    _write(w, NOTE, ADDS, rests_on="c_never_shown")
    assert _events(w, FLAG) == []
    assert [value for value, _d in _events(w, UNCHECKED)] == [1.0]


def test_zero_records_and_lists_nothing(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    config = tmp_path / "config.toml"
    config.write_text("[memory]\nsummary_scope_check = 0\n", encoding="utf-8")
    monkeypatch.setattr("strata.memory_settings.project_config_path", lambda: config)
    w = World(tmp_path)
    _write(w, NOTE, ADDS)
    assert _events(w, FLAG) == [] and _events(w, UNCHECKED) == []
    assert _items(w, config) == []


def test_the_summary_written_is_the_same_with_the_check_on_and_off(
    tmp_path: Path,
    monkeypatch,  # noqa: ANN001
) -> None:
    config = tmp_path / "config.toml"
    config.write_text("[memory]\nsummary_scope_check = 0\n", encoding="utf-8")
    written = []
    for name, path in (("on", None), ("off", config)):
        monkeypatch.setattr("strata.memory_settings.project_config_path", lambda p=path: p)
        (tmp_path / name).mkdir()
        w = World(tmp_path / name)
        _write(w, NOTE, ADDS)
        summary = w.summaries.read("g_web")
        written.append((summary.context, summary.version, summary.directives))
    assert written[0] == written[1]


def test_the_item_goes_when_the_line_does(tmp_path: Path) -> None:
    w = World(tmp_path)
    _write(w, NOTE, ADDS)
    assert len(_items(w)) == 1
    summary = w.summaries.read("g_web")
    written = w.summaries.write("g_web", summary.model_copy(update={"context": "Nothing."}))
    w.store.sync_context_lines("g_web", written.version, written.context)
    assert _items(w) == []


def test_the_engines_own_departure_label_is_not_a_scope_the_summary_added(tmp_path: Path) -> None:
    w = World(tmp_path)
    note = "On 4 May we released without the full suite."
    _write(w, note, f"Departure from c_suite (g_org): {note}")
    assert _events(w, FLAG) == [] and _items(w) == []


def test_a_scope_added_after_the_engines_label_is_still_flagged(tmp_path: Path) -> None:
    w = World(tmp_path)
    note = "On 4 May we released without the full suite."
    _write(w, note, f"Departure from c_suite (g_org): {note[:-1]}, as g_api asked.")
    ((_value, detail),) = _events(w, FLAG)
    assert '"g_api"' in detail and '"g_org"' not in detail


def test_a_line_with_unknown_sources_that_names_no_other_scope_is_not_counted(
    tmp_path: Path,
) -> None:
    w = World(tmp_path)
    _write(w, NOTE, "g_web capped the pool.", rests_on="c_never_shown")
    assert _events(w, UNCHECKED) == []


def test_the_scope_that_contributed_a_source_note_is_present(tmp_path: Path) -> None:
    w = World(tmp_path)
    _write(w, NOTE, "g_api reports the pool is capped at 40.", by="g_api")
    assert _events(w, FLAG) == [] and _items(w) == []


def test_the_scope_that_published_a_source_item_is_present(tmp_path: Path) -> None:
    w = World(tmp_path)
    item = PublishedItem(
        id="c_published",
        kind="context",
        content="The pool is capped at 40.",
        subject=None,
        anchors=[],
        published_at="2026-12-20T00:00:00+00:00",
        origin_scope_id="g_api",
    )
    _write_publication("g_org", [item], summaries_dir=str(w.summaries.summaries_dir))
    # g_web sees what its parent publishes, and the engine keeps a published id as a source only when the verdict declares it
    _write(w, NOTE, "g_org says g_api caps the pool at 40.", rests_on=item.id, declares=[item.id])
    assert _events(w, FLAG) == [] and _events(w, UNCHECKED) == [] and _items(w) == []


def test_an_open_flag_outlives_the_metric_events(tmp_path: Path) -> None:
    w = World(tmp_path)
    _write(w, NOTE, ADDS)
    with w.store._conn:  # noqa: SLF001
        w.store._conn.execute("DELETE FROM metrics_events")  # noqa: SLF001
    (item,) = _items(w)
    assert "g_api" in item["what"]


def test_the_migration_leaves_existing_lines_as_they_are(tmp_path: Path) -> None:
    before = tmp_path / "before"
    before.mkdir()
    for script in MIGRATIONS.glob("*.sql"):
        if script.name < "0048":
            shutil.copy(script, before)
    db = str(tmp_path / "strata.db")
    run_migrations(db, migrations_dir=before)
    store = RecordStore(db)
    store.sync_context_lines("g_web", 1, ADDS)
    lines = store.current_context_lines("g_web")
    assert "0048_summary_scope_flags.sql" in run_migrations(db)
    fresh = RecordStore(db)
    assert fresh.current_context_lines("g_web") == lines
    assert fresh.list_summary_scope_flags() == []
