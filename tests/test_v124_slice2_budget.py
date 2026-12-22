"""ADR 0020 D4, slice 2: the summary budget counts the context only.

A scope's directives are never trimmed to fit a budget, so they are not counted against
``summary_max_words``; the overflow re-ask fires on the context alone and says so. The report-only
description suggestion keeps counting all of a scope's memory.
"""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from strata.scope_manager import (
    ScopeManager,
    _all_memory_word_count,
    _summary_word_count,
    suggest_description,
)
from strata.summary_store import Directive, ScopeSummary
from tests.test_scope_manager import NEW_CONTRIBUTION, SCOPE, STRATUM, _fake_response

pytestmark = pytest.mark.usefixtures("relation_stub")


def _directive(i: int, words: int) -> Directive:
    return Directive(
        id=f"c_big{i:03d}",
        content=" ".join(f"w{i}x{n}" for n in range(words)),
        source_scope_id=SCOPE.id,
        source_skill=None,
        created_at="2026-01-01T00:00:00+00:00",
    )


def _summary(directive_words: int, context_words: int) -> ScopeSummary:
    return ScopeSummary(
        scope_id=SCOPE.id,
        directives=[
            _directive(0, directive_words // 2),
            _directive(1, directive_words - directive_words // 2),
        ],
        context=" ".join(f"c{n}" for n in range(context_words)),
        updated_at="2026-04-01T09:00:00Z",
    )


def _judge(summary: ScopeSummary, new_context: str, *answers: str):
    client = MagicMock()
    payloads = [new_context, *answers]
    client.messages.create.side_effect = [
        _fake_response(
            {
                "decision": "accept_as_context",
                "reasoning": "ok",
                "directive_ops": [],
                "new_context": ctx,
            }
        )
        for ctx in payloads
    ]
    judgment = ScopeManager(client=client).judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=summary,
        recent_contributions=[],
        new_contribution=replace(NEW_CONTRIBUTION, proposed_classification="context"),
        summary_max_words=500,
    )
    return judgment, client


def _calls(client: MagicMock) -> list[str]:
    return [
        str(c.kwargs.get("messages"))
        for c in client.messages.create.call_args_list
        if (c.kwargs.get("tool_choice") or {}).get("name") == "submit_judgment"
    ]


def test_the_word_count_is_the_context_only_and_the_description_helper_counts_all() -> None:
    summary = _summary(directive_words=600, context_words=10)
    assert _summary_word_count(summary) == 10
    assert _all_memory_word_count(summary) == 610
    assert suggest_description(summary, 100) is not None  # all memory, as before (report-only)
    assert suggest_description(_summary(50, 10), 100) is None


def test_directives_over_the_budget_with_the_context_under_it_never_re_ask() -> None:
    summary = _summary(directive_words=700, context_words=20)
    context = " ".join(f"c{n}" for n in range(20)) + " one more fact."
    judgment, client = _judge(summary, context)
    assert len(_calls(client)) == 1  # no overflow re-ask
    assert judgment.decision == "accept_as_context"
    assert judgment.new_context == context
    assert len(judgment.new_summary.directives) == 2  # directives untouched


def test_a_context_over_the_budget_still_re_asks_and_says_the_context_is_over() -> None:
    summary = _summary(directive_words=100, context_words=20)
    long_context = " ".join(f"c{n}" for n in range(600))
    short_context = "A short, condensed context."
    judgment, client = _judge(summary, long_context, short_context)
    calls = _calls(client)
    assert len(calls) == 2
    text = calls[1]
    assert "this summary's context is 600 words (directives are not counted)" in text
    assert "over the BUDGET of 500 words" in text
    assert "this summary is 600 words" not in text
    assert judgment.new_context == short_context


def test_the_budget_line_and_the_rule_say_context_only() -> None:
    from strata.scope_manager import _SYSTEM_PROMPT

    summary = _summary(directive_words=10, context_words=10)
    _judgment, client = _judge(summary, "c0 c1 c2 c3 c4 c5 c6 c7 c8 c9 and more.")
    first = _calls(client)[0]
    assert "(the context only; directives are not counted)" in first
    assert "plus every directive's content" not in first
    assert "plus every directive's content" not in _SYSTEM_PROMPT
    assert "The budget counts the context words only" in _SYSTEM_PROMPT
    assert "directives are never trimmed" in _SYSTEM_PROMPT.lower().replace("\n", " ").replace(
        "  ", " "
    )
