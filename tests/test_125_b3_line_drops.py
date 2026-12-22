"""1.25 B3, context half (ADR 0021 D3): a context line that leaves writes a drop row, a replace
that stops carrying a note does too, and condensing is applied as line ops."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from strata import review
from strata.app import _condense_first, _judge_and_record
from strata.note_status import note_status
from strata.operator import operator_retire
from strata.record_store import ContributorRef
from tests.test_125_b2_context_ops import Judge, _admit, _seed, _text
from tests.test_125_b2_context_ops import world as world  # noqa: PLC0414 — the fixture
from tests.test_v124_2c_held import _hold, _kw
from tests.test_v125_note_status import SCOPE, World
from tests.v121_126_support import World as HeldWorld
from tests.v121_126_support import directive_answer
from tests.v124_2c_support import CondenseWorld


def _drops(world: World) -> list[dict]:
    return world.store.list_context_line_drops(scope_id=SCOPE)


def _rows(world: World) -> dict:
    return {r.text: r for r in world.store.current_context_lines(SCOPE)}


def _add(world: World, content: str, *, sources: list[str] | None = None) -> str:
    """Contribute *content* and add it as a line resting on itself (and *sources*)."""
    return Judge(
        world,
        lambda _t, new: _admit({"op": "add", "text": content, "rests_on": [new, *(sources or [])]}),
    ).contribute(content)


def _line(world: World, text: str) -> str:
    return _rows(world)[text].line_id


def test_a_judge_remove_writes_one_row(world: World) -> None:
    note = _add(world, "delta")
    line = _line(world, "delta")
    remover = Judge(
        world, _admit({"op": "remove", "line_id": line, "reason": "out of date"})
    ).contribute("delta is over")
    (row,) = _drops(world)
    assert (row["line_id"], row["text"], row["removed_by"], row["reason"]) == (
        line,
        "delta",
        "judge",
        "out of date",
    )
    assert row["dropped_ids"] == [note] and row["rests_on"] == [note]
    assert row["ref"] == remover and row["id"].startswith("ld_")


def test_a_replace_that_drops_a_source_writes_a_replaced_row(world: World) -> None:
    note = _add(world, "delta")
    line = _line(world, "delta")
    new = Judge(
        world,
        lambda _t, n: _admit({"op": "replace", "line_id": line, "text": "d2", "rests_on": [n]}),
    ).contribute("delta changed")
    (row,) = _drops(world)
    assert (row["line_id"], row["text"], row["reason"]) == (line, "delta", "replaced")
    assert row["dropped_ids"] == [note]
    assert _rows(world)["d2"].line_id == line and _rows(world)["d2"].rests_on == [new]


def test_a_replace_that_carries_every_source_writes_no_row(world: World) -> None:
    note = _add(world, "delta")
    line = _line(world, "delta")
    Judge(
        world,
        lambda _t, n: _admit(
            {"op": "replace", "line_id": line, "text": "d2", "rests_on": [note, n]}
        ),
    ).contribute("delta more")
    assert _drops(world) == []


def test_an_added_line_and_a_second_sync_write_no_row(world: World) -> None:
    _add(world, "delta")
    summary = world.summaries.read(SCOPE)
    world.store.sync_context_lines(SCOPE, summary.version, summary.context)
    assert _drops(world) == []


def test_a_legacy_rewrite_writes_rows_for_the_lines_that_went(world: World) -> None:
    _seed(world)
    note = Judge(world, {**_admit(), "context_ops": None, "new_context": "alpha one"}).contribute(
        "x"
    )
    rows = _drops(world)
    assert {r["text"] for r in rows} == {"  beta two  ", "gamma three"}
    assert {(r["removed_by"], r["ref"], r["reason"]) for r in rows} == {("judge", note, None)}


def test_a_refresh_remove_is_recorded_as_refresh(world: World) -> None:
    note = _add(world, "delta")
    line = _line(world, "delta")
    remover = Judge(world, _admit({"op": "remove", "line_id": line, "reason": "gone"}))
    _judge_and_record(
        contribution=_pending(world, "refresh"),
        scope=world.fleet.get_scope(SCOPE),
        stratum=world.fleet.strata[0],
        fleet=world.fleet,
        record_store=world.store,
        summary_store=world.summaries,
        scope_manager=remover.manager,
        summary_max_words=500,
        mode="input_change_refresh",
    )
    (row,) = _drops(world)
    assert row["removed_by"] == "refresh" and row["dropped_ids"] == [note]


def test_operator_directive_acts_write_no_context_row(world: World) -> None:
    """Operator and restore writes change directives only: the context is byte-identical."""
    _add(world, "delta")
    directive = Judge(
        world,
        {
            "decision": "accept_as_directive",
            "reasoning": "A rule.",
            "directive_ops": [{"op": "append"}],
            "context_ops": None,
        },
    ).contribute("Always test.")
    before = world.summaries.read(SCOPE).context
    operator_retire(
        SCOPE,
        directive,
        reason="no longer",
        record_store=world.store,
        summary_store=world.summaries,
        fleet=world.fleet,
    )
    assert world.summaries.read(SCOPE).context == before and _drops(world) == []


def test_rows_survive_the_history_pruning(tmp_path: Path) -> None:
    w = World(tmp_path / "w")
    cfg = w.root / "c.toml"
    cfg.write_text("[memory]\ndelta_history_versions = 1\n", encoding="utf-8")
    w.summaries.attach_snapshots(w.store.snapshot_sink(cfg))
    _add(w, "delta")
    line = _line(w, "delta")
    Judge(w, _admit({"op": "remove", "line_id": line, "reason": "x"})).contribute("gone")
    Judge(w, _admit({"op": "add", "text": "e", "rests_on": []})).contribute("e")
    assert [r["text"] for r in _drops(w)] == ["delta"]
    w.store.close()


def test_dropped_by_names_the_line_row(world: World) -> None:
    note = _add(world, "delta")
    Judge(
        world, _admit({"op": "remove", "line_id": _line(world, "delta"), "reason": "x"})
    ).contribute("gone")
    (row,) = _drops(world)
    status = note_status(
        note,
        SCOPE,
        next(
            s
            for s in world.store.list_contribution_states(scope_id=SCOPE)
            if s.contribution_id == note
        ),
        world.store.get_judgment(note),
        record_store=world.store,
        summary_store=world.summaries,
    )
    assert status["in_summary"] is False
    assert (status["dropped_by"], status["dropped_at"]) == (row["id"], row["created_at"])


def _pending(world: World, content: str):  # noqa: ANN202
    return world.store.append_contribution(
        scope_id=SCOPE,
        content=content,
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=ContributorRef(
            scope_id=SCOPE, skill=None, session_id="s1", ts="2026-12-22T00:00:00Z"
        ),
    )


# -- condense --------------------------------------------------------------------------------


def _condense(world: World, make_ops) -> tuple:  # noqa: ANN001
    """Run condense-first over the current context with a scripted condenser."""
    judge = Judge(world, lambda text, _new: make_ops(text))
    judge.manager.config_path = world.root / "condense.toml"
    judge.manager.config_path.write_text("[memory]\ncondense_enabled = true\n", encoding="utf-8")
    _condense_first(
        scope=world.fleet.get_scope(SCOPE),
        fleet=world.fleet,
        record_store=world.store,
        summary_store=world.summaries,
        scope_manager=judge.manager,
        summary_max_words=6,
        contributions=[_pending(world, "the next one")],
    )
    return judge, world.summaries.read(SCOPE)


def _words_world(world: World) -> tuple[str, str]:
    a = _add(world, "alpha alpha alpha alpha")
    b = _add(world, "beta beta beta beta")
    return a, b


def _condensed(*ops: dict, dropped: list[str]) -> dict:
    return {"context_ops": list(ops), "dropped_note_ids": dropped, "reasoning": "fits"}


def test_condense_is_applied_as_ops_and_writes_rows(world: World) -> None:
    a, b = _words_world(world)
    keep, gone = _line(world, "alpha alpha alpha alpha"), _line(world, "beta beta beta beta")
    judge, after = _condense(
        world,
        lambda _t: _condensed({"op": "remove", "line_id": gone, "reason": "stale"}, dropped=[b]),
    )
    sent = _text(judge.calls[0])
    assert f"[{keep}] alpha alpha alpha alpha" in sent
    assert after.context == "alpha alpha alpha alpha" and _line(world, after.context) == keep
    (row,) = _drops(world)
    assert (row["removed_by"], row["reason"], row["dropped_ids"]) == ("condense", "stale", [b])
    assert re.fullmatch(r"cnd_[0-9a-f]+", row["ref"])
    assert any(
        row["ref"] in c.content for c in world.store.page_record(scope_id=SCOPE).contributions
    )
    assert {i for r in _drops(world) for i in r["dropped_ids"]} == {
        d.contribution_id for d in world.store.list_condensation_drops(scope_id=SCOPE)
    }
    assert a not in row["dropped_ids"]


def test_a_dropped_list_that_disagrees_with_the_rows_is_warned_and_the_rows_win(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    a, b = _words_world(world)
    gone = _line(world, "beta beta beta beta")
    _condense(
        world,
        lambda _t: _condensed({"op": "remove", "line_id": gone, "reason": "x"}, dropped=[a]),
    )
    assert [d.contribution_id for d in world.store.list_condensation_drops(scope_id=SCOPE)] == [b]
    assert any("dropped_note_ids" in r.message for r in caplog.records)


def test_an_unknown_id_in_a_condense_is_retried_once_then_dropped(world: World) -> None:
    _, b = _words_world(world)
    gone = _line(world, "beta beta beta beta")
    judge, after = _condense(
        world,
        lambda _t: _condensed(
            {"op": "remove", "line_id": "l_nope", "reason": "x"},
            {"op": "remove", "line_id": gone, "reason": "x"},
            dropped=[b],
        ),
    )
    assert len(judge.calls) == 2 and "l_nope" in str(judge.calls[1]["messages"][-1])
    assert after.context == "alpha alpha alpha alpha"


def test_a_legacy_condense_answer_still_works(world: World) -> None:
    a, b = _words_world(world)
    _, after = _condense(
        world,
        lambda _t: {
            "new_context": "alpha alpha alpha alpha",
            "context_lineage": [{"line": 1, "sources": [a]}],
            "dropped_note_ids": [b],
            "reasoning": "fits",
        },
    )
    assert after.context == "alpha alpha alpha alpha"
    assert [r["dropped_ids"] for r in _drops(world)] == [[b]]


def test_a_condenser_without_context_lines_is_called_as_before(world: World) -> None:
    a, b = _words_world(world)

    class Old:
        config_path = world.root / "condense.toml"

        def __init__(self) -> None:
            self.sent: list[str] = []

        def condense(self, *, user_message, budget, required_lines=(), target=None):  # noqa: ANN001, ANN202
            self.sent.append(user_message)
            return {
                "new_context": "alpha alpha alpha alpha",
                "context_lineage": [{"line": 1, "sources": [a]}],
                "dropped_note_ids": [b],
                "reasoning": "fits",
            }

    Old.config_path.write_text("[memory]\ncondense_enabled = true\n", encoding="utf-8")
    old = Old()
    _condense_first(
        scope=world.fleet.get_scope(SCOPE),
        fleet=world.fleet,
        record_store=world.store,
        summary_store=world.summaries,
        scope_manager=old,
        summary_max_words=6,
        contributions=[_pending(world, "the next one")],
    )
    assert len(old.sent) == 1
    assert world.summaries.read(SCOPE).context == "alpha alpha alpha alpha"


def test_an_approved_held_condense_is_recorded_as_operator(tmp_path: Path) -> None:
    w = CondenseWorld(tmp_path / "w")
    w.seed()
    row = _hold(w)[0]
    review.approve_held_condense(row.id, **_kw(w))
    drops = w.rs.list_context_line_drops(scope_id=row.scope_id)
    assert drops and {d["removed_by"] for d in drops} == {"operator"}
    w.close()


def test_an_approved_held_judgment_is_recorded_as_operator(tmp_path: Path) -> None:
    w = HeldWorld(tmp_path, {"g_org": 1})
    current = w.summaries.read("g_org")
    w.summaries.write("g_org", current.model_copy(update={"context": "old line"}))
    outcome = w.propose(
        {**directive_answer([{"op": "append"}]), "new_context": "new line"},
    )
    review.approve(outcome.contribution_id, operator="oren", **w.kw())
    (drop,) = w.store.list_context_line_drops(scope_id="g_org")
    assert (drop["text"], drop["removed_by"]) == ("old line", "operator")
    w.close()


def test_an_emptied_context_leaves_no_old_line_current(world: World) -> None:
    _add(world, "delta")
    Judge(
        world, _admit({"op": "remove", "line_id": _line(world, "delta"), "reason": "x"})
    ).contribute("gone")
    assert world.summaries.read(SCOPE).context == ""
    assert [r for r in world.store.current_context_lines(SCOPE) if r.text.strip()] == []
    Judge(world, _admit({"op": "add", "text": "e", "rests_on": []})).contribute("e")
    assert len(_drops(world)) == 1


def test_a_note_dropped_before_the_upgrade_still_names_its_old_row(world: World) -> None:
    """History from before 1.25: a ``cd_`` condensation row and no line row."""
    _, b = _words_world(world)
    gone = _line(world, "beta beta beta beta")
    _condense(
        world,
        lambda _t: _condensed({"op": "remove", "line_id": gone, "reason": "x"}, dropped=[b]),
    )
    (old,) = world.store.list_condensation_drops(scope_id=SCOPE)
    world.store._conn.execute("DELETE FROM context_line_drops")  # as an upgraded store has it
    status = note_status(
        b,
        SCOPE,
        next(
            s
            for s in world.store.list_contribution_states(scope_id=SCOPE)
            if s.contribution_id == b
        ),
        world.store.get_judgment(b),
        record_store=world.store,
        summary_store=world.summaries,
    )
    assert old.id.startswith("cd_") and status["dropped_by"] == old.id
