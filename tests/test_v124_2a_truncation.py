"""Slice 2a (the 1.23.0 live defect): a judge answer cut off at the output limit is detected at the
ONE chokepoint, retried once at a higher limit, and otherwise fails by name, never parsed as an
answer. No live judge: a scripted client returns recorded-shape responses."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tests.test_scope_manager import (
    CURRENT_SUMMARY,
    NEW_CONTRIBUTION,
    SCOPE,
    SECOND_CONTRIBUTION,
    STRATUM,
    _fake_response,
)

pytestmark = pytest.mark.usefixtures("relation_stub")

ANSWER = {
    "decision": "accept_as_context",
    "reasoning": "ok",
    "directive_ops": [],
    "new_context": "A fresh, short context line.",
}


def cut(*, input_tokens: int = 1200, output_tokens: int = 4096, tool_input=None) -> SimpleNamespace:
    """A response cut off at the output limit: an EMPTY tool input, as seen live (2026-12-19)."""
    block = SimpleNamespace(type="tool_use", id="toolu_x", name="submit_judgment", input={})
    if tool_input is not None:
        block.input = tool_input
    return SimpleNamespace(
        content=[block],
        stop_reason="max_tokens",
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
    )


class Scripted:
    """A client whose Nth ``messages.create`` returns the Nth script item; the last repeats."""

    def __init__(self, *script) -> None:  # noqa: ANN002
        self.script = list(script)
        self.calls: list[dict] = []
        self.api_key = "forged"
        self.messages = MagicMock()
        self.messages.create.side_effect = self._create

    def _create(self, **kwargs):  # noqa: ANN003, ANN202
        self.calls.append(kwargs)
        item = self.script[min(len(self.calls), len(self.script)) - 1]
        return _fake_response(item) if isinstance(item, dict) else item

    @property
    def judge_calls(self) -> list[dict]:
        return [
            c
            for c in self.calls
            if str(c.get("tool_choice", {}).get("name", "")).startswith("submit_")
        ]


def _single(client, **kw):  # noqa: ANN001, ANN003, ANN202
    from strata.scope_manager import ScopeManager

    manager = ScopeManager(client=client, **kw.pop("manager", {}))
    return manager, manager.judge(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=CURRENT_SUMMARY,
        recent_contributions=[],
        new_contribution=replace(NEW_CONTRIBUTION, proposed_classification="context"),
        **kw,
    )


# -- (a) the retry -----------------------------------------------------------------------------


def test_a_cut_off_answer_is_retried_once_at_the_ceiling_and_then_applies():
    client = Scripted(cut(), ANSWER)
    _, judgment = _single(client)
    assert len(client.judge_calls) == 2
    first, second = client.judge_calls
    assert first["max_tokens"] == 4096 and second["max_tokens"] == 8192
    assert {k: v for k, v in first.items() if k != "max_tokens"} == {
        k: v for k, v in second.items() if k != "max_tokens"
    }  # the SAME request, only the limit raised
    assert judgment.decision == "accept_as_context"


def test_the_batch_ceiling_is_scaled_by_the_per_extra_increment():
    from strata.scope_manager import JUDGE_BATCH_MAX_TOKENS_PER_EXTRA, ScopeManager

    one, two = NEW_CONTRIBUTION, SECOND_CONTRIBUTION
    answer = {
        "verdicts": [
            {"contribution_id": one.id, "decision": "accept_as_context", "reasoning": "ok"},
            {"contribution_id": two.id, "decision": "accept_as_context", "reasoning": "ok"},
        ],
        "directive_ops": [],
        "new_context": "A fresh, short context line.",
    }
    client = Scripted(cut(), answer)
    judgment = ScopeManager(client=client).judge_batch(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=CURRENT_SUMMARY,
        recent_contributions=[],
        new_contributions=[one, two],
    )
    first, second = client.judge_calls
    assert first["max_tokens"] == 4096 + JUDGE_BATCH_MAX_TOKENS_PER_EXTRA
    assert second["max_tokens"] == 8192 + JUDGE_BATCH_MAX_TOKENS_PER_EXTRA
    assert len(judgment.verdicts) == 2


def test_cut_off_twice_raises_a_named_error_that_no_parse_reask_can_catch():
    from strata.judge_usage import JudgeOutputTruncated

    assert not issubclass(JudgeOutputTruncated, ValueError)
    client = Scripted(cut(), cut(output_tokens=8192))
    with pytest.raises(JudgeOutputTruncated) as caught:
        _single(client)
    assert len(client.calls) == 2  # exactly two: the original and the one retry, no re-ask
    assert "cut off at the output limit (8192 tokens) twice; nothing was applied" in str(
        caught.value
    )


def test_a_request_already_at_the_ceiling_fails_at_once_without_a_retry():
    from strata.judge_usage import JudgeOutputTruncated, create_with_truncation_retry

    client = Scripted(cut())
    request = {"model": "m", "max_tokens": 8192, "tools": [{}], "messages": []}
    with pytest.raises(JudgeOutputTruncated):
        create_with_truncation_retry(client, request, provider=None, retry_max_tokens=8192)
    assert len(client.calls) == 1


def test_a_retry_ceiling_of_zero_means_no_retry(tmp_path):
    from strata.judge_usage import JudgeOutputTruncated

    cfg = tmp_path / ".strata" / "config.toml"
    cfg.parent.mkdir()
    cfg.write_text("[judge]\njudge_retry_max_tokens = 0\n")
    client = Scripted(cut(), ANSWER)
    with pytest.raises(JudgeOutputTruncated):
        _single(client, manager={"config_path": cfg})
    assert len(client.calls) == 1


def test_a_cut_off_corrective_reask_gets_its_own_single_retry():
    """An over-budget rewrite is re-asked once; THAT call is cut off and retried on its own."""
    over = {**ANSWER, "new_context": "word " * 700}  # over the 500-word budget: one re-ask
    client = Scripted(over, cut(), ANSWER)
    _, judgment = _single(client)
    assert len(client.judge_calls) == 3  # first, the re-ask (cut off), its retry: bounded
    assert [c["max_tokens"] for c in client.judge_calls] == [4096, 4096, 8192]
    assert judgment.decision == "accept_as_context"


def test_a_reask_cut_off_twice_keeps_the_first_judgment_and_stays_bounded():
    """The overflow re-ask is best-effort by design (#63): when its call fails, the first judgment
    stands. The re-ask's own retry is single, so the total is three calls, never a loop."""
    over = {**ANSWER, "new_context": "word " * 700}
    client = Scripted(over, cut(), cut())
    _, judgment = _single(client)
    assert len(client.judge_calls) == 3
    assert [c["max_tokens"] for c in client.judge_calls] == [4096, 4096, 8192]
    assert len(judgment.new_summary.context.split()) == 700  # the first, over-budget judgment


# -- detection: both provider shapes -----------------------------------------------------------


def _message(*, id_: str, model: str):  # noqa: ANN202
    from anthropic.types import Message

    return Message.model_validate(
        {
            "id": id_,
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [
                {"type": "tool_use", "id": "toolu_1", "name": "submit_judgment", "input": {}}
            ],
            "stop_reason": "max_tokens",
            "stop_sequence": None,
            "usage": {"input_tokens": 900, "output_tokens": 4096},
        }
    )


@pytest.mark.parametrize(
    "response",
    [
        _message(id_="msg_01XFDUDYJgAACzvnptvVoYEL", model="claude-opus-5-5"),  # native shape
        _message(id_="gen-1766100000-AbCdEf", model="qwen/qwen3-235b-a22b-2507"),  # OpenRouter
    ],
    ids=["native", "openrouter"],
)
def test_both_provider_shapes_are_detected_as_cut_off(response):
    from strata.judge_usage import JudgeOutputTruncated, response_truncated

    assert response_truncated(response) is True
    with pytest.raises(JudgeOutputTruncated):
        _single(Scripted(response, response))


def test_a_normal_or_mock_response_is_not_cut_off():
    from strata.judge_usage import response_truncated

    assert response_truncated(_fake_response(ANSWER)) is False  # a MagicMock stop_reason
    assert response_truncated(SimpleNamespace(stop_reason="end_turn", content=[])) is False
    assert response_truncated(SimpleNamespace(stop_reason="tool_use", content=[])) is False


def test_an_end_turn_response_with_an_empty_input_is_still_the_old_malformed_error():
    block = SimpleNamespace(type="tool_use", id="t", name="submit_judgment", input={})
    empty = SimpleNamespace(
        content=[block],
        stop_reason="end_turn",
        usage=SimpleNamespace(input_tokens=1, output_tokens=1),
    )
    client = Scripted(empty)
    with pytest.raises(Exception) as caught:  # noqa: PT011
        _single(client)
    assert isinstance(caught.value, ValueError)  # the parse path, unchanged
    assert type(caught.value).__name__ != "JudgeOutputTruncated"


def test_the_doctor_probe_is_exempt_it_is_cut_off_by_design():
    import inspect

    from strata.__main__ import _probe_judge_live  # the max_tokens=1 call

    source = inspect.getsource(_probe_judge_live)
    assert "metered_messages_create" in source
    assert "create_with_truncation_retry" not in source


# -- the metric rows ---------------------------------------------------------------------------


def test_truncation_and_retry_events_are_collected_with_their_fields():
    client = Scripted(cut(input_tokens=1700, output_tokens=4096), ANSWER)
    manager, _ = _single(client)
    events = {e.kind: e for e in manager.drain_truncation_events()}
    trunc, retry = events["judge_output_truncated"], events["judge_retry_higher_limit"]
    assert trunc.detail["max_tokens"] == 4096 and trunc.detail["output_tokens"] == 4096
    assert trunc.detail["input_tokens"] == 1700 and trunc.detail["retried"] is True
    assert trunc.detail["call_kind"]
    assert retry.detail["succeeded"] is True and retry.detail["max_tokens"] == 8192
    assert manager.drain_truncation_events() == []  # drained once


# -- the freshness drafter shares the helper ---------------------------------------------------


def test_the_freshness_drafter_asks_for_the_retry_and_declines_when_cut_off(monkeypatch):
    import strata.freshness as freshness

    seen = {}

    def fake(client, kwargs, *, provider, retry_max_tokens, **kw):  # noqa: ANN001, ANN003, ANN202
        seen["called"] = (kwargs["max_tokens"], retry_max_tokens)
        from strata.judge_usage import JudgeOutputTruncated

        raise JudgeOutputTruncated(kwargs["max_tokens"])

    monkeypatch.setattr("strata.judge_usage.metered_messages_create", fake)
    monkeypatch.setattr("strata.settings.construct_judge_client", lambda **kw: object())
    draft = freshness._default_draft_fn(  # noqa: SLF001
        "a transcript worth reading", api_key="k", model="m", base_url=None, provider=None
    )
    assert draft is None and seen["called"] == (1024, 8192)
