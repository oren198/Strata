"""Slice 2c: a HELD condense reaches the operator as a review item (list / show / approve / reject),
and resolving it always leads to a verdict attempt. Scripted judge, no live calls."""

from __future__ import annotations

import pytest

from strata import review
from strata.app import JudgeUnavailable, rejudge_contribution
from strata.review import ReviewRefusal

from .v124_2c_support import CondenseWorld, condensed, resp, text, verdict

pytestmark = pytest.mark.usefixtures("relation_stub")

CONDENSE = "submit_condensed_context"


@pytest.fixture
def w(tmp_path):  # noqa: ANN001, ANN201
    world = CondenseWorld(tmp_path / "w")
    world.seed()
    yield world
    world.close()


def _words(s: str) -> int:
    return len(s.split())


def _hold(w: CondenseWorld, proposal_words: int = 20, base: int = 900):  # noqa: ANN202
    """Run one contribution into a held condense; return (held row, contribution id)."""
    w.set_context(text(base))
    w.condense_script = [resp(condensed(proposal_words, dropped=()))]
    with pytest.raises(JudgeUnavailable) as caught:
        w.contribute()
    rows = w.rs.list_held_condenses(scope_id=w.scope_id, disposition="held")
    assert len(rows) == 1
    return rows[0], caught.value.contribution_id


def _kw(w: CondenseWorld) -> dict:
    return {
        "operator": "operator",
        "fleet": w.fleet,
        "record_store": w.rs,
        "summary_store": w.summaries,
        "scope_manager": w.manager,
        "summary_max_words": 500,
    }


def _attempts(w: CondenseWorld, contribution_id: str):  # noqa: ANN202
    return [
        a
        for a in w.rs.list_judgment_attempts(scope_id=w.scope_id)
        if a.contribution_id == contribution_id
    ]


# -- the held row and what the operator sees -----


def test_a_held_condense_is_stored_with_its_text_and_listed_for_the_operator(w):
    row, cid = _hold(w)
    assert row.new_words == 20 and row.old_words == 900 and row.disposition == "held"
    assert row.new_context.startswith("n0 n1 n2") and cid in row.contribution_ids
    assert row.summary_version == w.summaries.read(w.scope_id).version
    listing = review.list_held(record_store=w.rs, scope_id=w.scope_id)
    item = next(i for i in listing.items if i.id == row.id)
    assert item.kind == "condense" and "900" in item.summary and "20" in item.summary


def test_show_gives_the_proposed_text_and_the_drop_list(w):
    w.set_context(text(900))
    w.condense_script = [resp(condensed(20, dropped=()))]
    with pytest.raises(JudgeUnavailable):
        w.contribute()
    (row,) = w.rs.list_held_condenses(scope_id=w.scope_id, disposition="held")
    shown = review.show_held(row.id, record_store=w.rs)
    assert shown["kind"] == "condense" and shown["proposed_context"] == row.new_context
    assert shown["dropped_note_ids"] == [] and shown["old_words"] == 900


def test_the_stored_proposal_leaves_the_context_and_the_contribution_untouched(w):
    row, cid = _hold(w)
    assert _words(w.context()) == 900
    assert w.rs.get_judgment(cid) is None


# -- the six end-to-end paths -----


def test_hold_then_approve_writes_the_context_and_the_verdict_runs_on_it(w):
    row, cid = _hold(w)
    w.reset_calls()
    w.script = [resp(verdict("accept_as_context", text(40, "v")))]
    result = review.approve_held_condense(row.id, **_kw(w))
    assert result.act.action == "approve" and result.act.item_id == row.id
    assert w.order[0] == "submit_judgment" and CONDENSE not in w.order  # no condense
    assert "n0 n1 n2" in str(w.calls[0]["messages"])  # it saw the APPROVED context
    assert w.rs.get_judgment(cid).decision == "accept_as_context"
    assert _words(w.context()) == 40
    assert w.rs.get_held_condense(row.id).disposition == "approved"
    assert [type(o).__name__ for o in result.outcomes] == ["ContributionOutcome"]


def test_hold_then_approve_then_the_verdict_fails_keeps_the_context_and_the_contribution_pending(w):
    row, cid = _hold(w)
    w.script = [RuntimeError("the judge went away")]
    result = review.approve_held_condense(row.id, **_kw(w))
    assert isinstance(result.outcomes[0], JudgeUnavailable)
    assert result.outcomes[0].error_class == "RuntimeError"
    assert _words(w.context()) == 20  # the approved context stays
    assert w.rs.get_judgment(cid) is None
    assert _attempts(w, cid)[-1].error_class == "RuntimeError"
    assert w.rs.get_held_condense(row.id).disposition == "approved"
    # the normal rejudge path retries it
    w.script = [resp(verdict("accept_as_context", text(40, "v")))]
    rejudge_contribution(
        cid,
        fleet=w.fleet,
        record_store=w.rs,
        summary_store=w.summaries,
        scope_manager=w.manager,
        summary_max_words=500,
    )
    assert w.rs.get_judgment(cid) is not None


def test_hold_then_reject_runs_a_fresh_attempt_that_condenses_again_then_judges(w):
    row, cid = _hold(w)
    w.reset_calls()
    w.condense_script = [resp(condensed(300))]
    w.script = [resp(verdict("accept_as_context", text(310, "v")))]
    result = review.reject_held_condense(row.id, "try again", **_kw(w))
    assert result.act.action == "reject" and result.act.reason == "try again"
    assert w.order[:2] == [CONDENSE, "submit_judgment"]
    assert w.rs.get_held_condense(row.id).disposition == "retried"
    assert w.rs.get_judgment(cid) is not None and _words(w.context()) == 310
    assert not w.rs.list_held_condenses(scope_id=w.scope_id, disposition="held")


def test_hold_then_reject_then_held_again_makes_a_new_row_and_the_old_is_retried(w):
    row, cid = _hold(w)
    w.condense_script = [resp(condensed(20))]
    result = review.reject_held_condense(row.id, "again", **_kw(w))
    assert isinstance(result.outcomes[0], JudgeUnavailable)
    assert result.outcomes[0].error_class == "CondenseFailed"
    assert w.rs.get_held_condense(row.id).disposition == "retried"
    (new,) = w.rs.list_held_condenses(scope_id=w.scope_id, disposition="held")
    assert new.id != row.id and w.rs.get_judgment(cid) is None
    assert _words(w.context()) == 900


def test_a_stale_approve_is_refused_and_tells_the_operator_to_let_it_retry(w):
    row, _ = _hold(w)
    w.set_context(text(900, "z"))  # the scope moved on: a new summary version
    with pytest.raises(ReviewRefusal) as refused:
        review.approve_held_condense(row.id, **_kw(w))
    assert "retry" in str(refused.value).lower()
    assert w.rs.get_held_condense(row.id).disposition == "held"
    assert _words(w.context()) == 900


def test_a_held_row_lapses_when_a_later_condense_on_the_scope_succeeds(w):
    row, _ = _hold(w)
    w.condense_script = [resp(condensed(400))]
    w.script = [resp(verdict("accept_as_context", text(410, "v")))]
    w.contribute("A later contribution.")
    assert w.rs.get_held_condense(row.id).disposition == "lapsed"


def test_a_held_row_lapses_when_its_contribution_gets_a_verdict(w, tmp_path):
    row, cid = _hold(w)
    cfg = tmp_path / "off" / ".strata" / "config.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("[memory]\ncondense_enabled = false\n")
    w.manager.config_path = cfg
    w.script = [resp(verdict("accept_as_context", text(520, "v")))]
    rejudge_contribution(
        cid,
        fleet=w.fleet,
        record_store=w.rs,
        summary_store=w.summaries,
        scope_manager=w.manager,
        summary_max_words=500,
    )
    assert w.rs.get_held_condense(row.id).disposition == "lapsed"


def test_a_resolved_row_cannot_be_approved_or_rejected_again(w):
    row, _ = _hold(w)
    w.script = [resp(verdict("accept_as_context", text(40, "v")))]
    review.approve_held_condense(row.id, **_kw(w))
    with pytest.raises(ReviewRefusal):
        review.approve_held_condense(row.id, **_kw(w))
    with pytest.raises(ReviewRefusal):
        review.reject_held_condense(row.id, "x", **_kw(w))


def test_a_reject_needs_a_reason(w):
    row, _ = _hold(w)
    with pytest.raises(ValueError):
        review.reject_held_condense(row.id, "  ", **_kw(w))
    assert w.rs.get_held_condense(row.id).disposition == "held"


def test_the_operator_commands_route_condense_ids_to_the_condense_paths(w, monkeypatch):
    """review.approve / review.reject (the generic entry points) dispatch an hc_ id here."""
    row, _ = _hold(w)
    w.script = [resp(verdict("accept_as_context", text(40, "v")))]
    act = review.approve(
        row.id,
        operator="operator",
        fleet=w.fleet,
        record_store=w.rs,
        summary_store=w.summaries,
        scope_manager=w.manager,
        summary_max_words=500,
    )
    assert act.item_id == row.id and act.action == "approve"


def test_the_cli_show_prints_the_proposed_text_and_the_drops(w, monkeypatch, capsys):
    import argparse

    from strata import __main__ as cli
    from strata import stores

    row, _ = _hold(w)

    class _Stores:
        record_store = w.rs

        def __enter__(self):  # noqa: ANN204
            return self

        def __exit__(self, *a):  # noqa: ANN002, ANN204
            return False

    monkeypatch.setattr(stores, "open_embedded_stores", lambda: _Stores())
    assert cli.cmd_operator_review_show(argparse.Namespace(id=row.id)) == 0
    out = capsys.readouterr().out
    assert row.id in out and "900 -> 20" in out and "n0 n1 n2" in out and "Notes it dropped" in out
