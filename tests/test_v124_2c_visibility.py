"""Slice 2c (CEO 2026-12-20): a condense that drops notes leaves its drop list visible, on the
``context_shrink`` row and in ``strata stats memory`` (text and --json)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from strata.lineage import context_hash
from strata.metrics import format_memory_report, memory_report

from .lost_directive_world import contributor
from .v124_2c_support import CondenseWorld, condensed, resp, text, verdict

pytestmark = pytest.mark.usefixtures("relation_stub")


@pytest.fixture
def w(tmp_path):  # noqa: ANN001, ANN201
    world = CondenseWorld(tmp_path / "w")
    world.seed()
    yield world
    world.close()


def _world_with_notes(w: CondenseWorld, n: int = 4) -> list[str]:
    old = text(1741)
    w.set_context(old)
    ids = []
    for i in range(n):
        c = w.rs.append_contribution(
            scope_id=w.scope_id,
            content=f"note {i} standing fact",
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=contributor(w.scope_id),
        )
        w.rs.record_judgment(
            contribution_id=c.id, decision="accept_as_context", judged_by="scope-manager"
        )
        ids.append(c.id)
    lines = [ln for ln in old.split("\n") if ln.strip()]
    w.rs.store_context_lineage(
        w.scope_id, context_hash(old), [(i + 1, [ids[i % n]]) for i in range(len(lines))], 1
    )
    return ids


def _honest_big_drop(w: CondenseWorld):  # noqa: ANN202
    ids = _world_with_notes(w)
    w.condense_script = [
        resp(condensed(60, lineage=[[ids[0]]] * 6, dropped=(ids[1], ids[2], ids[3])))
    ]
    w.script = [resp(verdict("accept_as_context", text(70, "v")))]
    w.contribute()
    return ids


def test_a_large_honest_drop_passes_and_the_shrink_row_carries_the_drop_list(w):
    ids = _honest_big_drop(w)
    assert len(w.context().split()) == 70  # 1741 -> 60 was written, then the verdict
    (row,) = [r for r in w.rows("context_shrink") if r["detail"].get("source") == "condense"]
    assert row["detail"]["old_words"] == 1741 and row["detail"]["new_words"] == 60
    assert row["detail"]["dropped_note_ids"] == [ids[1], ids[2], ids[3]]
    assert row["detail"]["drastic"] is False  # 60 is above the 25-word condense floor
    assert not w.rows("context_loss_hold") and not w.rows("condense_failed")


def test_the_stats_report_shows_the_last_condense_in_text_and_json(w):
    ids = _honest_big_drop(w)
    report = memory_report(w.rs, since_days=30, now=datetime.now(UTC))
    last = report["scopes"][w.scope_id]["last_condense"]
    assert (last["old_words"], last["new_words"]) == (1741, 60)
    assert last["dropped_n"] == 3 and last["dropped_note_ids"] == [ids[1], ids[2], ids[3]]
    assert json.loads(json.dumps(report))["scopes"][w.scope_id]["last_condense"] == last
    shown = format_memory_report(report)
    assert "last condense" in shown and "1741 -> 60" in shown
    assert "dropped 3 note(s)" in shown and ids[1] in shown


def test_a_scope_that_never_condensed_has_no_last_condense(w):
    w.set_context(text(300))
    w.script = [resp(verdict("accept_as_context", text(310, "v")))]
    w.contribute()
    report = memory_report(w.rs, since_days=30, now=datetime.now(UTC))
    assert report["scopes"][w.scope_id]["last_condense"] is None
    assert "last condense" not in format_memory_report(report)


def test_a_condense_that_lists_no_drops_shows_an_empty_list_not_a_missing_one(w):
    w.set_context(text(700))
    w.condense_script = [resp(condensed(400))]
    w.script = [resp(verdict("accept_as_context", text(410, "v")))]
    w.contribute()
    report = memory_report(w.rs, since_days=30, now=datetime.now(UTC))
    last = report["scopes"][w.scope_id]["last_condense"]
    assert last["dropped_note_ids"] == [] and last["dropped_n"] == 0
    assert "dropped 0 note(s): none" in format_memory_report(report)


def test_a_verdict_rewrite_is_not_reported_as_a_condense(w):
    w.set_context(text(400))
    w.script = [resp(verdict("accept_as_context", text(300, "v")))]
    w.contribute()
    assert all(r["detail"].get("source") != "condense" for r in w.rows("context_shrink"))
    report = memory_report(w.rs, since_days=30, now=datetime.now(UTC))
    assert report["scopes"][w.scope_id]["last_condense"] is None
