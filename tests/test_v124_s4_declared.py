"""1.24.0 slice 4: the declared-notice check (ADR 0020 D9). A declared notice (a contribution that
supersedes something, or the evidence note of a retirement) is not dropped from its scope's
context while a scope its change event reached has been delivered it in no session."""

from __future__ import annotations

import pytest

from strata import notices
from strata.app import JudgeUnavailable
from strata.change_events import emit as emit_change_event
from tests import test_v18_243_publication_exception as t243

from .lost_directive_world import contributor
from .v124_2c_support import CondenseWorld, condensed, resp, text, verdict

pytestmark = pytest.mark.usefixtures("relation_stub")

world = t243.world

NOTE = "On 2027-04-14 the two-approval ledger rule gave way to the release checklist."
OLD_EVENT = "2020-01-01 00:00:00"


@pytest.fixture
def w(tmp_path):  # noqa: ANN001, ANN201
    cw = CondenseWorld(tmp_path / "w")
    cw.directive_id = cw.seed()
    yield cw
    cw.close()


def _declare(w: CondenseWorld, *, content: str = NOTE):  # noqa: ANN202
    """A context note that supersedes the seeded directive, with its change events written."""
    note = w.rs.append_contribution(
        scope_id=w.scope_id,
        content=content,
        proposed_classification="context",
        subject=None,
        supersedes=w.directive_id,
        contributor=contributor(w.scope_id),
    )
    w.rs._conn.execute(  # noqa: SLF001
        "INSERT INTO judgments (id, contribution_id, decision, judged_by) "
        "VALUES (?, ?, 'accept_as_context', 'scope-manager')",
        (f"j_{note.id}", note.id),
    )
    emit_change_event(
        fleet=w.fleet,
        record_store=w.rs,
        item=w.directive_id,
        kind="directive_superseded",
        source_scope_id=w.scope_id,
        before="old",
        after="new",
        wave_ids=["ch_declared"],
    )
    return note


def _events(w: CondenseWorld):  # noqa: ANN202
    """Every notice row the supersession wrote: the kid's and the scope's own self-notice."""
    return [
        e
        for scope in (w.scope_id, f"{w.scope_id}_kid")
        for e in w.rs.list_change_events(scope_id=scope)
        if e.kind == "directive_superseded"
    ]


def _ack(w: CondenseWorld, *, only: str | None = None) -> None:
    for event in _events(w):
        if only is None or event.scope_id == only:
            w.rs.record_notice_delivery(event.id, f"s_{event.scope_id}")


def _context_with_note(w: CondenseWorld, note: str = NOTE) -> str:
    body = text(600).split("\n")
    body.insert(7, note)
    ctx = "\n".join(body)
    w.set_context(ctx)
    return ctx


def _held(w: CondenseWorld):  # noqa: ANN202
    return w.rs.list_held_condenses(scope_id=w.scope_id, disposition="held")


# -- the condense path -------------------------------------------------------------------------


def test_a_condense_that_drops_a_declared_notice_is_held_until_the_reader_is_acked(w) -> None:
    note = _declare(w)
    before = _context_with_note(w)
    w.condense_script = [resp(condensed(400, dropped=(note.id,)))]
    with pytest.raises(JudgeUnavailable) as caught:
        w.contribute()
    assert "CondenseNoticeHold" in str(caught.value.error_class) or "Hold" in str(caught.value)
    (row,) = _held(w)
    assert notices.HOLD_REASON in row.reason and note.id in row.reason
    assert w.context() == before  # nothing was written

    _ack(w)  # a session of the reached scope was delivered the notice
    w.reset_calls()
    w.condense_script = [resp(condensed(400, dropped=(note.id,)))]
    w.script = [resp(verdict("accept_as_context"))]
    w.contribute()
    assert NOTE not in w.context()  # the drop is allowed after the ack


def test_an_unrelated_drop_is_never_held(w) -> None:
    _declare(w)
    other = w.rs.append_contribution(
        scope_id=w.scope_id,
        content="The cafeteria menu rotates monthly.",
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=contributor(w.scope_id),
    )
    w.rs._conn.execute(  # noqa: SLF001
        "INSERT INTO judgments (id, contribution_id, decision, judged_by) "
        "VALUES (?, ?, 'accept_as_context', 'scope-manager')",
        (f"j_{other.id}", other.id),
    )
    body = text(600).split("\n")
    body.insert(7, "The cafeteria menu rotates monthly.")
    w.set_context("\n".join(body))
    w.condense_script = [resp(condensed(400, dropped=(other.id,)))]
    w.script = [resp(verdict("accept_as_context"))]
    w.contribute()
    assert _held(w) == []


def test_the_hold_escalates_to_the_operator_after_the_days(w) -> None:
    note = _declare(w)
    w.rs._conn.execute("UPDATE change_events SET created_at = ?", (OLD_EVENT,))  # noqa: SLF001
    _context_with_note(w)
    w.condense_script = [resp(condensed(400, dropped=(note.id,)))]
    with pytest.raises(JudgeUnavailable):
        w.contribute()
    (row,) = _held(w)
    from strata import pending

    assert row.id in {r["item_id"] for r in pending.operator_pending(w.rs, scope_id=w.scope_id)}


def test_a_young_hold_is_not_escalated(w) -> None:
    note = _declare(w)
    _context_with_note(w)
    w.condense_script = [resp(condensed(400, dropped=(note.id,)))]
    with pytest.raises(JudgeUnavailable):
        w.contribute()
    from strata import pending

    assert pending.operator_pending(w.rs, scope_id=w.scope_id) == []


def test_the_setting_off_treats_every_reader_as_acked(w, tmp_path) -> None:
    note = _declare(w)
    cfg = w.root / ".strata" / "config_off.toml"
    cfg.write_text("[memory]\ncondense_enabled = true\n[notices]\nacknowledgements = false\n")
    w.manager.config_path = cfg
    _context_with_note(w)
    w.condense_script = [resp(condensed(400, dropped=(note.id,)))]
    w.script = [resp(verdict("accept_as_context"))]
    w.contribute()
    assert _held(w) == []


# -- the verdict path ---------------------------------------------------------------------------


def _small_context(w: CondenseWorld) -> str:
    ctx = f"Status line one for the ledger.\n{NOTE}\nStatus line three."
    w.set_context(ctx)
    return ctx


def test_a_verdict_that_drops_a_declared_notice_has_it_written_back(w) -> None:
    _declare(w)
    _small_context(w)
    w.script = [resp(verdict("accept_as_context", "Fresh status: all ledger work is on track."))]
    w.contribute()
    context = w.context()
    assert NOTE in context and "Fresh status" in context
    rows = w.rows("notice_restored")
    assert rows and rows[-1]["detail"].get("declared") is True


def test_a_verdict_that_clears_the_context_writes_the_notice_as_the_context(w) -> None:
    _declare(w)
    _small_context(w)
    w.script = [resp(verdict("accept_as_context", ""))]
    w.contribute()
    assert w.context().strip() == NOTE
    rows = w.rows("notice_restored")
    assert rows and rows[-1]["detail"]["blank_context"] is True


def test_after_the_ack_the_verdict_may_drop_it(w) -> None:
    _declare(w)
    _small_context(w)
    _ack(w)
    w.script = [resp(verdict("accept_as_context", "Fresh status: all ledger work is on track."))]
    w.contribute()
    assert NOTE not in w.context() and "Fresh status" in w.context()


def test_a_notice_carried_by_lineage_or_kept_verbatim_is_left_alone(w) -> None:
    _declare(w)
    _small_context(w)
    w.script = [resp(verdict("accept_as_context", f"Status.\n{NOTE}\nMore status."))]
    w.contribute()
    assert w.context().count(NOTE) == 1
    assert w.rows("notice_restored") == []


def test_the_gap_an_undeclared_correction_is_not_covered_by_the_check(w) -> None:
    """A correction written as ordinary context, with no `supersedes` and no retirement behind it,
    is protected only by the 2c marker heuristic and the prompt: this check does not see it.
    1.25's notes contract makes correction a declared kind."""
    undeclared = "Ledger approvals follow the checklist from 2027-04-14."  # no marker word
    w.rs.append_contribution(
        scope_id=w.scope_id,
        content=undeclared,
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=contributor(w.scope_id),
    )
    w.set_context(f"Status one.\n{undeclared}\nStatus three.")
    w.script = [resp(verdict("accept_as_context", "Fresh status: all is well."))]
    w.contribute()
    assert undeclared not in w.context()
    assert w.rows("notice_restored") == []


# -- per audience scope --------------------------------------------------------------------------


def test_a_scope_counts_as_received_once_one_of_its_sessions_was_delivered(world) -> None:  # noqa: ANN001
    fleet, store, _ = world
    old = store.append_contribution(
        scope_id="g_org",
        content="Suites run nightly.",
        proposed_classification="directive",
        subject=None,
        supersedes=None,
        contributor=contributor("g_org"),
    )
    note = store.append_contribution(
        scope_id="g_org",
        content="Suites now run per merge.",
        proposed_classification="context",
        subject=None,
        supersedes=old.id,
        contributor=contributor("g_org"),
    )
    emit_change_event(
        fleet=fleet,
        record_store=store,
        item=old.id,
        kind="directive_superseded",
        source_scope_id="g_org",
        wave_ids=["ch_two"],
    )
    pending = notices.unacked_scopes(store, note, config_path=None)
    assert {"g_web", "g_api"} <= {u.scope_id for u in pending}
    web_event = next(
        e for e in store.list_change_events(scope_id="g_web") if e.kind == "directive_superseded"
    )
    store.record_notice_delivery(web_event.id, "s_web_1")  # ONE of g_web's sessions
    now = {u.scope_id for u in notices.unacked_scopes(store, note, config_path=None)}
    assert "g_web" not in now and "g_api" in now
    api_event = next(
        e for e in store.list_change_events(scope_id="g_api") if e.kind == "directive_superseded"
    )
    store.record_notice_delivery(api_event.id, "s_api_1")
    org = {u.scope_id for u in notices.unacked_scopes(store, note, config_path=None)}
    assert "g_web" not in org and "g_api" not in org


def test_a_scope_with_no_sessions_escalates_after_the_days_and_never_blocks_forever(world) -> None:  # noqa: ANN001
    from datetime import UTC, datetime, timedelta

    fleet, store, _ = world
    old = store.append_contribution(
        scope_id="g_org",
        content="Suites run nightly.",
        proposed_classification="directive",
        subject=None,
        supersedes=None,
        contributor=contributor("g_org"),
    )
    note = store.append_contribution(
        scope_id="g_org",
        content="Suites now run per merge.",
        proposed_classification="context",
        subject=None,
        supersedes=old.id,
        contributor=contributor("g_org"),
    )
    emit_change_event(
        fleet=fleet,
        record_store=store,
        item=old.id,
        kind="directive_superseded",
        source_scope_id="g_org",
        wave_ids=["ch_none"],
    )
    pending = notices.unacked_scopes(store, note, config_path=None)
    assert pending  # nobody was ever delivered it
    start = datetime.now(tz=UTC)
    assert not notices.escalation_due(pending, config_path=None, now=start + timedelta(days=6))
    assert notices.escalation_due(pending, config_path=None, now=start + timedelta(days=8))


def test_a_retirement_evidence_note_is_declared_too(world) -> None:  # noqa: ANN001
    fleet, store, _ = world
    note = store.append_contribution(
        scope_id="g_org",
        content="The suite rule is retired: it was wrong.",
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=contributor("g_org"),
    )
    assert not notices.is_declared(store, note)
    store.append_retirement(
        scope_id="g_org",
        directive_id="c_suite",
        retired_by="scope-manager",
        evidence_contribution_id=note.id,
    )
    assert notices.is_declared(store, note)
