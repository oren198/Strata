"""1.26 S6c (#281, #291, #227): what left memory is listed, one item's history is readable, scopes
have a start date, and a dropped sentence shows its closest new neighbour with no label."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from strata import history
from strata.app import _judge_and_record, create_app, write_condensed_context
from strata.digest import build_digest, format_digest
from strata.operator import operator_retire
from strata.summary_store import ScopeSummary
from tests.test_125_b2_context_ops import Judge, _admit
from tests.test_125_b2_context_ops import world as world  # noqa: PLC0414 — the fixture
from tests.test_125_b3_line_drops import (
    _condense,
    _condensed,
    _line,
    _pending,
    _words_world,
)
from tests.test_v125_note_status import SCOPE, World

pytestmark = pytest.mark.usefixtures("relation_stub")

OLD = "Backups are retained for 35 days.\nThe loading bay shuts at six."
SWAPPED = "Logs are retained for 35 days."


def _before_125(world: World, context: str = OLD) -> None:
    """A summary written before 1.25: the text, and no context-line rows or lineage."""
    world.summaries.write(
        SCOPE,
        ScopeSummary(
            scope_id=SCOPE, directives=[], context=context, updated_at="2026-09-01T00:00:00Z"
        ),
    )


def _rewrite(context: str) -> dict:
    return {**_admit(), "context_ops": None, "new_context": context}


def _by_judge(world: World, context: str) -> None:
    Judge(world, _rewrite(context)).contribute("a later note")


def _by_refresh(world: World, context: str) -> None:
    _judge_and_record(
        contribution=_pending(world, "refresh"),
        scope=world.fleet.get_scope(SCOPE),
        stratum=world.fleet.strata[0],
        fleet=world.fleet,
        record_store=world.store,
        summary_store=world.summaries,
        scope_manager=Judge(world, _rewrite(context)).manager,
        summary_max_words=500,
        mode="input_change_refresh",
    )


def _by_condense(world: World, context: str) -> None:
    write_condensed_context(
        scope=world.fleet.get_scope(SCOPE),
        current=world.summaries.read(SCOPE),
        new_context=context,
        raw_lineage=[],
        dropped=[],
        judged=[],
        fleet=world.fleet,
        record_store=world.store,
        summary_store=world.summaries,
        summary_max_words=500,
    )


@pytest.mark.parametrize(
    ("write", "remover"),
    [(_by_judge, "judge"), (_by_refresh, "refresh"), (_by_condense, "condense")],
    ids=["judge", "refresh", "condense"],
)
def test_a_paragraph_from_before_125_that_leaves_has_a_row_with_no_guessed_source(
    world: World, write, remover: str
) -> None:
    _before_125(world)
    write(world, "Backups are retained for 35 days.")
    (row,) = world.store.list_context_line_drops(scope_id=SCOPE)
    assert (row["text"], row["rests_on"], row["removed_by"]) == (
        "The loading bay shuts at six.",
        ["unknown"],
        remover,
    )


def test_removals_lists_lines_and_directives_fleet_wide(world: World) -> None:
    world.summaries.attach_directive_drops(world.store.directive_drop_sink())
    rule = Judge(
        world,
        {
            "decision": "accept_as_directive",
            "reasoning": "A rule.",
            "directive_ops": [{"op": "append"}],
            "context_ops": None,
        },
    ).contribute("Always test.")
    operator_retire(
        SCOPE,
        rule,
        reason="no longer",
        record_store=world.store,
        summary_store=world.summaries,
        fleet=world.fleet,
    )
    _before_125(world)
    _by_judge(world, "Backups are retained for 35 days.")
    rows = history.removals(world.store)
    directive = next(r for r in rows if r["kind"] == "directive")
    line = next(r for r in rows if r["kind"] == "context_line")
    assert (directive["id"], directive["text"], directive["removed_by"], directive["reason"]) == (
        rule,
        "Always test.",
        "operator",
        "no longer",
    )
    assert (line["scope_id"], line["text"], line["removed_by"]) == (
        SCOPE,
        "The loading bay shuts at six.",
        "judge",
    )
    assert history.removals(world.store, "g_other") == []
    assert history.removals(world.store, since="2999-01-01") == []
    assert history.removals(world.store, until="2000-01-01") == []
    assert len(history.removals(world.store, since="2000-01-01", until="2999-01-01")) == len(rows)
    with pytest.raises(ValueError, match="Invalid isoformat"):
        history.removals(world.store, since="yesterday")


def test_a_subject_swap_shows_the_neighbour_sentence_and_no_label(world: World) -> None:
    _before_125(world)
    _by_judge(world, f"{SWAPPED}\nThe loading bay shuts at six.")
    (row,) = history.removals(world.store)
    assert row["sentences"] == [
        {"text": "Backups are retained for 35 days.", "closest_new": SWAPPED}
    ]
    shown = json.dumps(row).lower() + history.format_removal(row).lower()
    assert "reworded" not in shown and "absent" not in shown


def test_nothing_is_shown_beside_a_sentence_with_no_close_neighbour(world: World) -> None:
    _before_125(world)
    _by_judge(world, "Backups are retained for 35 days.\nVisitors sign in at reception.")
    (row,) = history.removals(world.store)
    assert row["sentences"] == [{"text": "The loading bay shuts at six.", "closest_new": None}]


def test_the_closeness_needed_is_a_setting(world: World, tmp_path: Path) -> None:
    _before_125(world)
    _by_judge(world, f"{SWAPPED}\nThe loading bay shuts at six.")
    config = tmp_path / "config.toml"
    config.write_text("[memory]\nclosest_sentence_min = 0.95\n", encoding="utf-8")
    (row,) = history.removals(world.store, config_path=config)
    assert row["sentences"][0]["closest_new"] is None


def test_the_history_of_a_retired_directive_is_complete_and_ordered(world: World) -> None:
    world.summaries.attach_directive_drops(world.store.directive_drop_sink())
    rule = Judge(
        world,
        {
            "decision": "accept_as_directive",
            "reasoning": "A rule.",
            "directive_ops": [{"op": "append"}],
            "context_ops": None,
        },
    ).contribute("Always test.")
    operator_retire(
        SCOPE,
        rule,
        reason="no longer",
        record_store=world.store,
        summary_store=world.summaries,
        fleet=world.fleet,
    )
    told = history.history_of(rule, record_store=world.store, summary_store=world.summaries)
    steps = [s["step"] for s in told["steps"]]
    assert steps[:2] == ["sent", "judged"] and "retired" in steps and "dropped" in steps
    assert told["complete"] is True and told["in_summary"] is False
    assert [s["at"] for s in told["steps"]] == sorted(s["at"] for s in told["steps"])


def test_a_drop_nothing_explains_is_a_gap(world: World) -> None:
    note = Judge(
        world, lambda _t, new: _admit({"op": "add", "text": "delta", "rests_on": [new]})
    ).contribute("delta")
    # a write that says nothing about what it removed
    current = world.summaries.read(SCOPE)
    world.summaries.write(SCOPE, current.model_copy(update={"context": "epsilon"}))
    world.store.sync_context_lines(SCOPE, current.version + 1, "epsilon")
    told = history.history_of(note, record_store=world.store, summary_store=world.summaries)
    assert "gap" in [s["step"] for s in told["steps"]]
    assert told["complete"] is False


def test_a_note_acted_on_shows_the_outcome_and_an_unknown_id_is_refused(world: World) -> None:
    note = Judge(
        world, lambda _t, new: _admit({"op": "add", "text": "delta", "rests_on": [new]})
    ).contribute("delta")
    report = world.store.append_contribution(
        scope_id=SCOPE,
        content="I used delta.",
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=world.store.get_contribution(note).contributor,
        acted_on=note,
    )
    told = history.history_of(note, record_store=world.store, summary_store=world.summaries)
    assert [s["ref"] for s in told["steps"] if s["step"] == "outcome"] == [report.id]
    with pytest.raises(history.UnknownItem):
        history.history_of("c_nope", record_store=world.store, summary_store=world.summaries)


def test_a_scope_started_at_its_first_note_is_marked_so(world: World) -> None:
    assert history.scope_starts(world.store, world.fleet) == [
        {"scope_id": SCOPE, "started_at": None, "source": None}
    ]
    note = _pending(world, "first")
    (row,) = history.scope_starts(world.store, world.fleet)
    assert (row["started_at"], row["source"]) == (note.created_at, "first note")


def test_a_scope_added_by_a_fleet_change_starts_at_that_change(world: World) -> None:
    _pending(world, "first")
    act = world.store.append_fleet_structure_act(
        proposal_id=None,
        change_type="add_scope",
        proposer_position="operator",
        approver_position="operator",
        widens_proposer_reach=False,
        changes_proposer_binding=False,
        owner_scope_id=None,
        before_topology={SCOPE: None},
        after_topology={SCOPE: {"parent": None, "references": []}},
    )
    (row,) = history.scope_starts(world.store, world.fleet)
    assert (row["started_at"], row["source"]) == (act.created_at, "fleet change")


def test_the_digest_has_a_removed_section(world: World) -> None:
    _before_125(world)
    _by_judge(world, "Backups are retained for 35 days.")
    report = build_digest(world.store, world.fleet, world.summaries)
    assert [r["text"] for r in report["removals"]] == ["The loading bay shuts at six."]
    text = format_digest(report)
    assert "Removed:" in text and "The loading bay shuts at six." in text


def test_the_cli_and_http_answers_are_equal(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from strata.__main__ import main
    from strata.settings import get_settings

    _before_125(world)
    note = Judge(world, _rewrite(SWAPPED)).contribute("a later note")
    monkeypatch.chdir(world.root)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(world.fleet_path))
    monkeypatch.setenv("STRATA_DB_PATH", world.db_path)
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", world.summaries_dir)
    get_settings.cache_clear()
    pairs = [
        (["removals", "--scope", SCOPE], f"/removals?scope={SCOPE}"),
        (["history", note], f"/history/{note}"),
        (["scope-starts"], "/scope-starts"),
    ]
    with TestClient(create_app(settings=get_settings())) as http:
        for argv, path in pairs:
            capsys.readouterr()
            assert main([*argv, "--json"]) == 0
            printed = json.loads(capsys.readouterr().out)
            assert http.get(path).json() == printed and printed
            assert main(argv) == 0  # the text form
        assert http.get("/history/c_nope").status_code == 404
        assert http.get("/removals?since=yesterday").status_code == 422
    assert main(["history", "c_nope"]) == 1
    assert main(["removals", "--since", "yesterday"]) == 1


def _condensed_before_125(world: World) -> tuple[str, str]:
    """A condense drop as an upgraded store holds it: a ``cd_`` row and no line row."""
    _, note = _words_world(world)
    gone = _line(world, "beta beta beta beta")
    _condense(
        world,
        lambda _t: _condensed({"op": "remove", "line_id": gone, "reason": "x"}, dropped=[note]),
    )
    world.store._conn.execute("DELETE FROM context_line_drops")
    (old,) = world.store.list_condensation_drops(scope_id=SCOPE)
    return old.id, note


def test_a_condense_drop_from_before_125_is_listed(world: World) -> None:
    old, note = _condensed_before_125(world)
    (row,) = history.removals(world.store)
    assert (row["kind"], row["id"], row["removed_by"], row["before_125"]) == (
        "context_line",
        old,
        "condense",
        True,
    )
    sent = world.store.get_contribution(note).content
    assert (row["rests_on"], row["text"], row["note_text"]) == ([note], None, sent)
    assert f"text not recorded (before 1.25); the note as sent: {sent}" in history.format_removal(
        row
    )
    assert row["version"] > 0


def test_each_drop_is_listed_once_when_both_kinds_of_row_exist(world: World) -> None:
    old, _ = _condensed_before_125(world)
    more = "delta delta delta delta"  # over the budget again, so the condenser runs
    Judge(world, lambda _t, new: _admit({"op": "add", "text": more, "rests_on": [new]})).contribute(
        more
    )
    first = _line(world, "alpha alpha alpha alpha")
    (note,) = next(
        r.rests_on for r in world.store.current_context_lines(SCOPE) if r.line_id == first
    )
    _condense(
        world,
        lambda _t: _condensed({"op": "remove", "line_id": first, "reason": "y"}, dropped=[note]),
    )
    # the 1.25 condense wrote both a line row and a cd_ row: only the line row is listed
    assert len(world.store.list_condensation_drops(scope_id=SCOPE)) == 2
    rows = history.removals(world.store)
    assert sorted(r["id"] for r in rows) == sorted([old, first])
    assert [r["before_125"] for r in rows if r["id"] == first] == [False]


def test_a_dropped_sentence_has_no_neighbour_when_a_snapshot_is_gone(world: World) -> None:
    _before_125(world)
    _by_judge(world, f"{SWAPPED}\nThe loading bay shuts at six.")
    (row,) = history.removals(world.store)
    world.store._conn.execute(
        "DELETE FROM summary_snapshots WHERE version = ?", (row["version"] - 1,)
    )
    (row,) = history.removals(world.store)
    assert row["sentences"][0]["closest_new"] is None
