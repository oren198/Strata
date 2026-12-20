"""Slice 6 (ADR 0020 D3): the judge check. One call per scope, read UNLOCKED, a new tool
``submit_review_findings``; findings go through the EXISTING acts only (a ``judge_proposal``
candidate, the pending list); unknown ids are dropped; ``--no-judge`` makes no call."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest

from strata import review_pass
from tests.v124_s7_support import (
    FakeJudge,
    World,
    add_note,
    count,
    lock_held_by_anyone,
    message_scope,
    put_rules,
    rule,
    seed_siblings,
    tree_bytes,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


@pytest.fixture
def w(tmp_path: Path):  # noqa: ANN201
    world = World(tmp_path)
    seed_siblings(world)
    yield world
    world.close()


def _run(w: World, judge: FakeJudge | None, **kw) -> dict:  # noqa: ANN003
    return review_pass.run(w.store, w.fleet, w.summaries, judge=judge, now=NOW, **kw)


def _own_contradiction() -> list[dict]:
    return [
        {"kind": "contradiction", "item_ids": ["r_web", "c_suite"], "reason": "r_web waives it"}
    ]


def test_one_call_per_scope_each_carrying_its_scope_marker(w: World) -> None:
    judge = FakeJudge()
    report = _run(w, judge)
    assert sorted(s for s, _m in judge.calls) == ["g_api", "g_org", "g_web"]
    assert all(message_scope(m) == s for s, m in judge.calls)
    assert report["judge_calls"] == 3 and report["skipped"] == []


def test_a_scopes_message_holds_its_binding_perspective_and_the_sibling_rules_only(
    w: World,
) -> None:
    judge = FakeJudge()
    _run(w, judge)
    web = dict(judge.calls)["g_web"]
    for text in ("r_web", "c_suite", "c_tokens", "r_api"):  # own, ancestors, the sibling's rule
        assert text in web, text
    assert "SECRET-API-CONTEXT-LINE" not in web  # a sibling's context never travels


def test_a_finding_in_a_scopes_own_memory_is_filed_as_a_judge_proposal(w: World) -> None:
    report = _run(w, FakeJudge({"g_web": _own_contradiction()}))
    (cand,) = w.store.list_retirement_candidates(scope_id="g_web")
    assert (cand.directive_id, cand.ground, cand.state) == ("r_web", "judge_proposal", "open")
    assert "contradiction" in (cand.note or "") and "r_web waives it" in (cand.note or "")
    assert [f["kind"] for f in report["findings"]] == ["contradiction"]
    assert w.store.list_retirement_candidates(scope_id="g_api") == []  # nobody else is told


def test_the_pass_writes_no_directive_no_summary_no_contribution_and_retires_nothing(
    w: World,
) -> None:
    root = Path(w.summaries.summaries_dir)
    before, rows = tree_bytes(root), count(w, "contributions")
    _run(w, FakeJudge({"g_web": _own_contradiction()}))
    assert tree_bytes(root) == before and count(w, "contributions") == rows
    assert count(w, "retirements") == 0 and count(w, "operator_acts") == 0
    assert [d.id for d in w.summaries.read("g_web").directives] == ["r_web"]  # still binds


def test_unknown_item_ids_are_dropped_with_a_warning(
    w: World, caplog: pytest.LogCaptureFixture
) -> None:
    findings = [
        {"kind": "contradiction", "item_ids": ["r_web", "c_nope"], "reason": "partly invented"},
        {"kind": "stale_attribution", "item_ids": ["c_ghost"], "reason": "all invented"},
    ]
    with caplog.at_level(logging.WARNING):
        report = _run(w, FakeJudge({"g_web": findings}))
    assert [f["item_ids"] for f in report["findings"]] == [["r_web"]]  # the second finding is gone
    assert "c_nope" in caplog.text and "c_ghost" in caplog.text


def test_an_unknown_kind_is_dropped(w: World) -> None:
    report = _run(
        w, FakeJudge({"g_web": [{"kind": "gossip", "item_ids": ["r_web"], "reason": "x"}]})
    )
    assert report["findings"] == []


def test_no_judge_makes_zero_calls(w: World) -> None:
    judge = FakeJudge({"g_web": _own_contradiction()})
    report = _run(w, None)
    assert report["judge_calls"] == 0 and judge.calls == [] and report["findings"] == []


def test_max_judge_calls_stops_the_pass_and_reports_the_skipped_scopes(
    w: World, tmp_path: Path
) -> None:
    cfg = tmp_path / "cfg" / ".strata" / "config.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("[review_pass]\nmax_judge_calls = 2\n")
    judge = FakeJudge()
    report = _run(w, judge, config_path=cfg)
    assert report["judge_calls"] == 2 and len(judge.calls) == 2
    assert len(report["skipped"]) == 1
    assert set(report["skipped"]) | {s for s, _m in judge.calls} == {"g_org", "g_web", "g_api"}


def test_scopes_can_be_chosen(w: World) -> None:
    judge = FakeJudge()
    report = _run(w, judge, scopes=["g_web"])
    assert [s for s, _m in judge.calls] == ["g_web"] and report["scopes"] == ["g_web"]


def test_no_scope_lock_is_held_while_the_judge_thinks(w: World) -> None:
    judge = FakeJudge()
    held: list[bool] = []
    judge.on_call = lambda scope: held.append(
        any(lock_held_by_anyone(s) for s in ("g_org", "g_web", "g_api"))
    )
    _run(w, judge)
    assert held == [False, False, False]


def test_the_call_reads_unlocked_and_a_scope_write_during_it_does_not_fail_the_pass(
    w: World,
) -> None:
    judge = FakeJudge()
    judge.on_call = lambda scope: put_rules(w, "g_web", [rule("r_web2", "Changed.", "g_web")])
    report = _run(w, judge)  # the summary changed under the pass: it still completes
    assert report["error"] is None


# -- the stale_directive kind (CEO addition 1) ---------------------------------------------------


def _stale() -> list[dict]:
    return [
        {
            "kind": "stale_directive",
            "item_ids": ["r_web", "n_new_1", "n_unknown"],
            "reason": "the web team has moved to short-lived tokens",
        }
    ]


def test_a_stale_directive_goes_to_the_issuing_scope_and_the_operator_never_a_retire(
    w: World,
) -> None:
    add_note(w, "n_new_1", "g_web", "Web now uses tokens that expire in five minutes.")
    root = Path(w.summaries.summaries_dir)
    before = tree_bytes(root)
    report = _run(w, FakeJudge({"g_web": _stale()}))
    (found,) = [f for f in report["findings"] if f["kind"] == "stale_directive"]
    assert found["scope_id"] == "g_web" and found["item_ids"] == ["r_web", "n_new_1"]
    (cand,) = w.store.list_retirement_candidates(scope_id="g_web")
    assert cand.directive_id == "r_web" and "stale_directive" in (cand.note or "")
    assert count(w, "retirements") == 0 and tree_bytes(root) == before  # nothing retired
    assert found["route"] == {"operator": True, "scope": "g_web", "parent": None}


def test_the_stale_directive_message_shows_the_newer_notes(w: World) -> None:
    add_note(w, "n_new_1", "g_web", "Web now uses tokens that expire in five minutes.")
    judge = FakeJudge()
    _run(w, judge)
    web = dict(judge.calls)["g_web"]
    assert "n_new_1" in web and "five minutes" in web


# -- the tool and its cost ----------------------------------------------------------------------


def test_the_real_tool_is_submit_review_findings_and_its_calls_are_kind_review_pass() -> None:
    from strata.judge_usage import call_kind_from_request

    request = {
        "tools": [{"name": review_pass.REVIEW_TOOL_NAME}],
        "tool_choice": {"type": "tool", "name": review_pass.REVIEW_TOOL_NAME},
        "messages": [{"role": "user", "content": "SCOPE: Web (id=g_web)\n..."}],
    }
    assert review_pass.REVIEW_TOOL_NAME == "submit_review_findings"
    assert call_kind_from_request(request) == "review_pass"
    kinds = review_pass.REVIEW_TOOL["input_schema"]["properties"]["findings"]["items"]["properties"]
    assert set(kinds["kind"]["enum"]) >= {
        "contradiction",
        "stale_attribution",
        "expiry_passed",
        "stale_directive",
    }


def test_scope_manager_review_makes_one_call_and_returns_the_tool_input() -> None:
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from strata.scope_manager import ScopeManager

    block = SimpleNamespace(
        type="tool_use",
        id="toolu_1",
        name="submit_review_findings",
        input={"findings": [{"kind": "contradiction", "item_ids": ["a", "b"], "reason": "x"}]},
    )
    client = MagicMock()
    client.messages.create.return_value = SimpleNamespace(
        content=[block],
        stop_reason="tool_use",
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )
    out = ScopeManager(client=client).review(scope_id="g_web", user_message="SCOPE: W (id=g_web)")
    assert out["findings"][0]["kind"] == "contradiction"
    (call,) = client.messages.create.call_args_list
    assert call.kwargs["tool_choice"]["name"] == "submit_review_findings"
