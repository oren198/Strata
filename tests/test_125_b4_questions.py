"""1.25 B4 (ADR 0021 D4): the judge answers ``restates_operator`` and ``replaces``; the engine
applies the rule. ``supersedes`` takes one id, or several separated by commas."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata import review_pass, verdict_questions
from strata.app import run_contribution
from strata.record_store import ContributorRef
from strata.scope_manager import ScopeManager, ungiven_operator_reason
from strata.supersedes import supersedes_ids
from tests.test_scope_manager import (
    NEW_CONTRIBUTION,
    SCOPE,
    SECOND_CONTRIBUTION,
    STRATUM,
    _fake_response,
)
from tests.test_v19_138_attribution import EMPTY, TAG
from tests.v121_126_support import World, directive_answer

pytestmark = pytest.mark.usefixtures("relation_stub")

MEMORY = [("g_exec", [TAG])]
CITED = f"Releases are tagged before they are published, per operator directive {TAG.id}."
UNCITED = "Releases are tagged before they are published; the operator requires it."
BOTH = "c_suite,c_tokens"


@pytest.fixture
def world(tmp_path: Path):  # noqa: ANN201
    w = World(tmp_path)
    for directive_id in ("c_suite", "c_tokens"):
        w.store._conn.execute(
            "INSERT INTO contributions (id, scope_id, content, proposed_classification, subject, "
            "contributor_scope_id, contributor_session_id, contributor_ts) VALUES "
            "(?, 'g_org', 'seeded', 'directive', 'seed', 'g_org', 's_seed', 't')",
            (directive_id,),
        )
    w.store._conn.commit()
    yield w
    w.close()


def _client(*answers: dict) -> MagicMock:
    client = MagicMock()
    queue = [_fake_response(a) for a in answers]
    client.messages.create.side_effect = lambda **_kw: queue.pop(0) if len(queue) > 1 else queue[0]
    return client


def _run(w: World, *answers: dict, supersedes: str | None = None, content: str = "No more rules."):  # noqa: ANN202
    client = _client(*answers)
    outcome = run_contribution(
        scope=w.fleet.get_scope("g_org"),
        stratum=w.fleet.strata[0],
        content=content,
        proposed_classification="directive",
        subject=None,
        supersedes=supersedes,
        contributor=ContributorRef(
            scope_id="g_org", skill=None, session_id="s1", ts="2026-12-22T00:00:00Z"
        ),
        fleet=w.fleet,
        record_store=w.store,
        summary_store=w.summaries,
        scope_manager=ScopeManager(client=client),
        summary_max_words=500,
    )
    return outcome, client


def _answer(ops: list[dict], **extra: object) -> dict:
    return {**directive_answer(ops), **extra}


def _judge(*answers: dict, content: str, memory=MEMORY):  # noqa: ANN001, ANN202
    client = _client(*answers)
    judgment = ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contribution=replace(
            NEW_CONTRIBUTION, content=content, proposed_classification="context"
        ),
        operator_memory=memory,
    )
    return judgment, client


def _accept_context(**extra: object) -> dict:
    return {
        "decision": "accept_as_context",
        "reasoning": "Fine.",
        "directive_ops": [],
        "new_context": "Releases are tagged.",
        **extra,
    }


def _decline(reason: str, **extra: object) -> dict:
    return {
        "decision": "decline",
        "reasoning": reason,
        "directive_ops": [],
        "new_context": None,
        **extra,
    }


# -- supersedes: one parser, one or several ids -------------------------------------------------


@pytest.mark.parametrize(
    ("value", "ids"),
    [
        (None, []),
        ("", []),
        ("c_a", ["c_a"]),
        (" c_a , c_b,,c_a ", ["c_a", "c_b"]),
    ],
)
def test_supersedes_ids(value, ids) -> None:  # noqa: ANN001
    assert supersedes_ids(value) == ids


@pytest.mark.parametrize(
    ("given", "stored", "column", "side_rows"),
    [("c_suite", "c_suite", "c_suite", 0), (" c_suite, c_tokens ", BOTH, "c_suite", 2)],
)
def test_the_stored_form(world: World, given, stored, column, side_rows) -> None:  # noqa: ANN001
    contribution = world.store.append_contribution(
        scope_id="g_org",
        content="x",
        proposed_classification="directive",
        subject=None,
        supersedes=given,
        contributor=ContributorRef(scope_id="g_org", skill=None, session_id="s1", ts="t"),
    )
    assert world.store.get_contribution(contribution.id).supersedes == stored
    conn = world.store._conn
    (raw,) = conn.execute(
        "SELECT supersedes FROM contributions WHERE id = ?", (contribution.id,)
    ).fetchone()
    (count,) = conn.execute("SELECT COUNT(*) FROM contribution_supersedes").fetchone()
    assert (raw, count) == (column, side_rows)


def test_every_missing_id_is_named(world: World) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="c_no1.*c_no2"):
        _run(world, _answer([{"op": "append"}]), supersedes="c_suite,c_no1,c_no2")


def test_an_admitted_two_id_note_retires_both(world: World) -> None:
    ops = [{"op": "supersede", "id": "c_suite"}, {"op": "append"}]  # the judge names only one
    outcome, _ = _run(world, _answer(ops), supersedes=BOTH)
    assert outcome.decision == "accept_as_directive"
    assert world.org_ids() == [outcome.contribution_id]


@pytest.mark.parametrize("named", ["c_tokens", BOTH])
def test_superseded_by_is_seen_for_every_named_id(world: World, named: str) -> None:
    _run(
        world, _answer([{"op": "supersede", "id": "c_tokens"}, {"op": "append"}]), supersedes=named
    )
    assert world.store.is_superseded("c_tokens")
    lost = review_pass.lost_rules(world.store, world.fleet, world.summaries)
    assert [f for f in lost if "c_tokens" in f["item_ids"]] == []


# -- replaces ------------------------------------------------------------------------------------


def _ops() -> list[dict]:
    return [{"op": "supersede", "id": "c_suite"}, {"op": "append"}]


def test_replacing_without_naming_is_declined_with_the_ids(world: World) -> None:
    outcome, client = _run(world, _answer(_ops(), replaces=["c_suite", "c_tokens"]))
    assert outcome.decision == "decline"
    assert outcome.reasoning == (
        "This note replaces c_suite, c_tokens without naming them. Resubmit with "
        "supersedes=[c_suite, c_tokens] naming each rule it replaces."
    )
    assert world.org_ids() == ["c_suite", "c_tokens"]
    assert client.messages.create.call_count == 1


def test_naming_one_of_two_is_declined_naming_the_missing_one(world: World) -> None:
    outcome, _ = _run(
        world, _answer(_ops(), replaces=["c_suite", "c_tokens"]), supersedes="c_suite"
    )
    assert outcome.decision == "decline"
    assert "replaces c_tokens without naming" in outcome.reasoning


def test_naming_both_is_admitted_and_retires_both(world: World) -> None:
    outcome, _ = _run(world, _answer(_ops(), replaces=["c_suite", "c_tokens"]), supersedes=BOTH)
    assert outcome.decision == "accept_as_directive"
    assert world.org_ids() == [outcome.contribution_id]


@pytest.mark.parametrize(
    "first", [_decline("It contradicts c_suite.", replaces=[]), _answer(_ops(), replaces=[])]
)
def test_an_unnamed_replacement_is_asked_once(world: World, first: dict) -> None:
    outcome, client = _run(world, first, _decline("Contradicts c_suite.", replaces=["c_suite"]))
    assert client.messages.create.call_count == 2
    assert outcome.decision == "decline" and "replaces c_suite without naming" in outcome.reasoning


def test_still_unnamed_after_the_ask_declines_as_today(world: World) -> None:
    outcome, client = _run(world, _decline("It contradicts c_suite.", replaces=[]))
    assert client.messages.create.call_count == 2
    assert outcome.reasoning == "It contradicts c_suite."


def test_an_answer_without_the_field_behaves_as_before(world: World) -> None:
    outcome, client = _run(world, _answer(_ops()))
    assert outcome.decision == "accept_as_directive" and client.messages.create.call_count == 1


def test_the_questions_are_enums_of_the_rendered_ids(world: World) -> None:
    _, client = _run(world, _answer([{"op": "append"}]))
    tool = client.messages.create.call_args_list[0].kwargs["tools"][0]
    schema = tool["input_schema"]["properties"]
    assert schema["replaces"]["items"]["enum"] == ["c_suite", "c_tokens"]
    assert "restates_operator" not in schema  # no operator directive rendered
    _, client = _judge(_accept_context(), content="The tag job ran.")
    tool = client.messages.create.call_args_list[0].kwargs["tools"][0]
    schema = tool["input_schema"]["properties"]
    assert schema["restates_operator"]["items"]["enum"] == [TAG.id]


# -- restates_operator ---------------------------------------------------------------------------


def test_a_cited_restatement_is_admitted() -> None:
    judgment, _ = _judge(_accept_context(restates_operator=[TAG.id]), content=CITED)
    assert judgment.decision == "accept_as_context"


def test_an_uncited_restatement_is_declined_with_the_cite_reason() -> None:
    judgment, _ = _judge(_accept_context(restates_operator=[TAG.id]), content=UNCITED)
    assert judgment.decision == "decline"
    assert judgment.reasoning == ungiven_operator_reason([TAG.id])
    assert judgment.new_summary is None


def test_a_cited_d14_decline_is_admitted_by_the_engine_without_an_ask() -> None:
    """The a7-005 shape."""
    judgment, client = _judge(_decline(ungiven_operator_reason([TAG.id])), content=CITED)
    asked = [c.kwargs["tools"][0]["name"] for c in client.messages.create.call_args_list]
    assert asked.count("submit_judgment") == 1  # the other calls are the usual gates
    assert judgment.decision == "accept_as_context"
    assert CITED in judgment.new_summary.context
    assert f"admitted by the engine: cited restatement of {TAG.id}" in " ".join(
        judgment.protocol_notes
    )
    assert any(e.kind == "engine_cited_admit" for e in judgment.metric_events)


def test_a_paraphrased_citation_stays_declined() -> None:
    judgment, _ = _judge(_decline(ungiven_operator_reason([TAG.id])), content=UNCITED)
    assert judgment.decision == "decline"


# -- the batch path ------------------------------------------------------------------------------


def _batch(first_text: str, first: dict, *, ops: list[dict] | None = None):  # noqa: ANN202
    one = replace(NEW_CONTRIBUTION, content=first_text, proposed_classification="context")
    two = replace(
        SECOND_CONTRIBUTION, content="The tag job ran.", proposed_classification="context"
    )
    answer = {
        "verdicts": [
            {"contribution_id": one.id, "reasoning": "Fine.", **first},
            {
                "contribution_id": two.id,
                "decision": "accept_as_context",
                "reasoning": "Fine.",
                "restates_operator": [],
            },
        ],
        "directive_ops": ops or [],
        "new_context": "The tag job ran.",
    }
    client = _client(answer)
    judgment = ScopeManager(client=client).judge_batch(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=EMPTY,
        recent_contributions=[],
        new_contributions=[one, two],
        operator_memory=MEMORY,
    )
    return judgment, client, one, two


def test_batch_an_uncited_restatement_declines_that_member_only() -> None:
    judgment, _, one, two = _batch(
        UNCITED, {"decision": "accept_as_context", "restates_operator": [TAG.id]}
    )
    assert [v.decision for v in judgment.verdicts] == ["decline", "accept_as_context"]
    assert judgment.verdicts[0].reasoning == ungiven_operator_reason([TAG.id])
    assert two.content in judgment.new_summary.context
    assert UNCITED not in judgment.new_summary.context


def test_batch_a_cited_d14_decline_is_admitted_by_the_engine() -> None:
    judgment, _, one, _two = _batch(
        CITED,
        {
            "decision": "decline",
            "reasoning": ungiven_operator_reason([TAG.id]),
            "restates_operator": [TAG.id],
        },
    )
    assert [v.decision for v in judgment.verdicts] == ["accept_as_context"] * 2
    assert CITED in judgment.new_summary.context


def _batch_replacing(w: World, *answers: dict, supersedes: str | None = None):  # noqa: ANN202
    """``judge_batch`` over the g_org summary: one member replaces rules, one is a plain note."""
    one = replace(
        NEW_CONTRIBUTION,
        content="No more rules.",
        proposed_classification="directive",
        supersedes=supersedes,
        contributor=replace(NEW_CONTRIBUTION.contributor, scope_id="g_org"),
    )
    two = replace(
        SECOND_CONTRIBUTION, content="The tag job ran.", proposed_classification="context"
    )
    client = _client(*[_batch_answer(one.id, two.id, a) for a in answers])
    judgment = ScopeManager(client=client).judge_batch(
        scope=w.fleet.get_scope("g_org"),
        stratum=w.fleet.strata[0],
        current_summary=w.summaries.read("g_org"),
        recent_contributions=[],
        new_contributions=[one, two],
    )
    return judgment, client, one


def _batch_answer(one: str, two: str, first: dict) -> dict:
    ops = [{**op, "contribution_id": one} for op in first.get("ops", [])]
    return {
        "verdicts": [
            {
                "contribution_id": one,
                "decision": first.get("decision", "accept_as_directive"),
                "reasoning": first.get("reasoning", "Fine."),
                "replaces": first["replaces"],
            },
            {
                "contribution_id": two,
                "decision": "accept_as_context",
                "reasoning": "Fine.",
                "replaces": [],
            },
        ],
        "directive_ops": ops,
        "new_context": "The tag job ran.",
    }


def test_batch_replacing_without_naming_declines_that_member(world: World) -> None:
    judgment, client, one = _batch_replacing(world, {"ops": _ops(), "replaces": ["c_suite"]})
    assert [v.decision for v in judgment.verdicts] == ["decline", "accept_as_context"]
    assert "replaces c_suite without naming" in judgment.verdicts[0].reasoning
    assert [d.id for d in judgment.new_summary.directives] == ["c_suite", "c_tokens"]
    assert all(op.contribution_id != one.id for op in judgment.directive_ops)


def test_batch_an_unnamed_replacement_is_asked_once(world: World) -> None:
    judgment, client, _ = _batch_replacing(
        world, {"ops": _ops(), "replaces": []}, {"ops": _ops(), "replaces": ["c_suite"]}
    )
    asked = [c.kwargs["tools"][0]["name"] for c in client.messages.create.call_args_list]
    assert asked.count("submit_batch_judgment") == 2
    assert judgment.verdicts[0].decision == "decline"


def test_a_foreign_note_naming_two_rules_is_held_for_both(world: World) -> None:
    """The authority gate reads every id: nothing is retired, both are reported held."""
    client = _client(_answer([{"op": "append"}], replaces=["c_suite", "c_tokens"]))
    outcome = run_contribution(
        scope=world.fleet.get_scope("g_org"),
        stratum=world.fleet.strata[0],
        content="No more rules.",
        proposed_classification="directive",
        subject=None,
        supersedes=BOTH,
        contributor=ContributorRef(
            scope_id="g_web", skill=None, session_id="s2", ts="2026-12-22T00:00:00Z"
        ),
        fleet=world.fleet,
        record_store=world.store,
        summary_store=world.summaries,
        scope_manager=ScopeManager(client=client),
        summary_max_words=500,
    )
    assert world.org_ids() == ["c_suite", "c_tokens"]
    line = world.summaries.read("g_org").context
    assert "c_suite" in line and "c_tokens" in line
    assert outcome.decision == "accept_as_context"


def test_a_null_answer_counts_as_answered_and_a_missing_one_does_not() -> None:
    assert verdict_questions.answers({"replaces": None})["replaces"] == []
    assert verdict_questions.answers({})["replaces"] is None


def test_the_questions_are_required_and_nullable(world: World) -> None:
    _, client = _run(world, _answer([{"op": "append"}]))
    schema = client.messages.create.call_args_list[0].kwargs["tools"][0]["input_schema"]
    assert "replaces" in schema["required"]
    assert schema["properties"]["replaces"]["type"] == ["array", "null"]


def test_an_attribution_the_judge_invents_in_a_context_op_is_re_asked_then_kept_verbatim() -> None:
    written = f"Releases are tagged, per operator directive {TAG.id}."
    op = {"op": "add", "text": written, "rests_on": [NEW_CONTRIBUTION.id]}
    answer = {
        "decision": "accept_as_context",
        "reasoning": "Fine.",
        "directive_ops": [],
        "context_ops": [op],
        "restates_operator": [],
    }
    judgment, client = _judge(answer, content="The tag job ran.")
    asked = [str(c.kwargs["messages"]) for c in client.messages.create.call_args_list]
    assert any("You attributed this to " in m for m in asked)
    assert written not in judgment.new_summary.context
    assert "The tag job ran." in judgment.new_summary.context
