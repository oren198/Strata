"""A judge's op carrying a line break in its subject, and the evaluator's draft subject, end up as
one clean directive (spec 03a, section 2). A verdict never turns into an error."""

from __future__ import annotations

from pathlib import Path

import pytest

from strata import freshness

from .lost_directive_world import NEW_TEXT, World

BREAKS = ["\n", "\r\n", "\x85", "\u2028", "\x00"]


@pytest.mark.parametrize("br", BREAKS)
def test_an_op_with_a_line_break_in_its_subject_makes_one_clean_directive(tmp_path, br):
    w = World(tmp_path)
    try:
        w.seed()
        w.single([{"op": "append"}], subject=f"release{br}rule")
        summary = w.summaries.read(w.scope_id)
        subjects = [d.subject for d in summary.directives if d.content == NEW_TEXT]
        assert subjects == ["release rule"]
        text = (Path(w.summaries.summaries_dir) / f"{w.scope_id}.md").read_text(encoding="utf-8")
        assert "- subject: release rule\n" in text
    finally:
        w.close()


@pytest.mark.parametrize("br", BREAKS)
def test_a_judge_written_subject_no_longer_reaches_a_directive(tmp_path, br):
    """The twin: a publish's subject (judge-written) is not applied; the contribution's is."""
    w = World(tmp_path)
    try:
        w.seed()
        w.single(
            [{"op": "publish", "content": NEW_TEXT, "subject": f"judge{br}tag"}],
            subject="plain-tag",
        )
        summary = w.summaries.read(w.scope_id)
        assert [d.subject for d in summary.directives if d.content == NEW_TEXT] == ["plain-tag"]
    finally:
        w.close()


def test_the_evaluators_draft_subject_is_put_on_one_line():
    draft = freshness.EvaluatorDraft(content="x", classification="context", subject="a\nb")
    assert draft.subject == "a b"
    plain = freshness.EvaluatorDraft(content="x", classification="context", subject="a-b")
    assert plain.subject == "a-b"
    assert freshness.EvaluatorDraft(content="x", classification="context").subject is None
