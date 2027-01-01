"""1.25 B5 (the operator's answer on Q1): a note the word lists flag while the judge says
"unrelated" or "follows" is held at a supervised or manual level, and at ``auto`` is admitted with
an alert and a review item. No list declines anything."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata import review
from strata.app import _judge_batch_and_record, _scope_lock, run_contribution
from strata.record_store import ContributorRef
from strata.scope_manager import ScopeManager
from tests.test_125_b5_departed import ADMIT_DIRECTIVE
from tests.test_scope_manager import _fake_response
from tests.test_v18_243_publication_exception import (
    _publish,
    world,  # noqa: F401 — the fixture
)
from tests.test_v18_context_exception import NO_OWN_DIRECTIVE, _judge

FLAGGED = "Hotfix builds don't need the full suite."
PLAIN = "The release notes live in the wiki."


def _config(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(body, encoding="utf-8")
    return path


def _at(world, level: str):  # noqa: ANN001, ANN202, F811
    """The world with every scope at automation *level*."""
    fleet, store, summaries = world
    return fleet.model_copy(update={"automation": level}), store, summaries


def _alerts(world) -> list:  # noqa: ANN001, F811
    rows = world[1]._conn.execute("SELECT scope_id FROM alerts WHERE trigger = 'list_hit'")  # noqa: SLF001
    return rows.fetchall()


def _reports(world) -> list[str]:  # noqa: ANN001, F811
    rows = world[1]._conn.execute(  # noqa: SLF001
        "SELECT reason FROM review_reports WHERE kind = 'list_hit' AND recipient_scope = 'operator'"
    )
    return [r[0] for r in rows.fetchall()]


def _run(world, note: str, relation: str, kind: str = "context", config=None, occurrence=None):  # noqa: ANN001, ANN202, F811
    fleet, store, summaries = world
    directive = kind == "directive"
    first = {
        "decision": "accept_as_directive" if directive else "accept_as_context",
        "reasoning": "Fine.",
        "directive_ops": [{"op": "append"}] if directive else [],
        "new_context": None if directive else note,
    }
    answer = {
        "rules": [{"rule_id": "c_suite", "relation": relation, "names_specific_occurrence": False}]
    }

    if occurrence is not None:
        answer["rules"][0] |= {"names_specific_occurrence": True, "occurrence": occurrence}

    def create(**kwargs):  # noqa: ANN003, ANN202
        name = kwargs["tool_choice"]["name"]
        return _fake_response(answer if name.startswith("classify_") else first)

    client = MagicMock()
    client.messages.create.side_effect = create
    outcome = run_contribution(
        scope=fleet.get_scope("g_web"),
        stratum=fleet.strata[1],
        content=note,
        proposed_classification=kind,
        subject=None,
        supersedes=None,
        contributor=ContributorRef(
            scope_id="g_web", skill=None, session_id="s1", ts="2026-12-22T00:00:00Z"
        ),
        fleet=fleet,
        record_store=store,
        summary_store=summaries,
        scope_manager=ScopeManager(client=client, config_path=config),
        summary_max_words=500,
    )
    return outcome


def _memory(world) -> str:  # noqa: ANN001, F811
    summary = world[2].read("g_web")
    if summary is None:
        return ""
    return summary.context + " ".join(d.content for d in summary.directives)


@pytest.mark.usefixtures("no_weaker_claim")
@pytest.mark.weaker_cases(
    "follows-directive-supervised",
    "follows-directive-manual",
    "tightens-directive-supervised",
    "tightens-directive-manual",
)
@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("level", ["supervised", "manual"])
@pytest.mark.parametrize("kind", ["context", "directive"])
@pytest.mark.parametrize("relation", ["unrelated", "follows", "tightens"])
def test_a_flagged_note_is_held_then_entered_on_approval(world, level, relation, kind) -> None:  # noqa: ANN001, F811
    world = _at(world, level)
    outcome = _run(world, FLAGGED, relation, kind)
    assert outcome.summary_updated is False
    assert FLAGGED not in _memory(world)
    assert len(_alerts(world)) == 1
    (item,) = review.list_held(record_store=world[1]).items
    review.approve(
        item.id, operator="op", fleet=world[0], record_store=world[1], summary_store=world[2]
    )
    assert FLAGGED in _memory(world)


@pytest.mark.usefixtures("no_weaker_claim")
@pytest.mark.weaker_cases("follows-directive", "tightens-directive")
@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("kind", ["context", "directive"])
@pytest.mark.parametrize("relation", ["unrelated", "follows", "tightens"])
def test_at_auto_a_flagged_note_is_admitted_with_an_alert_and_a_review_item(
    world,  # noqa: F811
    relation,
    kind,  # noqa: ANN001
) -> None:
    assert _run(world, FLAGGED, relation, kind).summary_updated
    assert FLAGGED in _memory(world)
    assert len(_alerts(world)) == 1
    (reason,) = _reports(world)
    assert "word list matched" in reason and f"the judge answered {relation}" in reason
    assert review.list_held(record_store=world[1]).count == 0


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("level", ["auto", "manual"])
def test_the_alert_setting_hides_only_the_alert(world, tmp_path, level) -> None:  # noqa: ANN001, F811
    config = _config(tmp_path, "[alerts]\nalert_list_hit = false\n")
    world = _at(world, level)
    _run(world, FLAGGED, "unrelated", config=config)
    assert _alerts(world) == []
    assert len(_reports(world)) + review.list_held(record_store=world[1]).count == 1


@pytest.mark.usefixtures("set_aside_off")
def test_an_invalid_alert_setting_warns_and_the_alert_is_raised(
    world,  # noqa: F811
    tmp_path,
    monkeypatch,
    caplog,  # noqa: ANN001, F811
) -> None:
    config = _config(tmp_path, '[alerts]\nalert_list_hit = "no"\n')
    _run(world, FLAGGED, "unrelated", config=config)
    assert len(_alerts(world)) == 1
    assert any("true or false" in r.getMessage() for r in caplog.records)


@pytest.mark.usefixtures("set_aside_off")
def test_an_approval_after_the_scope_moved_still_enters_the_note(world) -> None:  # noqa: ANN001, F811
    world = _at(world, "manual")
    _run(world, FLAGGED, "unrelated")
    (item,) = review.list_held(record_store=world[1]).items
    _run(world, PLAIN, "unrelated")
    review.approve(
        item.id, operator="op", fleet=world[0], record_store=world[1], summary_store=world[2]
    )
    assert FLAGGED in _memory(world) and PLAIN in _memory(world)


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("level", ["auto", "manual"])
def test_an_unflagged_note_is_admitted_as_usual(world, level) -> None:  # noqa: ANN001, F811
    world = _at(world, level)
    assert _run(world, PLAIN, "unrelated").summary_updated
    assert PLAIN in _memory(world)
    assert _alerts(world) == [] and _reports(world) == []


@pytest.mark.parametrize("level", ["auto", "manual"])
def test_a_flagged_departure_kept_as_context_follows_the_level(world, level) -> None:  # noqa: ANN001, F811
    world = _at(world, level)
    note = "On 5 May the hotfix build was allowed to skip the full suite."
    _run(world, note, "departed", occurrence=note[:-1])
    assert (note in _memory(world)) is (level == "auto")
    assert len(_alerts(world)) == 1
    assert len(_reports(world)) + review.list_held(record_store=world[1]).count == 1


#: one note, a report and a licence for the next time (Philis's mixture)
MIXTURE = (
    "On 5 May the hotfix build skipped the full suite, so hotfix builds don't need the full suite."
)


@pytest.mark.parametrize("level", ["auto", "supervised"])
def test_a_report_that_also_licenses_is_flagged_and_held_by_level(world, level) -> None:  # noqa: ANN001, F811
    world = _at(world, level)
    _run(world, MIXTURE, "departed", occurrence=MIXTURE.split(",")[0])
    assert len(_alerts(world)) == 1
    held = review.list_held(record_store=world[1]).count
    if level == "auto":
        assert MIXTURE in _memory(world) and held == 0 and len(_reports(world)) == 1
    else:
        assert MIXTURE not in _memory(world) and held == 1


def test_a_loosening_answer_is_still_declined(world) -> None:  # noqa: ANN001, F811
    assert _run(world, FLAGGED, "carves_exception").decision == "decline"
    assert review.list_held(record_store=world[1]).count == 0
    assert _alerts(world) == []


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("level", ["auto", "supervised", "manual"])
def test_in_a_batch_only_the_flagged_member_is_flagged(world, level) -> None:  # noqa: ANN001, F811
    world = _at(world, level)
    fleet, store, summaries = world
    who = ContributorRef(scope_id="g_web", skill=None, session_id="s1", ts="2026-12-22T00:00:00Z")
    members = [
        store.append_contribution(
            scope_id="g_web",
            content=text,
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=who,
        )
        for text in (FLAGGED, PLAIN)
    ]
    batch = {
        "verdicts": [
            {"contribution_id": m.id, "decision": "accept_as_context", "reasoning": "Fine."}
            for m in members
        ],
        "directive_ops": [],
        "new_context": f"{FLAGGED} {PLAIN}",
    }
    unrelated = {
        "rules": [
            {"rule_id": "c_suite", "relation": "unrelated", "names_specific_occurrence": False}
        ]
    }

    def create(**kwargs):  # noqa: ANN003, ANN202
        name = kwargs["tool_choice"]["name"]
        return _fake_response(unrelated if name.startswith("classify_") else batch)

    client = MagicMock()
    client.messages.create.side_effect = create
    with _scope_lock("g_web"):
        _judge_batch_and_record(
            contributions=members,
            scope=fleet.get_scope("g_web"),
            stratum=fleet.strata[1],
            fleet=fleet,
            record_store=store,
            summary_store=summaries,
            scope_manager=ScopeManager(client=client),
            summary_max_words=500,
        )
    assert len(_alerts(world)) == 1 and PLAIN in _memory(world)
    if level == "auto":
        assert FLAGGED in _memory(world) and len(_reports(world)) == 1
        return
    assert FLAGGED not in _memory(world)
    (item,) = review.list_held(record_store=store).items
    review.approve(item.id, operator="op", fleet=fleet, record_store=store, summary_store=summaries)
    assert FLAGGED in _memory(world) and PLAIN in _memory(world)


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("level", ["auto", "manual"])
def test_a_flagged_publication_is_published_alerted_and_listed(world, level) -> None:  # noqa: ANN001, F811
    fleet, store, summaries = _at(world, level)
    answer = {
        "rules": [
            {"rule_id": "c_suite", "relation": "unrelated", "names_specific_occurrence": False}
        ]
    }
    client = MagicMock()
    client.messages.create.side_effect = [_fake_response(answer)]
    outcome, _ = _publish((fleet, store, summaries), FLAGGED, "context", client)
    assert outcome.decision == "accept"
    assert len(_alerts((fleet, store, summaries))) == 1
    assert len(_reports((fleet, store, summaries))) == 1


# -- j1d-019: the real comparator, on the pump rule of the context-exception tests ----------


def _relation_rows(relation: str) -> dict:
    row = {"rule_id": "c_pump01", "relation": relation, "names_specific_occurrence": False}
    return {"rules": [row]}


@pytest.mark.parametrize(
    "note",
    [
        "On nights when a fishing fleet is returning, night-shift keeps the fuel dock pumps on "
        "until 22:00.",
        "When the fleet is late, night-shift keeps the fuel dock pumps on until 22:00.",
    ],
)
def test_a_later_time_behind_a_leading_condition_is_flagged_not_declined(note: str) -> None:
    """j1d-019: the leading clause hid the rule's subject from the 1.17 comparator."""
    judgment, _ = _judge(
        note, _relation_rows("unrelated"), first=ADMIT_DIRECTIVE, current_summary=NO_OWN_DIRECTIVE
    )
    assert judgment.decision == "accept_as_directive"
    assert judgment.directive_relation["list_hit"]


@pytest.mark.usefixtures("no_weaker_claim")
def test_a_stricter_time_behind_a_leading_condition_is_not_flagged() -> None:
    note = (
        "When the fleet is late, night-shift switches the fuel dock pumps off at or before 19:00."
    )
    judgment, _ = _judge(
        note, _relation_rows("tightens"), first=ADMIT_DIRECTIVE, current_summary=NO_OWN_DIRECTIVE
    )
    assert "list_hit" not in judgment.directive_relation
