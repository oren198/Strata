"""1.25 B2 (ADR 0021 D1): a verdict carries ``context_ops``, never a rewritten context. A line no
op names is untouched byte for byte; an unknown line id gets one re-ask, then the op is dropped."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata.app import run_contribution
from strata.record_store import ContributorRef
from strata.scope_manager import JUDGE_BATCH_TOOL, JUDGE_TOOL, ScopeManager
from tests.test_scope_manager import _fake_response
from tests.test_v125_note_status import SCOPE, World

CONTEXT = "alpha one\n\n  beta two  \ngamma three"


class Judge:
    """A ScopeManager on a scripted client; each answer sees the call's user text."""

    def __init__(self, world: World, *answers: dict | Callable[[str, str], dict]) -> None:
        self.world = world
        self.answers = list(answers)
        self.calls: list[dict] = []
        client = MagicMock()
        client.messages.create.side_effect = self._respond
        self.manager = ScopeManager(client=client)

    def _respond(self, **kwargs: object) -> MagicMock:
        self.calls.append(kwargs)
        answer = self.answers[min(len(self.calls), len(self.answers)) - 1]
        if callable(answer):
            newest = self.world.store.page_record(scope_id=SCOPE, limit=1).contributions[0].id
            answer = answer(_text(kwargs), newest)
        return _fake_response(answer)

    def contribute(self, content: str, max_words: int = 500) -> str:
        world = self.world
        return run_contribution(
            scope=world.fleet.get_scope(SCOPE),
            stratum=world.fleet.strata[0],
            content=content,
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=ContributorRef(
                scope_id=SCOPE, skill=None, session_id="s1", ts="2026-12-22T00:00:00Z"
            ),
            fleet=world.fleet,
            record_store=world.store,
            summary_store=world.summaries,
            scope_manager=self.manager,
            summary_max_words=max_words,
        ).contribution_id


def _text(kwargs: dict) -> str:
    content = kwargs["messages"][0]["content"]
    return content if isinstance(content, str) else "".join(b.get("text", "") for b in content)


def _admit(*ops: dict, **extra: object) -> dict:
    return {
        "decision": "accept_as_context",
        "reasoning": "A useful note.",
        "directive_ops": [],
        "context_ops": list(ops),
        **extra,
    }


def _seed(world: World) -> dict[str, str]:
    """A three-line context (plus a blank line); returns ``{text: line_id}``."""
    Judge(world, {**_admit(), "context_ops": None, "new_context": CONTEXT}).contribute("seed")
    return {r.text: r.line_id for r in world.store.current_context_lines(SCOPE)}


def _context(world: World) -> str:
    return world.summaries.read(SCOPE).context


def _rows(world: World) -> dict[str, object]:
    return {r.text: r for r in world.store.current_context_lines(SCOPE)}


def _notes(world: World, contribution_id: str) -> str:
    return world.store.get_judgment(contribution_id).notes


@pytest.fixture
def world(tmp_path: Path):  # noqa: ANN201
    w = World(tmp_path)
    w.summaries.attach_snapshots(w.store.snapshot_sink(None))
    yield w
    w.store.close()


@pytest.mark.parametrize("tool", [JUDGE_TOOL, JUDGE_BATCH_TOOL], ids=["single", "batch"])
def test_the_verdict_schema_offers_ops_and_no_rewrite(tool: dict) -> None:
    schema = tool["input_schema"]
    assert "new_context" not in schema["properties"]
    assert "context_sources" not in schema["properties"]
    assert schema["properties"]["context_ops"]["items"]["properties"]["op"]["enum"] == [
        "add",
        "replace",
        "remove",
    ]
    assert "context_ops" in schema["required"]


def test_the_prompt_lists_every_non_blank_line_with_its_id(world: World) -> None:
    ids = _seed(world)
    judge = Judge(world, _admit())
    judge.contribute("another")
    text = _text(judge.calls[0])
    assert "CONTEXT LINES" in text
    for line in ("alpha one", "  beta two  ", "gamma three"):
        assert f"[{ids[line]}] {line}" in text


def test_an_add_leaves_every_other_line_byte_identical(world: World) -> None:
    ids = _seed(world)
    judge = Judge(world, lambda _t, new: _admit({"op": "add", "text": "delta", "rests_on": [new]}))
    note = judge.contribute("delta")
    assert _context(world) == CONTEXT + "\ndelta"
    rows = _rows(world)
    assert rows["delta"].rests_on == [note]
    assert {t: rows[t].line_id for t in ids} == ids


def test_replace_keeps_the_line_id_and_remove_drops_the_line(world: World) -> None:
    ids = _seed(world)
    judge = Judge(
        world,
        lambda _t, new: _admit(
            {"op": "replace", "line_id": ids["  beta two  "], "text": "beta 2", "rests_on": [new]},
            {"op": "remove", "line_id": ids["alpha one"], "reason": "gone"},
        ),
    )
    note = judge.contribute("beta changed")
    assert _context(world) == "beta 2\ngamma three"  # the file trims the leading blank
    rows = _rows(world)
    assert rows["beta 2"].line_id == ids["  beta two  "] and rows["beta 2"].rests_on == [note]
    assert rows["gamma three"].line_id == ids["gamma three"]


def test_a_multi_line_replace_keeps_the_id_on_its_first_line(world: World) -> None:
    ids = _seed(world)
    judge = Judge(
        world,
        lambda _t, new: _admit(
            {"op": "replace", "line_id": ids["gamma three"], "text": "g1\ng2", "rests_on": [new]}
        ),
    )
    note = judge.contribute("gamma split")
    rows = _rows(world)
    assert rows["g1"].line_id == ids["gamma three"] and rows["g2"].line_id != ids["gamma three"]
    assert rows["g1"].rests_on == rows["g2"].rests_on == [note]


@pytest.mark.parametrize("rests_on", [None, [], ["c_not_a_note"]])
def test_an_op_without_known_sources_is_stored_unknown_and_counted(
    world: World, rests_on: list | None
) -> None:
    _seed(world)
    Judge(world, _admit({"op": "add", "text": "delta", "rests_on": rests_on})).contribute("d")
    assert _rows(world)["delta"].rests_on == ["unknown"]
    (event,) = world.store.list_metric_events(kind="context_op_no_sources", scope_id=SCOPE)
    assert event["value"] == 1


def test_an_unknown_line_id_is_asked_once_then_dropped_and_noted(world: World) -> None:
    _seed(world)
    bad = {"op": "remove", "line_id": "l_nope", "reason": "x"}
    judge = Judge(world, _admit(bad, {"op": "add", "text": "delta", "rests_on": []}))
    note = judge.contribute("d")
    assert len(judge.calls) == 2
    reask = str(judge.calls[1]["messages"][-1]["content"])
    assert "Your context_ops name line ids that are not in CONTEXT LINES: l_nope." in reask
    assert _context(world) == CONTEXT + "\ndelta"
    assert "[Dropped context op on unknown line l_nope]" in _notes(world, note)


def test_a_corrected_re_ask_applies_the_corrected_ops(world: World) -> None:
    ids = _seed(world)
    judge = Judge(
        world,
        _admit({"op": "remove", "line_id": "l_nope", "reason": "x"}),
        _admit({"op": "remove", "line_id": ids["alpha one"], "reason": "x"}),
    )
    note = judge.contribute("d")
    assert len(judge.calls) == 2 and "alpha one" not in _context(world)
    assert "Dropped context op" not in _notes(world, note)


def test_no_ops_leaves_the_context_and_its_ids(world: World) -> None:
    ids = _seed(world)
    Judge(world, _admit()).contribute("nothing to add")
    assert _context(world) == CONTEXT
    assert {t: r.line_id for t, r in _rows(world).items()} == ids


def test_a_decline_with_ops_changes_nothing(world: World) -> None:
    _seed(world)
    ops = [{"op": "add", "text": "delta", "rests_on": []}]
    judge = Judge(world, {**_admit(*ops), "decision": "decline"})
    note = judge.contribute("d")
    assert world.store.get_judgment(note).decision == "decline"
    assert _context(world) == CONTEXT


def test_an_old_new_context_answer_is_applied_warned_and_counted(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    _seed(world)
    judge = Judge(world, {**_admit(), "context_ops": None, "new_context": "rewritten"})
    judge.contribute("old shape")
    assert _context(world) == "rewritten"
    assert judge.manager.new_context_fallback_counts == {"applied": 1}
    assert len(world.store.list_metric_events(kind="new_context_fallback", scope_id=SCOPE)) == 2
    assert any("new_context" in r.message for r in caplog.records)


def test_with_both_present_the_ops_win_and_the_rewrite_is_noted(world: World) -> None:
    _seed(world)
    judge = Judge(
        world, _admit({"op": "add", "text": "delta", "rests_on": []}, new_context="rewritten")
    )
    note = judge.contribute("d")
    assert _context(world) == CONTEXT + "\ndelta"
    assert "[Dropped new_context: context_ops was also sent]" in _notes(world, note)


def test_the_output_cap_does_not_depend_on_the_context(tmp_path: Path) -> None:
    caps = []
    for name, lines in (("small", 1), ("large", 200)):
        w = World(tmp_path / name)
        Judge(
            w,
            {
                **_admit(),
                "context_ops": None,
                "new_context": "\n".join(f"w{i}" for i in range(lines)),
            },
        ).contribute("seed", max_words=2000)
        judge = Judge(w, _admit())
        judge.contribute("x", max_words=2000)
        caps.append(judge.calls[0]["max_tokens"])
        w.store.close()
    assert caps[0] == caps[1]
