"""ADR 0020 D10/D13: a scope's directives are its contribution's own words.

A ``publish`` from a DIRECTIVE contribution of this scope is applied as an ``append`` of the
contribution's verbatim bytes; the judge's wording is kept as a suggestion row
(``directive_proposals``, kind ``wording``). A ``publish`` from a CONTEXT contribution is dropped
and filed as a ``ratification`` row. The refresh path is unchanged. No live judge: scripted answers.
"""

from __future__ import annotations

import dataclasses
import sqlite3
from unittest.mock import MagicMock

import pytest

from strata.record_store import RecordStore
from strata.scope_manager import ScopeManager
from strata.summary_store import ScopeSummary

from .lost_directive_world import NEW_TEXT, OLD_TEXT, OTHER_TEXT, World
from .test_scope_manager import (
    CURRENT_SUMMARY,
    NEW_CONTRIBUTION,
    SCOPE,
    STRATUM,
    _fake_response,
)

pytestmark = pytest.mark.usefixtures("relation_stub")

REWORDED = "Every release stays backward compatible and is tested against the last version."


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    try:
        yield world
    finally:
        world.close()


def _rows(world: World, *, kind: str | None = None):
    rows = world.rs.list_directive_proposals(scope_id=world.scope_id)
    return [r for r in rows if kind is None or r.kind == kind]


def _context_kw(world: World, text: str) -> dict:
    kw = world._kw(text)
    kw["proposed_classification"] = "context"
    return kw


# -- the directive case: verbatim append, the wording is a suggestion -------------------------


def test_a_publish_from_a_directive_contribution_is_applied_as_its_verbatim_append(w):
    w.seed()
    seen = w.single([w.publish(content=REWORDED)])
    assert seen["directives"] == ["OLD", "NEW"]  # NEW is labelled by the contribution's bytes
    summary = w.summaries.read(w.scope_id)
    assert [d.content for d in summary.directives][-1] == NEW_TEXT
    assert REWORDED not in [d.content for d in summary.directives]


def test_the_judges_different_wording_is_recorded_as_a_suggestion(w):
    w.seed()
    w.single([w.publish(content=REWORDED)])
    [row] = _rows(w, kind="wording")
    assert row.wording == REWORDED
    assert row.state == "open"
    assert row.resolved_at is None
    assert row.scope_id == w.scope_id
    assert row.created_at
    contribution = w.rs.get_contribution(row.contribution_id)
    assert contribution.content == NEW_TEXT
    assert w.rs.get_judgment(row.contribution_id) is not None  # joined to its judgment row


def test_a_wording_that_only_differs_by_whitespace_files_no_suggestion(w):
    w.seed()
    spaced = "  " + NEW_TEXT.replace(" ", "  ") + "\n"
    seen = w.single([w.publish(content=spaced)])
    assert seen["directives"] == ["OLD", "NEW"]
    assert _rows(w) == []


def test_a_publish_with_the_contributions_own_words_files_no_suggestion(w):
    w.seed()
    w.single([w.publish(content=NEW_TEXT)])
    assert _rows(w) == []


def test_a_plain_append_files_nothing(w):
    w.seed()
    seen = w.single([{"op": "append"}])
    assert seen["directives"] == ["OLD", "NEW"]
    assert _rows(w) == []


def test_the_record_notes_name_the_op_that_applied(w):
    w.seed()
    seen = w.single([w.publish(content=REWORDED)])
    assert "append" in seen["notes"][0]


# -- composes with the 1a authority gate -----------------------------------------------------


def test_a_publish_that_supersedes_a_named_directive_becomes_append_plus_supersede(w):
    old = w.seed()
    seen = w.single([w.publish(supersedes=old, content=REWORDED)], name_removal=True)
    assert seen["directives"] == ["NEW"]
    assert seen["journal_removals"] == 1
    assert len(_rows(w, kind="wording")) == 1


def test_a_publish_that_supersedes_an_unnamed_directive_keeps_it_and_files_the_1a_proposal(w):
    old = w.seed()
    seen = w.single([w.publish(supersedes=old, content=REWORDED)])
    assert seen["directives"] == ["OLD", "NEW"]  # the addition stands, the removal does not
    assert seen["journal_removals"] == 0
    candidates = w.rs.list_retirement_candidates(scope_id=w.scope_id)
    assert [(c.directive_id, c.ground) for c in candidates] == [(old, "judge_proposal")]


# -- the context case: the op is dropped, the verdict and the context stay --------------------


def test_a_publish_from_a_context_contribution_adds_no_directive(w):
    w.seed()
    w.script = [
        {
            "decision": "accept_as_context",
            "reasoning": "a pattern across the window",
            "directive_ops": [w.publish(content=REWORDED)],
            "new_context": None,
        }
    ]
    from strata.app import run_contribution

    outcome = run_contribution(**_context_kw(w, NEW_TEXT))
    assert outcome.decision == "accept_as_context"
    assert [d.content for d in w.summaries.read(w.scope_id).directives] == [OLD_TEXT]
    assert NEW_TEXT in w.summaries.read(w.scope_id).context
    [row] = _rows(w, kind="ratification")
    assert row.wording == REWORDED
    assert row.state == "open"
    assert row.contribution_id == outcome.contribution_id
    assert w.rs.get_judgment(outcome.contribution_id) is not None


def test_a_context_publish_keeps_the_verdict_when_the_judge_said_directive(w):
    w.seed()
    w.script = [
        {
            "decision": "accept_as_directive",
            "reasoning": "ratified",
            "directive_ops": [w.publish(content=REWORDED)],
            "new_context": None,
        }
    ]
    from strata.app import run_contribution

    outcome = run_contribution(**_context_kw(w, NEW_TEXT))
    assert outcome.decision == "accept_as_directive"  # the verdict is kept as judged
    assert [d.content for d in w.summaries.read(w.scope_id).directives] == [OLD_TEXT]
    assert len(_rows(w, kind="ratification")) == 1


# -- batch -------------------------------------------------------------------------------------


def test_a_batch_publish_is_applied_as_that_members_verbatim_append(w):
    w.seed()
    seen = w.batch(
        [(NEW_TEXT, "accept_as_directive"), (OTHER_TEXT, "accept_as_directive")],
        lambda ids: [{"op": "append", "contribution_id": ids[0]}, _pub(ids[1], REWORDED)],
    )
    assert sorted(seen["directives"]) == ["NEW", "OLD", "OTHER"]
    [row] = _rows(w, kind="wording")
    assert row.wording == REWORDED
    assert w.rs.get_contribution(row.contribution_id).content == OTHER_TEXT


def test_a_batch_context_members_publish_is_dropped_and_filed(w):
    w.seed()
    contexts = [
        w.rs.append_contribution(
            scope_id=w.scope_id,
            content=text,
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=_who(w),
        )
        for text in (NEW_TEXT, OTHER_TEXT)
    ]
    ids = [c.id for c in contexts]
    w.script = [
        lambda: {
            "verdicts": [
                {"contribution_id": ids[0], "decision": "accept_as_context", "reasoning": "r"},
                {"contribution_id": ids[1], "decision": "accept_as_context", "reasoning": "r"},
            ],
            "directive_ops": [_pub(ids[1], REWORDED)],
            "new_context": "Two notes were recorded.",
        }
    ]
    from strata.app import _judge_batch_and_record, _scope_lock

    with _scope_lock(w.scope_id):
        _judge_batch_and_record(
            contributions=contexts,
            scope=w.scope,
            stratum=w.stratum,
            fleet=w.fleet,
            record_store=w.rs,
            summary_store=w.summaries,
            scope_manager=w.manager,
            summary_max_words=500,
        )
    assert [d.content for d in w.summaries.read(w.scope_id).directives] == [OLD_TEXT]
    [row] = _rows(w, kind="ratification")
    assert row.contribution_id == ids[1]
    assert row.wording == REWORDED


# -- the refresh path is unchanged -----------------------------------------------------------


def test_the_refresh_path_still_drops_a_publish_and_files_nothing():
    mock_client = MagicMock()
    mock_client.messages.create.return_value = _fake_response(
        {
            "decision": "accept_as_directive",
            "reasoning": "refreshed",
            "directive_ops": [{"op": "publish", "content": REWORDED}],
            "new_context": "Reconciled.",
        }
    )
    judgment = ScopeManager(client=mock_client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=CURRENT_SUMMARY,
        recent_contributions=[],
        new_contribution=NEW_CONTRIBUTION,
        mode="input_change_refresh",
    )
    assert judgment.directive_ops == []
    assert judgment.directive_proposals == []
    assert judgment.dropped_ops  # dropped exactly as before


# -- judge-level: a foreign contributor's publish is not touched here -------------------------


def test_a_publish_from_another_scopes_contribution_is_not_rewritten_by_this_rule():
    foreign = dataclasses.replace(
        NEW_CONTRIBUTION,
        id="c_foreign",
        contributor=dataclasses.replace(NEW_CONTRIBUTION.contributor, scope_id="g_other"),
    )
    mock_client = MagicMock()
    mock_client.messages.create.return_value = _fake_response(
        {
            "decision": "accept_as_context",
            "reasoning": "r",
            "directive_ops": [{"op": "publish", "content": REWORDED}],
            "new_context": "x",
        }
    )
    judgment = ScopeManager(client=mock_client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=ScopeSummary(
            scope_id=SCOPE.id, directives=[], context="c", updated_at="2026-04-01"
        ),
        recent_contributions=[],
        new_contribution=foreign,
    )
    assert judgment.directive_proposals == []


# -- the record: one table, written with the judgment ----------------------------------------


def test_the_table_rejects_a_kind_or_state_it_does_not_define(w):
    w.seed()
    w.single([w.publish(content=REWORDED)])
    [row] = _rows(w)
    with pytest.raises(sqlite3.IntegrityError):
        w.rs._conn.execute("UPDATE directive_proposals SET kind = 'other' WHERE id = ?", (row.id,))
    with pytest.raises(sqlite3.IntegrityError):
        w.rs._conn.execute("UPDATE directive_proposals SET state = 'other' WHERE id = ?", (row.id,))


def test_a_crash_between_the_judgment_and_its_suggestion_leaves_neither(w, monkeypatch):
    """Both rows or neither: the suggestion is written in the judgment's own transaction."""
    w.seed()

    def boom(self, *args, **kwargs):
        raise RuntimeError("crash after the judgment insert")

    monkeypatch.setattr(RecordStore, "_insert_directive_proposals", boom)
    w.script = [
        {
            "decision": "accept_as_directive",
            "reasoning": "r",
            "directive_ops": [w.publish(content=REWORDED)],
            "new_context": None,
        }
    ]
    from strata.app import run_contribution

    with pytest.raises(RuntimeError):
        run_contribution(**w._kw(NEW_TEXT))
    contributions = [
        c for c in w.rs.list_contributions(scope_id=w.scope_id) if c.content == NEW_TEXT
    ]
    assert [w.rs.get_judgment(c.id) for c in contributions] == [None]
    assert _rows(w) == []


def test_a_suggestion_can_be_resolved_without_a_new_migration(w):
    w.seed()
    w.single([w.publish(content=REWORDED)])
    [row] = _rows(w)
    w.rs._conn.execute(
        "UPDATE directive_proposals SET state = 'adopted', resolved_at = datetime('now') "
        "WHERE id = ?",
        (row.id,),
    )
    [after] = _rows(w)
    assert after.state == "adopted"
    assert after.resolved_at is not None


# -- the prompt: the judge suggests a wording, it does not write rules ------------------------


def test_the_judge_prompt_says_the_judge_suggests_a_wording_and_writes_no_rule():
    from strata.scope_manager import _BATCH_SYSTEM_PROMPT, _SYSTEM_PROMPT

    for prompt in (_SYSTEM_PROMPT, _BATCH_SYSTEM_PROMPT):
        flat = " ".join(prompt.split())
        assert "suggests a wording" in flat
        assert "does not write rules" in flat
        # the pinned publish-reason phrases survive byte for byte
        assert "your reasoning MUST name why the contribution's own bytes could not serve" in flat
        assert 'begin your reasoning with "Publishing because ..."' in flat


def _pub(cid: str, text: str) -> dict:
    return {"op": "publish", "contribution_id": cid, "content": text}


def _who(world: World):
    from .lost_directive_world import contributor

    return contributor(world.scope_id)
