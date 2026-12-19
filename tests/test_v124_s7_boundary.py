"""Slice 6 (ADR 0020 D5): a scope is told only what its own perspective already holds. The judge
call for scope X sees its siblings' rules, so the free reason text of a finding must not carry them
back to X: not in X's report row, not in the candidate note on X's directive. The operator's report
keeps the full reason."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from strata import review_pass
from tests.v124_s7_support import (
    API_RULE,
    FakeJudge,
    World,
    add_directive_row,
    seed_siblings,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def _words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9 ]+", " ", text.lower()).split()


def _shingles(text: str, n: int = 6) -> set[tuple[str, ...]]:
    w = _words(text)
    return {tuple(w[i : i + n]) for i in range(len(w) - n + 1)}


def _leaks(text: str) -> bool:
    return bool(_shingles(text) & _shingles(API_RULE))


@pytest.fixture
def w(tmp_path: Path):  # noqa: ANN201
    world = World(tmp_path)
    seed_siblings(world)
    add_directive_row(world, "r_web", "g_web")
    add_directive_row(world, "r_api", "g_api")
    yield world
    world.close()


def _run(w: World, findings: list[dict]) -> dict:
    return review_pass.run(
        w.store, w.fleet, w.summaries, judge=FakeJudge({"g_web": findings}), now=NOW
    )


def _scope_row(w: World) -> dict:
    return dict(
        w.store._conn.execute(  # noqa: SLF001
            "SELECT * FROM review_reports WHERE recipient_scope = 'g_web'"
        ).fetchone()
    )


def _operator_row(w: World) -> dict:
    return dict(
        w.store._conn.execute(  # noqa: SLF001
            "SELECT * FROM review_reports WHERE recipient_scope = 'operator'"
        ).fetchone()
    )


def _note(w: World) -> str:
    (cand,) = w.store.list_retirement_candidates(scope_id="g_web")
    return cand.note or ""


def test_a_reason_quoting_a_sibling_rule_never_reaches_the_scope(w: World) -> None:
    reason = f"r_web is stale; compare with the other team: {API_RULE}"
    _run(w, [{"kind": "stale_attribution", "item_ids": ["r_web"], "reason": reason}])
    assert not _leaks(_scope_row(w)["reason"] or "")
    assert not _leaks(_note(w))
    assert "review pass: stale_attribution on r_web" in _note(w)
    assert API_RULE in _operator_row(w)["reason"]  # the operator keeps the full reason


def test_a_finding_that_cited_a_sibling_id_gets_only_the_fixed_text(w: World) -> None:
    _run(
        w,
        [{"kind": "stale_attribution", "item_ids": ["r_web", "r_api"], "reason": "harmless words"}],
    )
    assert _scope_row(w)["reason"] == "review pass: stale_attribution on r_web"
    assert _note(w) == "review pass: stale_attribution on r_web"
    assert _operator_row(w)["reason"] == "harmless words"
    assert "r_api" not in _scope_row(w)["item_ids_json"]


def test_a_clean_reason_passes_and_a_five_word_overlap_is_not_a_quote(w: World) -> None:
    reason = "r_web waives it; they must never cache access tokens either"  # 5 shared words
    _run(w, [{"kind": "stale_attribution", "item_ids": ["r_web"], "reason": reason}])
    assert _scope_row(w)["reason"] == reason
    assert reason in _note(w)


def test_the_filter_ignores_case_and_punctuation(w: World) -> None:
    reason = "r_web: API  services, MUST never cache -- access tokens!"
    _run(w, [{"kind": "stale_attribution", "item_ids": ["r_web"], "reason": reason}])
    assert _scope_row(w)["reason"] == "review pass: stale_attribution on r_web"


def test_a_scope_facing_reason_may_quote_its_own_and_its_ancestors_rules(w: World) -> None:
    reason = "r_web waives c_suite: Web services may cache access tokens for up to an hour."
    _run(w, [{"kind": "contradiction", "item_ids": ["r_web", "c_suite"], "reason": reason}])
    assert _scope_row(w)["reason"] == reason
