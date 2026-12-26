"""#280: a note that was never judged can be dismissed, by its own scope or the operator.

A scripted judge only.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from strata import alerts, health
from strata.__main__ import main
from strata.record_store import ContributorRef, judge_queue
from tests.fixtures.aged_store import AgedStore, build_aged_store
from tests.test_v124_s3_pending_handling import _contribute, _judgment, mod  # noqa: F401


@pytest.fixture
def aged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    a = build_aged_store(tmp_path / "aged")
    a.env(monkeypatch)
    yield a
    a.close()


def _waiting(store, scope: str) -> set[str]:  # noqa: ANN001
    return {r["id"] for r in judge_queue(store._conn, scope)}  # noqa: SLF001


def _note(module, scope: str = "g_backend") -> str:  # noqa: ANN001
    """A note whose judgment failed."""
    note = module._record_store.append_contribution(
        scope_id=scope,
        content="A stale observation.",
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=ContributorRef(scope, "skill", "sess_x", "2026-01-01T00:00:00+00:00"),
    )
    module._record_store.record_judgment_attempt(
        contribution_id=note.id, error_class="APIError", outcome="judge_failed"
    )
    return note.id


def _state(module, note_id: str):  # noqa: ANN001, ANN202
    return module._record_store.get_record_entry(note_id).state


async def test_a_session_dismisses_an_unjudged_note_of_its_scope(mod) -> None:  # noqa: F811
    note = _note(mod)

    out = await mod.strata_dismiss_pending(note, "Out of date.")

    assert out == {"item_id": note, "state": "dismissed", "kind": "unjudged_note"}
    assert note not in _waiting(mod._record_store, "g_backend")
    assert mod._record_store.get_judgment(note) is None
    assert mod._record_store.get_contribution(note).content == "A stale observation."
    state = _state(mod, note)
    assert (state.state, state.dismissed_reason) == ("dismissed", "Out of date.")
    listed = mod._record_store.list_contribution_states(scope_id="g_backend")
    assert [s.state for s in listed if s.contribution_id == note] == ["dismissed"]


async def test_it_is_never_judged_and_the_judge_no_longer_sees_it(mod) -> None:  # noqa: F811
    note = _note(mod)
    await mod.strata_dismiss_pending(note, "Out of date.")

    with (
        patch("strata.scope_manager.ScopeManager.judge") as judge,
        pytest.raises(RuntimeError, match="dismissed"),
    ):
        await mod.strata_rejudge(note)
    judge.assert_not_called()

    recent = mod._record_store.list_recent_contributions(scope_id="g_backend", limit=20)
    assert note not in {r.contribution.id for r in recent}


async def test_dismissing_needs_a_reason_the_right_scope_and_no_verdict(mod) -> None:  # noqa: F811
    mine, other = _note(mod), _note(mod, "g_other")
    judged = (await _contribute(mod, "accept_as_context"))["contribution_id"]

    for note, reason, words in (
        (mine, "  ", "reason"),
        (other, "x", "another scope"),
        (judged, "x", "already"),
        ("c_nothing", "x", "No pending item"),
    ):
        with pytest.raises(RuntimeError, match=words):
            await mod.strata_dismiss_pending(note, reason)
    await mod.strata_dismiss_pending(mine, "Out of date.")
    with pytest.raises(RuntimeError, match="already dismissed"):
        await mod.strata_dismiss_pending(mine, "again")
    assert other in _waiting(mod._record_store, "g_other")


def test_the_operator_dismisses_and_the_waiting_alert_stops_counting(
    aged: AgedStore, capsys: pytest.CaptureFixture
) -> None:
    waiting = sorted(_waiting(aged.store, "g_live"))

    for note in waiting:
        assert main(["operator", "dismiss-note", note, "--reason", "Out of date."]) == 0

    assert _waiting(aged.store, "g_live") == set()
    assert health.waiting_contributions(aged.store, scope_id="g_live", fleet=aged.fleet) == []
    alerts.evaluate_time_triggers(aged.store, fleet=aged.fleet)
    assert "g_live" not in {r["scope_id"] for r in alerts.list_alerts(aged.store)}
    capsys.readouterr()
    assert main(["contribution", waiting[0]]) == 0
    shown = capsys.readouterr().out
    assert "dismissed" in shown and "Out of date." in shown


def test_the_operator_command_refuses_what_it_cannot_dismiss(
    aged: AgedStore, capsys: pytest.CaptureFixture
) -> None:
    note = aged.ids["new"]
    for argv in (
        ["c_nothing", "--reason", "x"],
        [note, "--reason", " "],
        [aged.ids["engine_notes"][0], "--reason", "x"],
    ):
        assert main(["operator", "dismiss-note", *argv]) == 1
    assert note in _waiting(aged.store, "g_live")


async def test_a_note_dismissed_during_the_judge_call_is_not_stored(mod) -> None:  # noqa: F811
    note = _note(mod)
    before = mod._summary_store.read("g_backend")

    def dismiss_then_admit(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        mod._record_store.dismiss_note(note, "Out of date.", by_scope=None, by_session=None)
        return _judgment("accept_as_context")

    with patch("strata.scope_manager.ScopeManager.judge", side_effect=dismiss_then_admit):
        out = await mod.strata_rejudge(note)

    assert out["judgment"]["summary_updated"] is False
    assert mod._record_store.get_judgment(note).decision == "accept_as_context"
    assert mod._summary_store.read("g_backend") == before
    state = _state(mod, note)
    assert (state.state, state.accepted, state.dismissed_reason) == (
        "dismissed",
        False,
        "Out of date.",
    )
