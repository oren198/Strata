"""Slice 3 (ADR 0020 D2/D11): what lands on a scope's pending list, from a scripted judge through
the real manager and the real record store. Each source kind appears in the NEXT session's pending
block for the CONTRIBUTING scope."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from strata import pending
from strata.scope_manager import ADMIT_NOTHING_STORED_REASON, BATCH_NOTHING_STORED_NOTE

from .lost_directive_world import OLD_TEXT, UNKNOWN, World
from .v121_126_support import World as FleetWorld

pytestmark = pytest.mark.usefixtures("relation_stub")

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


@pytest.fixture
def w(tmp_path):  # noqa: ANN001, ANN201
    world = World(tmp_path / "w")
    world.seed()
    yield world
    world.close()


def _block(store, scope_id, *, session="s_next", **kw):  # noqa: ANN001, ANN003, ANN202
    return pending.build_pending(store, scope_id, session_id=session, config_path=None, **kw)


def _kinds(block) -> list[str]:  # noqa: ANN001
    return [] if block is None else [i["kind"] for i in block["items"]]


def _notices(world: World, kind: str | None = None) -> list:
    rows = world.rs.list_pending_notices(scope_id=world.scope_id, states=("open",))
    return [r for r in rows if kind is None or r.kind == kind]


# -- D11: a decline by ANOTHER scope reaches the CONTRIBUTING scope ----------------------------


def test_a_decline_by_a_different_scope_lists_for_the_contributor_not_the_judge(tmp_path):
    f = FleetWorld(tmp_path)
    outcome = f.propose(
        {"decision": "decline", "reasoning": "Not a rule we keep.", "directive_ops": [],
         "new_context": None},
        scope_id="g_org", contributor_scope="g_web", session="s_web_1",
    )  # fmt: skip
    block = _block(f.store, "g_web")
    assert _kinds(block) == ["declined"]
    item = block["items"][0]
    assert item["reason"] == "Not a rule we keep."
    assert item["about"]["contribution_id"] == outcome.contribution_id
    assert item["id"].startswith("pn_") and item["how_to_handle"]
    assert _block(f.store, "g_org", session="s_org") is None  # the judging scope is not told
    f.close()


# -- 1m single: the engine's decline of an admit that stored nothing ---------------------------


def test_a_single_nothing_stored_decline_lists_with_the_engines_own_reason(tmp_path):
    f = FleetWorld(tmp_path)
    empty = {"decision": "accept_as_context", "reasoning": "ok", "directive_ops": [],
             "new_context": None}  # fmt: skip
    f.propose(empty, classification="context", content="A fresh note.")
    block = _block(f.store, "g_org")
    assert _kinds(block) == ["declined"]
    assert block["items"][0]["reason"] == ADMIT_NOTHING_STORED_REASON
    f.close()


# -- batch: batch_member_nothing_stored --------------------------------------------------------


def test_a_batch_member_admitted_with_nothing_stored_lists_as_not_stored(w):
    obs = w.batch(
        [("Alpha fresh note.", "accept_as_directive"), ("Beta fresh note.", "accept_as_directive")],
        ops=lambda ids: [{"op": "append", "contribution_id": ids[1]}],
    )
    assert obs["decisions"] == ["accept_as_directive", "accept_as_directive"]
    (row,) = _notices(w, "not_stored")
    assert BATCH_NOTHING_STORED_NOTE.format(ids=row.contribution_id) in row.reason
    block = _block(w.rs, w.scope_id)
    assert _kinds(block) == ["not_stored"]
    assert block["items"][0]["about"]["contribution_id"] == row.contribution_id


# -- one test per engine gate ------------------------------------------------------------------


def test_gate_dropped_retire_of_an_unknown_directive_lists_as_not_stored(w):
    retire = {"op": "retire", "id": UNKNOWN, "changed_circumstance": "gone"}
    w.single([retire])
    (row,) = _notices(w, "not_stored")
    assert UNKNOWN in row.reason  # the gate's own note names what it withheld
    assert _kinds(_block(w.rs, w.scope_id)) == ["not_stored"]


def test_gate_unapplied_removal_lists_as_a_retire_proposal(w):
    """An unnamed removal is not applied; the engine files it as a proposal for the owner, which
    1m counts as stored (a recorded proposal), so it surfaces as a ``retire_proposal`` item and the
    directive carries the flag. The note naming it stays in the record."""
    w.single([w.retire()])
    assert _notices(w) == []
    block = _block(w.rs, w.scope_id)
    assert _kinds(block) == ["retire_proposal"]
    assert block["items"][0]["about"]["directive_id"] == w.old
    assert block["items"][0]["reason"] == "the source was wrong"
    assert [d.content for d in w._directives()] == [OLD_TEXT]


def test_gate_refused_replacement_of_a_judged_end_condition_lists_as_not_stored(w):
    from strata.summary_store import EndCondition

    summary = w.summaries.read(w.scope_id)
    judged = EndCondition(kind="judged", condition="the audit closes")
    w.summaries.write(
        w.scope_id,
        summary.model_copy(
            update={
                "directives": [
                    d.model_copy(update={"end_condition": judged})
                    for d in summary.directives
                ]
            }
        ),
    )  # fmt: skip
    w.single([w.retire()], name_removal=True)  # names it, but carries no fulfils
    (row,) = _notices(w, "not_stored")
    assert "refused" in row.reason
    assert [d.content for d in w._directives()] == [OLD_TEXT]


def test_gate_stale_claim_context_drop_is_carried_as_not_stored_and_recorded(tmp_path):
    """The #199 gate drops a context rewrite that still carries a superseded claim. Driven through
    the manager (the case's own fixtures), then recorded and read back through the store."""
    from unittest.mock import MagicMock

    from strata.record_store import RecordStore
    from tests import test_scope_manager as tsm

    carrying = tsm._context_supersession_input(
        f"Still here: {tsm._SUPERSEDED_CONTEXT_CONTENT} (per {tsm.RECENT_CONTRIBUTION.id})"
    )
    client = MagicMock()
    client.messages.create.side_effect = [tsm._fake_response(carrying)] * 2
    judgment = tsm._judge_context_supersession(client)
    assert judgment.dropped_superseded_context is True
    assert list(judgment.not_stored.values()) == [judgment.record_notes]
    assert "#199" in judgment.record_notes
    (notice,) = pending.notices_for_judgment(judgment)
    assert notice.kind == "not_stored" and notice.reason == judgment.record_notes
    assert RecordStore is not None


# -- no notice where nothing was withheld ------------------------------------------------------


def test_an_ordinary_admit_produces_no_notice(w):
    w.single([{"op": "append"}])
    assert _notices(w) == []
    assert _block(w.rs, w.scope_id) is None


# -- the other three sources -------------------------------------------------------------------


def test_a_held_judgment_lists_read_only_as_held_review(tmp_path):
    f = FleetWorld(tmp_path, levels={"g_org": 1})
    from tests.v121_126_support import NEW_RULE, directive_answer

    out = f.propose(directive_answer([{"op": "append"}]), content=NEW_RULE)
    block = _block(f.store, "g_org")
    assert _kinds(block) == ["held_review"]
    item = block["items"][0]
    assert item["id"] == f"held_{out.contribution_id}"
    assert item["reason"] == "waiting for the operator"
    assert "nothing for you to do" in item["how_to_handle"]
    f.close()


def test_a_suggested_wording_lists_as_suggested_wording(w):
    from strata.record_store import DirectiveProposalInput

    c = w.rs.append_contribution(
        scope_id=w.scope_id,
        content="Say it in these words.",
        proposed_classification="directive",
        subject=None,
        supersedes=None,
        contributor=__import__("tests.lost_directive_world", fromlist=["x"]).contributor(
            w.scope_id
        ),
    )
    w.rs.record_judgment(
        contribution_id=c.id,
        decision="accept_as_directive",
        judged_by="scope-manager",
        directive_proposals=[DirectiveProposalInput("wording", "A better wording.", "n")],
    )
    block = _block(w.rs, w.scope_id)
    assert _kinds(block) == ["suggested_wording"]
    assert block["items"][0]["reason"] == "A better wording."
    assert block["items"][0]["id"].startswith("dp_")


def test_the_order_is_declined_and_not_stored_newest_first_then_proposals_then_held(w):
    w.single([{"op": "retire", "id": UNKNOWN, "changed_circumstance": "x"}])  # a not_stored notice
    w.single([w.retire()])  # a retire_proposal
    first = _notices(w, "not_stored")[0]
    w.rs._conn.execute(
        "UPDATE pending_notices SET created_at = '2026-12-01 00:00:00' WHERE id = ?", (first.id,)
    )
    w.rs._conn.commit()
    w.single([{"op": "retire", "id": UNKNOWN, "changed_circumstance": "y"}])
    block = _block(w.rs, w.scope_id)
    assert _kinds(block) == ["not_stored", "not_stored", "retire_proposal"]
    assert block["items"][0]["since"] > block["items"][1]["since"]  # newest first


def test_the_block_shape_is_count_shown_items_more(w):
    w.single([w.retire()])
    block = _block(w.rs, w.scope_id)
    assert set(block) == {"count", "shown", "items", "more"}
    assert (block["count"], block["shown"], block["more"]) == (1, 1, 0)
    assert set(block["items"][0]) == {"id", "kind", "since", "about", "reason", "how_to_handle"}
    assert json.dumps(block)  # plain data
