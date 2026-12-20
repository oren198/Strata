"""Slice 3 (ADR 0020 D2/D17): handling a pending item (resubmit, dismiss, act), the scope binding
check, the perspective's `pending` block through the MCP read, the optional parameter, and the hook
sentence. A scripted judge through the real tools."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from strata import pending
from strata.fleet_config import FleetConfig
from strata.scope_manager import ScopeManagerJudgment
from strata.session_start import SESSION_START_MESSAGE, render_session_start_message
from strata.summary_store import ScopeSummary
from tests.test_mcp_server import (  # noqa: F401 — reuse the module's own fixtures
    _load_mcp_module,
    _make_db,
    _make_fleet_yaml,
)


def _judgment(decision: str, reasoning: str = "A plain observation.") -> ScopeManagerJudgment:
    return ScopeManagerJudgment(
        decision=decision,
        reasoning=reasoning,
        new_summary=(
            ScopeSummary(
                scope_id="g_backend",
                directives=[],
                context="ctx",
                updated_at="2026-01-01T00:00:00Z",
            )
            if decision != "decline"
            else None
        ),
    )


@pytest.fixture
def mod(tmp_path: Path):
    db_path = _make_db(tmp_path)
    fleet_path = _make_fleet_yaml(tmp_path)
    module = _load_mcp_module(db_path, str(tmp_path / "summaries"), str(fleet_path))
    fleet = FleetConfig.load(fleet_path)
    with (
        patch.object(module, "_AGENT_SCOPE", "g_backend"),
        patch.object(module, "_AGENT_SKILL", "strata-developer"),
        patch.object(module, "_AGENT_SESSION_ID", "sess_one"),
        patch.object(module, "_load_fleet", return_value=fleet),
        patch("anthropic.Anthropic", return_value=MagicMock()),
    ):
        yield module


async def _contribute(mod, decision: str, reasoning: str = "A plain observation.", **kw) -> dict:
    with patch(
        "strata.scope_manager.ScopeManager.judge", return_value=_judgment(decision, reasoning)
    ):
        return await mod.strata_contribute(
            scope_id="g_backend",
            content=kw.pop("content", "An observation."),
            proposed_classification="context",
            **kw,
        )


def _notices(mod, states=("open",)):  # noqa: ANN001, ANN202
    return mod._record_store.list_pending_notices(scope_id="g_backend", states=states)


async def _declined(mod) -> str:
    await _contribute(mod, "decline", "Not for this scope.")
    (notice,) = _notices(mod)
    return notice.id


# -- the perspective shows it first --------------------------------------------------------------


async def test_the_pending_block_is_the_first_key_of_the_perspective_read(mod):
    notice_id = await _declined(mod)
    perspective = await mod.strata_read_perspective()
    assert next(iter(perspective)) == "pending"
    item = perspective["pending"]["items"][0]
    assert item["id"] == notice_id and item["reason"] == "Not for this scope."


async def test_with_nothing_pending_the_perspective_has_no_pending_key(mod):
    perspective = await mod.strata_read_perspective()
    assert "pending" not in perspective


async def test_every_other_key_is_unchanged_when_something_is_pending(mod):
    before = await mod.strata_read_perspective()
    await _declined(mod)
    after = await mod.strata_read_perspective()
    assert list(after)[0] == "pending"
    # (`nudge` follows the session's own read/contribute state, not the pending list)
    rest = [k for k in after if k not in ("pending", "nudge")]
    assert rest == [k for k in before if k != "nudge"]  # same keys, same order, none added


# -- (a) resubmit; (c) act ------------------------------------------------------------------------


async def test_answers_pending_marks_resubmitted_then_acted_when_the_new_one_is_admitted(mod):
    notice_id = await _declined(mod)
    out = await _contribute(mod, "accept_as_context", answers_pending=notice_id, content="Again.")
    row = mod._record_store.get_pending_notice(notice_id)
    assert row.state == "acted" and row.resolved_at and row.resolved_note == out["contribution_id"]
    assert _notices(mod) == []  # nothing open


async def test_a_declined_resubmission_stays_resubmitted_and_files_its_own_notice(mod):
    notice_id = await _declined(mod)
    await _contribute(mod, "decline", "Still no.", answers_pending=notice_id, content="Again.")
    assert mod._record_store.get_pending_notice(notice_id).state == "resubmitted"
    (new,) = _notices(mod)
    assert new.id != notice_id and new.reason == "Still no."


async def test_the_batch_twin_acts_when_the_member_is_admitted_and_stays_when_declined(mod):
    store = mod._record_store
    notice_id = await _declined(mod)
    row = store.get_pending_notice(notice_id)
    # a member judged in a batch: the same resolution takes the member's own verdict
    for decision, expected in (("decline", "resubmitted"), ("accept_as_context", "acted")):
        n = notice_id if decision == "decline" else _second_notice(store)
        member = store.append_contribution(
            scope_id="g_backend", content=f"m {decision}", proposed_classification="context",
            subject=None, supersedes=None, contributor=_contributor(),
        )  # fmt: skip
        store.record_judgment(
            contribution_id=member.id, decision=decision, judged_by="scope-manager"
        )
        pending.resolve_resubmitted(
            store, n, new_contribution_id=member.id, agent_scope="g_backend", session_id="s",
            config_path=None, decision=decision,
        )  # fmt: skip
        assert store.get_pending_notice(n).state == expected
    assert row is not None


def _contributor():  # noqa: ANN202
    from strata.record_store import ContributorRef

    return ContributorRef(
        scope_id="g_backend", skill=None, session_id="s", ts="2026-12-19T00:00:00Z"
    )


def _second_notice(store) -> str:  # noqa: ANN001
    from strata.record_store import PendingNoticeInput

    c = store.append_contribution(
        scope_id="g_backend", content="second", proposed_classification="context",
        subject=None, supersedes=None, contributor=_contributor(),
    )  # fmt: skip
    store.record_judgment(
        contribution_id=c.id, decision="decline", judged_by="scope-manager",
        pending_notices=[PendingNoticeInput("declined", "second reason")],
    )  # fmt: skip
    return next(
        n.id for n in store.list_pending_notices(scope_id="g_backend") if n.contribution_id == c.id
    )


async def test_the_old_call_without_answers_pending_is_unchanged(mod):
    out = await _contribute(mod, "accept_as_context")
    assert set(out) >= {"contribution_id", "judgment"}
    assert _notices(mod) == []


async def test_answering_an_unknown_or_another_scopes_item_is_refused_before_judging(mod):
    from strata.record_store import PendingNoticeInput

    with pytest.raises(RuntimeError, match="no pending item"):
        await _contribute(mod, "accept_as_context", answers_pending="pn_nope")
    store = mod._record_store
    c = store.append_contribution(
        scope_id="g_backend", content="other", proposed_classification="context",
        subject=None, supersedes=None,
        contributor=_contributor().__class__(scope_id="g_other", skill=None, session_id="s",
                                             ts="2026-12-19T00:00:00Z"),
    )  # fmt: skip
    store.record_judgment(
        contribution_id=c.id, decision="decline", judged_by="scope-manager",
        pending_notices=[PendingNoticeInput("declined", "x")],
    )  # fmt: skip
    other = store.list_pending_notices(scope_id="g_other")[0].id
    with pytest.raises(RuntimeError, match="another scope"):
        await _contribute(mod, "accept_as_context", answers_pending=other)
    assert store.get_pending_notice(other).state == "open"


# -- (b) dismiss ----------------------------------------------------------------------------------


async def test_dismiss_needs_a_reason_and_records_it(mod):
    notice_id = await _declined(mod)
    for blank in ("", "   "):
        with pytest.raises(RuntimeError, match="needs a reason"):
            await mod.strata_dismiss_pending(notice_id, blank)
    assert mod._record_store.get_pending_notice(notice_id).state == "open"
    out = await mod.strata_dismiss_pending(notice_id, "Not worth restating.")
    assert out == {"item_id": notice_id, "state": "dismissed", "kind": "declined"}
    row = mod._record_store.get_pending_notice(notice_id)
    assert row.state == "dismissed" and row.resolved_note == "Not worth restating."
    with pytest.raises(RuntimeError, match="already dismissed"):
        await mod.strata_dismiss_pending(notice_id, "again")


async def test_a_wrong_scope_session_cannot_dismiss(mod):
    from strata.record_store import PendingNoticeInput

    store = mod._record_store
    c = store.append_contribution(
        scope_id="g_backend", content="other", proposed_classification="context",
        subject=None, supersedes=None,
        contributor=_contributor().__class__(scope_id="g_other", skill=None, session_id="s",
                                             ts="2026-12-19T00:00:00Z"),
    )  # fmt: skip
    store.record_judgment(
        contribution_id=c.id, decision="decline", judged_by="scope-manager",
        pending_notices=[PendingNoticeInput("declined", "x")],
    )  # fmt: skip
    other = store.list_pending_notices(scope_id="g_other")[0].id
    with pytest.raises(RuntimeError, match="another scope"):
        await mod.strata_dismiss_pending(other, "mine now")
    assert store.get_pending_notice(other).state == "open"


async def test_a_retire_proposal_and_a_held_item_point_at_their_own_tools(mod):
    with pytest.raises(RuntimeError, match="strata_dismiss_candidate"):
        await mod.strata_dismiss_pending("rc_abc", "x")
    with pytest.raises(RuntimeError, match="operator"):
        await mod.strata_dismiss_pending("held_c_abc", "x")


async def test_dismiss_pending_dismisses_a_suggested_wording(mod):
    from strata.record_store import DirectiveProposalInput

    store = mod._record_store
    c = store.append_contribution(
        scope_id="g_backend", content="w", proposed_classification="directive",
        subject=None, supersedes=None, contributor=_contributor(),
    )  # fmt: skip
    store.record_judgment(
        contribution_id=c.id, decision="accept_as_directive", judged_by="scope-manager",
        directive_proposals=[DirectiveProposalInput("wording", "Better words.", None)],
    )  # fmt: skip
    (proposal,) = store.list_directive_proposals(scope_id="g_backend", states=("open",))
    out = await mod.strata_dismiss_pending(proposal.id, "Keeping ours.")
    assert out["kind"] == "suggested_wording"
    assert store.list_directive_proposals(scope_id="g_backend", states=("open",)) == []


def test_a_rejudge_has_no_engine_hook_but_the_store_method_closes_a_notice(tmp_path):
    """3.3(c): `strata_rejudge` is idempotent on a judged contribution, so no trigger path exists
    today; the store method that would close the notice works and is tested directly."""
    from strata.migrator import run_migrations
    from strata.record_store import PendingNoticeInput, RecordStore

    db = str(tmp_path / "s.db")
    run_migrations(db)
    store = RecordStore(db)
    c = store.append_contribution(
        scope_id="g_backend", content="x", proposed_classification="context",
        subject=None, supersedes=None, contributor=_contributor(),
    )  # fmt: skip
    store.record_judgment(
        contribution_id=c.id, decision="decline", judged_by="scope-manager",
        pending_notices=[PendingNoticeInput("declined", "r")],
    )  # fmt: skip
    assert store.close_pending_notices_for_contribution(c.id, state="acted", note="rejudged") == 1
    (row,) = store.list_pending_notices(scope_id="g_backend", states=("acted",))
    assert row.resolved_at and row.resolved_note == "rejudged"
    assert store.close_pending_notices_for_contribution(c.id) == 0  # closed once
    store.close()


# -- D17 metric rows ------------------------------------------------------------------------------


async def test_shown_and_handled_rows_are_written_once_per_item(mod):
    notice_id = await _declined(mod)
    await mod.strata_read_perspective()
    await mod.strata_read_perspective()  # the same session again: still one `shown` row
    shown = mod._record_store.list_metric_events(kind="pending_shown")
    assert len(shown) == 1 and shown[0]["detail"]["item_id"] == notice_id
    await mod.strata_dismiss_pending(notice_id, "done")
    (handled,) = mod._record_store.list_metric_events(kind="pending_handled")
    assert handled["detail"] == {"item_id": notice_id, "item_kind": "declined", "how": "dismissed"}


# -- the hook sentence ----------------------------------------------------------------------------


def test_the_session_start_text_carries_the_one_fixed_sentence():
    assert pending.SESSION_START_SENTENCE == (
        "Your perspective starts with a pending list: handle those items before other work."
    )
    assert SESSION_START_MESSAGE.endswith(pending.SESSION_START_SENTENCE)
    assert render_session_start_message(["g_a"]).endswith(pending.SESSION_START_SENTENCE)
    assert "{" not in render_session_start_message(None)
