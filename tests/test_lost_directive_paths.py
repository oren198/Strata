"""Spec 10, the paths that read the same operations: a held change that is approved, a re-judge of
a pending contribution, and a crash between the write journal and the summary write. Each stores
the new directive once and removes the old one once."""

from __future__ import annotations

from pathlib import Path

import pytest

from strata import app as app_module
from strata import review
from strata.app import JudgeUnavailable, recover_amendment_intents, rejudge_contribution
from strata.locks import scope_lock
from strata.record_store import RecordStore
from tests.v121_126_support import NEW_RULE, directive_answer
from tests.v121_126_support import World as OrgWorld

from .lost_directive_world import NEW_TEXT, World

TWICE = [
    {"op": "supersede", "id": "c_tokens"},
    {"op": "publish", "content": NEW_RULE, "supersedes": "c_tokens"},
]


class Crash(BaseException):  # noqa: N818 — a process death, not an error
    pass


def _events(w: OrgWorld) -> list[tuple[str, str]]:
    return sorted(
        (scope_id, e.kind)
        for scope_id in ("g_web", "g_api")
        for e in w.store.list_change_events(scope_id=scope_id)
        if e.item_id == "c_tokens"
    )


def _stored_once(w: OrgWorld) -> None:
    contents = [d.content for d in w.summaries.read("g_org").directives]
    assert "c_tokens" not in w.org_ids()
    assert contents.count(NEW_RULE) == 1
    assert _events(w) == [("g_api", "directive_superseded"), ("g_web", "directive_superseded")]
    for intent in w.store.list_amendment_intents(scope_id="g_org"):
        import json

        assert [d for d, _ in json.loads(intent.payload_json)["removals"]].count("c_tokens") <= 1


def test_a_held_change_that_names_the_removal_twice_is_approved_and_stored_once(tmp_path: Path):
    w = OrgWorld(tmp_path, {"g_org": 1})  # level 1: the operator approves directive changes
    held = w.propose(directive_answer(TWICE), supersedes="c_tokens")
    assert "c_tokens" in w.org_ids()  # held, nothing applied yet
    review.approve(held.contribution_id, operator="oren", **w.kw())
    assert w.store.get_judgment(held.contribution_id).disposition == "approved"
    _stored_once(w)
    assert "Dropped amendment op(s)" not in w.store.get_judgment(held.contribution_id).notes
    w.close()


def test_a_crash_after_the_journal_is_finished_by_recovery_and_stores_the_directive_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    w = OrgWorld(tmp_path)
    real = RecordStore.stamp_summary_version
    state = {"calls": 0}

    def die_once(self, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202
        state["calls"] += 1
        if state["calls"] == 1:
            raise Crash("after the file write")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(RecordStore, "stamp_summary_version", die_once)
    with pytest.raises(Crash):
        w.propose(directive_answer(TWICE), supersedes="c_tokens")
    (intent,) = w.store.list_amendment_intents(scope_id="g_org")
    assert intent.state == "pending"
    with scope_lock("g_org"):
        assert recover_amendment_intents("g_org", **w.kw()) == [intent.id]
    _stored_once(w)
    with scope_lock("g_org"):
        assert recover_amendment_intents("g_org", **w.kw()) == []  # a second recovery does nothing
    _stored_once(w)
    assert app_module is not None
    w.close()


def test_a_pending_contribution_that_is_rejudged_stores_the_directive_once(tmp_path: Path):
    w = World(tmp_path)
    old = w.seed()
    with pytest.raises(JudgeUnavailable) as failed:
        # the judge fails: the contribution stays pending
        w.single([], replies=[RuntimeError("the judge is down")], name_removal=True)
    w.script = [
        {
            "decision": "accept_as_directive",
            "reasoning": "The corrected rule replaces the old one.",
            "directive_ops": [
                {"op": "supersede", "id": old},
                {"op": "publish", "content": NEW_TEXT, "supersedes": old},
            ],
            "new_context": None,
        }
    ]
    w.calls.clear()
    outcome = rejudge_contribution(
        failed.value.contribution_id,
        fleet=w.fleet,
        record_store=w.rs,
        summary_store=w.summaries,
        scope_manager=w.manager,
        summary_max_words=500,
    )
    assert outcome.decision == "accept_as_directive" and len(w.calls) == 1
    seen = w.observe([failed.value.contribution_id], [outcome.decision])
    assert seen["directives"] == ["NEW"]
    assert seen["journal_removals"] == 1 and seen["change_event_removals"] == 1
    assert "Dropped amendment op(s)" not in seen["notes"][0]
    w.close()
