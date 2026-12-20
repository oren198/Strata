"""1.24.1 S1 (spec-1241 section 5): every operator-facing check, run against the aged store, with
the expected numbers pinned. Marked ``aged_store`` (``pytest -m aged_store``); also in the normal
suite. The numbers are what a correct 1.24.1 prints. On 1.24.0 (af13775) the checks that touch the
waiting counts, the review pass or the refresh queue are RED; the rest are guards."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from strata import health
from strata.__main__ import main
from tests.fixtures.aged_store import (
    DUPLICATES,
    FULL_SUMMARY_WORDS,
    WORD_BUDGET,
    AgedStore,
    build_aged_store,
    words,
)

pytestmark = pytest.mark.aged_store

#: scope -> judge-queue depth the operator should see: only REAL rows that wait for a judge
WAITING = {"g_live": 3, "g_quiet": 0, "g_idle": 0, "g_full": 0}


@pytest.fixture
def aged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    """The CLI reads the wall clock, so the store is anchored on it (ages are offsets)."""
    a = build_aged_store(tmp_path / "aged", anchor=datetime.now(UTC))
    a.env(monkeypatch)
    yield a
    a.close()


def _cli(capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    capsys.readouterr()
    assert main(list(argv)) == 0
    return capsys.readouterr().out


def test_the_fixture_is_the_shape_the_spec_describes(aged: AgedStore) -> None:  # guard
    assert FULL_SUMMARY_WORDS - 50 <= aged.ids["full_words"] <= WORD_BUDGET
    full = aged.summaries.read("g_full")
    assert (
        words(full.context) + sum(words(d.content) for d in full.directives)
        == (aged.ids["full_words"])
    )
    assert aged.fleet.get_scope("g_gone") is None
    assert len(aged.ids["idle_refresh"]) == 5 and len(aged.ids["quiet_refresh"]) == 2


def test_operator_alerts_shows_only_the_real_wait(
    aged: AgedStore, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = json.loads(_cli(capsys, "operator", "alerts", "--json"))
    assert [(r["scope_id"], r["trigger"]) for r in rows] == [("g_live", "no_success_hours")]
    assert rows[0]["detail"]["waiting"] == WAITING["g_live"]


def test_health_counts_only_the_judge_queue(aged: AgedStore) -> None:
    for scope, expected in WAITING.items():
        got = health.waiting_contributions(aged.store, scope_id=scope)
        assert len(got) == expected, scope
    ages = health.pending_ages(aged.store, scope_id="g_live", now=aged.anchor)
    assert ages["waiting"] == {"<1h": 0, "<1d": 1, "<7d": 1, "older": 1}
    assert ages["failed_by_class"] == {"JudgeOutputTruncated": 1}  # guard half


def test_stats_memory_text_and_json(aged: AgedStore, capsys: pytest.CaptureFixture[str]) -> None:
    """PROPOSED key ``refresh_queue`` (scope -> depth) and a text line "refresh queue"."""
    report = json.loads(_cli(capsys, "stats", "memory", "--json"))
    for scope, expected in WAITING.items():
        assert report["scopes"][scope]["waiting"] == expected, scope
    assert report["refresh_queue"] == {"g_idle": 5}
    full = report["scopes"]["g_full"]
    assert (full["context_words"], full["context_budget"]) == (aged.ids["full_words"], WORD_BUDGET)
    text = _cli(capsys, "stats", "memory")
    assert "g_live" in text and "waiting 3" in text
    (line,) = [ln for ln in text.splitlines() if "refresh queue" in ln.lower()]
    assert "g_idle" in line and "5" in line


def test_review_pass_no_judge_findings(aged: AgedStore, capsys: pytest.CaptureFixture[str]) -> None:
    report = json.loads(_cli(capsys, "review-pass", "--no-judge", "--json"))
    by_kind: dict[str, list[dict]] = {}
    for f in report["findings"]:
        by_kind.setdefault(f["kind"], []).append(f)
    lost = by_kind["lost_rule"]  # 3 distinct rules and 1 group of identical rows
    assert len(lost) == 3 + 1
    (group,) = [f for f in lost if len(f["item_ids"]) > 1]
    assert sorted(group["item_ids"]) == sorted(aged.ids["dupes"]) and group["count"] == DUPLICATES
    flagged = {i for f in lost for i in f["item_ids"]}
    assert aged.ids["retired"] not in flagged and aged.ids["superseded"] not in flagged
    stuck = {i for f in by_kind["stuck_item"] for i in f["item_ids"]}
    assert stuck == {
        aged.ids["new"],
        aged.ids["never"],  # no attempt, past stuck_after_minutes
        aged.ids["held_condense"],
        aged.ids["pending_notice"],
    }  # fmt: skip: never a refresh row, an engine note, a row with an attempt, or g_gone's rows


def test_digest_text_and_json(aged: AgedStore, capsys: pytest.CaptureFixture[str]) -> None:
    report = json.loads(_cli(capsys, "digest", "--json"))
    for scope, expected in WAITING.items():
        assert report["health"][scope]["waiting"] == expected, scope
    text = _cli(capsys, "digest")
    live = next(ln for ln in text.splitlines() if ln.lstrip().startswith("g_live"))
    assert "waiting 3" in live
    assert "waiting 0" in next(ln for ln in text.splitlines() if ln.lstrip().startswith("g_idle"))


def test_operator_pending_lists_the_one_escalated_notice(  # guard
    aged: AgedStore, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = json.loads(_cli(capsys, "operator", "pending", "--json"))
    assert [r["item_id"] for r in rows] == ["pn_aged"]
