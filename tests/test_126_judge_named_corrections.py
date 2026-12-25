"""#302: a clear correction of one of the scope's own rules replaces it, the judge naming which."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from strata import derived_metrics, freshness, review
from strata.app import rejudge_contribution, run_contribution
from strata.fleet_config import FleetConfig
from strata.forgetting import restore_directive
from strata.forgetting_surface import forgetting_metrics
from strata.history import history_of
from strata.record_store import ContributorRef, RecordStore
from strata.scope_manager import ScopeManager
from strata.settings import get_settings
from strata.summary_store import Directive, ScopeSummary
from tests.test_freshness import NUDGE_MIN_READS, _env, _make_project, _seed_reads, _session_store
from tests.test_scope_manager import _fake_response
from tests.v121_126_support import STAMP, SUITE, TOKENS, World

NOTE = "Correction: run the smoke tests, not the full test suite, before publishing a release."
STORED = "run the smoke tests, not the full test suite, before publishing a release."
BY = "judge-named-correction"


def _answer(status: str | None = "one", ids: tuple = ("c_suite",), **over) -> dict:
    answer = {
        "decision": "accept_as_directive",
        "reasoning": "It states a new value.",
        "directive_ops": [{"op": "append"}],
        "replaces": list(ids),
        "correction": None if status is None else {"status": status, "ids": list(ids)},
    }
    return {**answer, **over}


def _propose(
    w: World,
    answer: dict,
    *,
    content: str = NOTE,
    scope_id: str = "g_org",
    contributor_scope: str | None = None,
    received_via: str | None = None,
    drafted_by: str | None = None,
    supersedes: str | None = None,
    config: Path | None = None,
):
    client = MagicMock()
    client.messages.create.return_value = _fake_response(answer)
    scope = w.fleet.get_scope(scope_id)
    outcome = run_contribution(
        scope=scope,
        stratum=next(s for s in w.fleet.strata if s.id == scope.stratum_id),
        content=content,
        proposed_classification="directive",
        subject=None,
        supersedes=supersedes,
        contributor=ContributorRef(
            scope_id=contributor_scope or scope_id,
            skill=None,
            session_id="s_sender",
            ts="2026-12-25T09:00:00Z",
        ),
        received_via=received_via,
        **({} if drafted_by is None else {"drafted_by": drafted_by}),
        scope_manager=ScopeManager(client=client, config_path=config),
        summary_max_words=500,
        **w.kw(),
    )
    return outcome, client


def _rules(w: World, scope_id: str = "g_org") -> dict[str, str]:
    return {d.id: d.content for d in w.summaries.read(scope_id).directives}


def _offered(client: MagicMock) -> bool:
    tool = client.messages.create.call_args_list[0].kwargs["tools"][0]
    return "correction" in tool["input_schema"]["properties"]


def _shadow(w: World) -> list[dict]:
    rows = w.store.list_metric_events(kind="correction_guard_shadow")
    return [row["detail"] for row in rows]


def test_a_clear_correction_replaces_the_rule_the_judge_names(tmp_path: Path) -> None:
    w = World(tmp_path)
    outcome, client = _propose(w, _answer())
    assert _offered(client)
    assert outcome.decision == "accept_as_directive"
    assert _rules(w) == {"c_tokens": TOKENS, outcome.contribution_id: STORED}
    # the sender is told what was replaced, and one row of the record says it too
    note = w.store.get_judgment(outcome.contribution_id).notes
    for text in (outcome.reasoning, note):
        assert "c_suite" in text and SUITE in text and "s_sender" in text
        assert "referent identified by the judge" in text
    assert w.store.get_contribution(outcome.contribution_id).content == NOTE
    assert w.store.get_contribution(outcome.contribution_id).supersedes is None
    row = w.store.retirement_for_directive("c_suite")
    assert (row.retired_by, row.evidence_contribution_id) == (BY, outcome.contribution_id)


def test_a_note_without_the_label_is_stored_as_sent(tmp_path: Path) -> None:
    w = World(tmp_path)
    outcome, _ = _propose(w, _answer(), content=STORED)
    assert _rules(w)[outcome.contribution_id] == STORED


def _own_rule(w: World, text: str) -> str:
    """A rule of g_org that came in as a note, so the record has a history for it."""
    outcome, _ = _propose(w, _answer(status=None, ids=()), content=text)
    return outcome.contribution_id


def test_the_history_names_the_sender_and_the_judge(tmp_path: Path) -> None:
    w = World(tmp_path)
    old = _own_rule(w, "Sign every tag.")
    outcome, _ = _propose(w, _answer(ids=(old,)), content="Sign every second tag.")
    steps = history_of(old, record_store=w.store, summary_store=w.summaries)["steps"]
    (step,) = [s for s in steps if s["step"] == "superseded"]
    assert (step["by"], step["ref"]) == ("g_org", outcome.contribution_id)
    assert step["reason"] == (
        f"Superseded by s_sender's correction {outcome.contribution_id}; referent identified by "
        "the judge"
    )
    assert not [s for s in steps if s["step"] == "retired"]


def test_stats_count_it_as_superseded_and_never_as_forgetting(tmp_path: Path) -> None:
    w = World(tmp_path)
    old = _own_rule(w, "Sign every tag.")
    _propose(w, _answer(ids=(old,)), content="Sign every second tag.")
    counts = derived_metrics.m4_rules(w.store._conn, w.fleet, w.summaries, None, None)["scopes"][
        "g_org"
    ]
    assert (counts["superseded"], counts["retired"], counts["lapsed"]) == (1, 0, 0)
    forgot = forgetting_metrics(w.store, scope_ids=["g_org"])
    assert [forgot[k] for k in ("lapses", "releases", "retractions", "condition_judged")] == [0] * 4


def test_the_replaced_rule_can_be_restored(tmp_path: Path) -> None:
    w = World(tmp_path)
    outcome, _ = _propose(w, _answer())
    actor = ContributorRef(scope_id="g_org", skill=None, session_id="s_back", ts=STAMP)
    restore_directive("c_suite", "The correction was wrong.", actor, **w.kw())
    assert _rules(w)["c_suite"] == SUITE and outcome.contribution_id in _rules(w)


@pytest.mark.parametrize(
    "note, expected",
    [
        ("Run the smoke tests, not the full test suite, before a release.", ("pass", "pass")),
        ("Publishing needs a sign-off, not 3 reviewers.", ("stop", "pass")),
        ("Pangolins nest on Tuesdays.", ("n/a", "stop")),
    ],
)
def test_the_two_guards_only_record_what_they_would_have_done(
    tmp_path: Path, note: str, expected: tuple[str, str]
) -> None:
    w = World(tmp_path)
    outcome, _ = _propose(w, _answer(), content=note)
    assert outcome.decision == "accept_as_directive" and "c_suite" not in _rules(w)
    (seen,) = _shadow(w)
    assert (seen["old_value"], seen["subject"]) == expected


@pytest.mark.parametrize(
    "answer",
    [
        _answer(ids=("c_missing",)),
        _answer(replaces=["c_suite", "c_tokens"]),
        _answer(directive_ops=[{"op": "append"}, {"op": "supersede", "id": "c_tokens"}]),
        _answer(ids=("c_suite", "c_tokens")),  # "one" with two ids
    ],
    ids=["unknown id", "a second rule replaced", "a second rule superseded", "two ids"],
)
def test_the_engine_does_not_act_on_an_answer_it_cannot_check(tmp_path: Path, answer: dict) -> None:
    w = World(tmp_path)
    _propose(w, answer)
    assert _rules(w)["c_suite"] == SUITE and w.store.retirement_for_directive("c_suite") is None


def test_a_note_the_judge_declines_is_never_turned_into_a_replacement(tmp_path: Path) -> None:
    w = World(tmp_path)
    outcome, _ = _propose(w, _answer(decision="decline", directive_ops=[]))
    assert outcome.decision == "decline" and _rules(w) == {"c_suite": SUITE, "c_tokens": TOKENS}


def test_a_context_admit_does_not_replace(tmp_path: Path) -> None:
    w = World(tmp_path)
    outcome, _ = _propose(w, _answer(decision="accept_as_context", directive_ops=[]))
    assert outcome.decision == "decline"  # the name rule, as before
    assert _rules(w)["c_suite"] == SUITE


def test_no_matching_rule_is_judged_as_before(tmp_path: Path) -> None:
    w = World(tmp_path)
    outcome, _ = _propose(w, _answer(status=None, ids=()), content="Log every release.")
    assert outcome.decision == "accept_as_directive" and len(_rules(w)) == 3
    assert "referent" not in outcome.reasoning


def test_several_candidates_are_sent_back_with_their_ids(tmp_path: Path) -> None:
    w = World(tmp_path)
    outcome, _ = _propose(w, _answer("several", ("c_suite", "c_tokens"), replaces=[]))
    assert outcome.decision == "decline"
    assert "supersedes=[c_suite, c_tokens]" in outcome.reasoning
    assert _rules(w) == {"c_suite": SUITE, "c_tokens": TOKENS}


def test_a_declined_change_that_names_nothing_is_told_to_name_the_rule(tmp_path: Path) -> None:
    w = World(tmp_path)
    answer = _answer("unspecified", (), replaces=[], decision="decline", directive_ops=[])
    outcome, _ = _propose(w, answer, content="Make that 30 instead.")
    assert outcome.decision == "decline" and "without saying which" in outcome.reasoning
    assert "It states a new value." in outcome.reasoning  # the judge's own reason stays


def test_an_admit_answered_unspecified_is_judged_exactly_as_null(tmp_path: Path) -> None:
    seen = []
    for name, status in (("null", None), ("unspecified", "unspecified")):
        (tmp_path / name).mkdir()
        w = World(tmp_path / name)
        answer = _answer(status, (), replaces=[])
        outcome, _ = _propose(w, answer, content="The chalk is refilled on Thursdays.")
        judgment = w.store.get_judgment(outcome.contribution_id)
        strip = lambda text: text.replace(outcome.contribution_id, "ID")  # noqa: B023, E731
        seen.append(
            (
                outcome.decision,
                outcome.reasoning,
                strip(judgment.notes),
                sorted(strip(f"{k}={v}") for k, v in _rules(w).items()),
                w.store.list_retirements(scope_id="g_org"),
            )
        )
    assert seen[0] == seen[1] and seen[0][0] == "accept_as_directive"


@pytest.mark.parametrize(
    "over",
    [
        {"received_via": "http"},
        {"received_via": "http+token"},
        {"drafted_by": "freshness"},
        {"contributor_scope": "g_web"},
        {"supersedes": "c_tokens"},
    ],
    ids=["http", "http+token", "freshness", "a child's proposal", "explicit supersedes"],
)
def test_the_field_is_offered_to_a_bound_sender_only(tmp_path: Path, over: dict) -> None:
    w = World(tmp_path)
    if "supersedes" in over:
        w.store._conn.execute(
            "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
            "contributor_scope_id, contributor_session_id, contributor_ts) "
            "VALUES ('c_tokens', 'g_org', 'seeded', 'directive', 'g_org', 's', 't')"
        )
        w.store._conn.commit()
    outcome, client = _propose(w, _answer(), **over)
    assert not _offered(client)
    assert w.store.retirement_for_directive("c_suite") is None
    assert "referent" not in outcome.reasoning


def test_a_rule_that_is_inherited_is_never_replaced(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.summaries.write(
        "g_web",
        ScopeSummary(
            scope_id="g_web",
            directives=[
                Directive(
                    id="c_web",
                    content="Ship on Mondays.",
                    source_scope_id="g_web",
                    created_at=STAMP,
                )
            ],  # fmt: skip
            context="",
            updated_at=STAMP,
        ),
    )
    _propose(w, _answer(ids=("c_suite",)), scope_id="g_web")
    assert _rules(w)["c_suite"] == SUITE and "c_web" in _rules(w, "g_web")
    assert w.store.retirement_for_directive("c_suite") is None


def test_setting_0_asks_and_does_nothing_new(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text("[judge]\njudge_named_corrections = 0\n")
    w = World(tmp_path)
    outcome, client = _propose(w, _answer(), config=config)
    assert not _offered(client)
    assert outcome.decision == "decline" and _rules(w)["c_suite"] == SUITE  # the name rule


def test_the_field_adds_nothing_else_to_the_request(tmp_path: Path) -> None:
    off = tmp_path / "off.toml"
    off.write_text("[judge]\njudge_named_corrections = 0\n")
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _, without = _propose(World(tmp_path / "a"), _answer(), config=off)
    _, with_it = _propose(World(tmp_path / "b"), _answer())
    old = without.messages.create.call_args_list[0].kwargs
    new = with_it.messages.create.call_args_list[0].kwargs
    schema = new["tools"][0]["input_schema"]
    added = schema["properties"]["correction"]
    assert "presents itself as a change" in added["description"]
    assert added["properties"]["ids"]["items"]["enum"] == ["c_suite", "c_tokens"]
    stripped = json.loads(json.dumps(new["tools"]))
    stripped[0]["input_schema"]["properties"].pop("correction")
    stripped[0]["input_schema"]["required"].remove("correction")
    assert stripped == old["tools"]
    assert json.dumps(new["system"]) != json.dumps(old["system"])
    assert "presents itself as a change" in json.dumps(new["system"])


@pytest.mark.parametrize("level", ["supervised", "manual", "review"])
def test_a_held_correction_retires_nothing_until_approved(tmp_path: Path, level: str) -> None:
    w = World(tmp_path, {"g_org": 1} if level == "review" else None)
    if level != "review":
        path = tmp_path / "fleet.yaml"
        raw = yaml.safe_load(path.read_text())
        raw["automation"] = level
        path.write_text(yaml.dump(raw))
        w.fleet = FleetConfig.load(path)
    outcome, _ = _propose(w, _answer())
    assert _rules(w)["c_suite"] == SUITE and w.store.retirement_for_directive("c_suite") is None
    review.approve(outcome.contribution_id, operator="op", **w.kw())
    assert "c_suite" not in _rules(w) and outcome.contribution_id in _rules(w)
    assert w.store.retirement_for_directive("c_suite").retired_by == BY
    assert len(w.store.list_retirements(scope_id="g_org")) == 1


def test_a_rejudge_changes_nothing_a_second_time(tmp_path: Path) -> None:
    w = World(tmp_path)
    outcome, _ = _propose(w, _answer())
    again = rejudge_contribution(
        outcome.contribution_id,
        fleet=w.fleet,
        record_store=w.store,
        summary_store=w.summaries,
        scope_manager=ScopeManager(client=MagicMock()),
        summary_max_words=500,
    )
    assert again.decision == outcome.decision
    assert len(w.store.list_retirements(scope_id="g_org")) == 1


def test_the_freshness_check_marks_what_it_drafts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _make_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    _seed_reads(_session_store(paths), NUDGE_MIN_READS, session_id="sess_drafted")
    draft = freshness.EvaluatorDraft(content="A fact.", classification="context", subject="s")
    client = MagicMock()
    client.messages.create.return_value = _fake_response(_answer(None, (), decision="decline"))
    with patch("anthropic.Anthropic", return_value=client):
        freshness.run_evaluator(
            session_id="sess_drafted",
            transcript_path="/tmp/t.jsonl",
            env=_env(paths),
            draft_fn=lambda *_a, **_k: draft,
        )
    get_settings.cache_clear()
    with RecordStore(paths["db"]) as rs:
        (note,) = rs.list_contributions(scope_id="g_root")
        assert rs.drafted_by(note.id) == "freshness" and note.received_via is None


def test_a_judge_cannot_claim_the_engines_mark_on_an_op(tmp_path: Path) -> None:
    w = World(tmp_path)
    forged = [{"op": "append"}, {"op": "supersede", "id": "c_suite", "judge_named": True}]
    _propose(w, _answer(None, (), directive_ops=forged, replaces=[]))
    assert _rules(w)["c_suite"] == SUITE and w.store.retirement_for_directive("c_suite") is None
