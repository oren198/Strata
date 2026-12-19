"""Slice 6 (ADR 0020 D7): the judge may tag a directive with an optional ``expires`` field on its
op. It is stored through the existing ``ends:`` line with ``set_by = judge:<id>``; old outputs
parse unchanged; the engine's date lapse leaves a judge tag alone (the pass flags it)."""

from __future__ import annotations

from pathlib import Path

import pytest

from strata.scope_manager import DirectiveOp
from strata.summary_store import ends_line
from tests.v121_126_support import World, directive_answer


@pytest.fixture
def w(tmp_path: Path):  # noqa: ANN201
    world = World(tmp_path)
    yield world
    world.close()


def test_the_op_takes_an_optional_expires() -> None:
    assert DirectiveOp(op="append").expires is None  # an old output parses unchanged
    assert DirectiveOp(op="append", expires="until=2027-01-31").expires == "until=2027-01-31"


def test_a_judge_tagged_until_is_stored_with_a_judge_set_by(w: World) -> None:
    out = w.propose(
        directive_answer([{"op": "append", "expires": "until=2027-01-31"}]),
        content="Freeze deploys through January.",
    )
    (added,) = [d for d in w.summaries.read("g_org").directives if d.id == out.contribution_id]
    assert added.end_condition is not None and added.end_condition.kind == "date"
    assert added.end_condition.until == "2027-01-31"
    assert added.set_by == f"judge:{out.contribution_id}"
    assert added.content == "Freeze deploys through January."  # the text never changes


def test_a_judge_tagged_when_is_a_judged_condition(w: World) -> None:
    out = w.propose(
        directive_answer([{"op": "append", "expires": "when=the audit closes"}]),
        content="Hold all releases.",
    )
    (added,) = [d for d in w.summaries.read("g_org").directives if d.id == out.contribution_id]
    assert added.end_condition is not None and added.end_condition.kind == "judged"
    assert added.end_condition.condition == "the audit closes"
    assert added.set_by.startswith("judge:")


def test_the_tag_is_written_on_the_ends_line(w: World) -> None:
    out = w.propose(
        directive_answer([{"op": "append", "expires": "until=2027-01-31"}]), content="Freeze."
    )
    (added,) = [d for d in w.summaries.read("g_org").directives if d.id == out.contribution_id]
    line = ends_line(added.end_condition, added.set_by)
    assert line is not None and f"set_by=judge:{out.contribution_id}" in line
    text = Path(w.summaries.summaries_dir) / "g_org.md"
    assert f"set_by=judge:{out.contribution_id}" in text.read_text()


def test_a_malformed_expires_is_ignored_not_fatal(w: World) -> None:
    out = w.propose(
        directive_answer([{"op": "append", "expires": "someday soonish"}]), content="A rule."
    )
    (added,) = [d for d in w.summaries.read("g_org").directives if d.id == out.contribution_id]
    assert added.end_condition is None and added.set_by is None
