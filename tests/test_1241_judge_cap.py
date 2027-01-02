"""1.24.1 S1 (spec-1241 section 3 and T9): the judge's first-try cap becomes ``[judge]
judge_max_tokens``. Each test is RED on 1.24.0 (af13775)."""

from __future__ import annotations

from pathlib import Path

import pytest

from strata import memory_settings
from strata.app import JudgeUnavailable, run_contribution
from tests.test_v124_2a_truncation import cut
from tests.v124_s6_support import ArchWorld, _answer, _run, write_config

pytestmark = pytest.mark.usefixtures("relation_stub")


def _world(tmp_path: Path, judge: str) -> ArchWorld:
    w = ArchWorld(tmp_path / "w")
    w.seed()
    w.manager.config_path = write_config(
        tmp_path / "cfg", f"[memory]\ncondense_enabled = false\n[judge]\n{judge}"
    )
    return w


def test_t9_the_setting_reaches_the_first_call_and_the_retry_uses_the_retry_cap(
    tmp_path: Path,
) -> None:
    w = _world(tmp_path, "judge_max_tokens = 2048\n")
    try:
        _run(w, [cut(), _answer(None)])
        assert [c["max_tokens"] for c in w.calls][:2] == [2048, 8192]  # judge_retry_max_tokens
    finally:
        w.close()


def test_a_retry_cap_not_above_the_first_try_cap_skips_the_retry(tmp_path: Path) -> None:
    w = _world(tmp_path, "judge_max_tokens = 9000\njudge_retry_max_tokens = 8192\n")
    try:
        w.script = [cut(), _answer(None)]
        w.calls.clear()
        kw = w._kw("The deploy calendar moved to Tuesdays.")  # noqa: SLF001
        kw["proposed_classification"] = "context"
        with pytest.raises(JudgeUnavailable):
            run_contribution(**kw)
        assert [c["max_tokens"] for c in w.calls] == [9000]  # one call: no retry
    finally:
        w.close()


def test_judge_max_tokens_is_a_documented_setting_with_a_default() -> None:
    spec = memory_settings.REGISTRY["judge_max_tokens"]
    assert (spec.section, spec.default, spec.kind, spec.minimum) == ("judge", 4096, "int", 256)


def test_an_invalid_judge_max_tokens_falls_back_to_the_default(tmp_path: Path) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text("[judge]\njudge_max_tokens = 100\n", encoding="utf-8")  # below the minimum
    assert memory_settings.read(cfg, memory_settings.REGISTRY["judge_max_tokens"]) == 4096


# -- T10: a report of following a rule (#262, #284) ---------------------------------------------


@pytest.mark.usefixtures("no_weaker_claim")
@pytest.mark.weaker_cases("follows")
@pytest.mark.parametrize(
    "relation",
    ["follows", "tightens", "unrelated", "departed", "loosens", "carves_exception", None],
)
def test_t10_a_note_reporting_that_the_rule_was_followed_is_not_declined_as_contrary_to_it(
    relation: str | None,
) -> None:
    """c_17ba0d17debf71f9 / c_497428fc567b715c shape: the note says the operator rule was
    FOLLOWED (and says what was not done). The word comparison reads the negation as a polarity
    flip; the relation answer ``follows`` sets it aside, and any other answer keeps the hold."""
    from tests.test_126_follow_reports import _judge, _rule  # noqa: PLC0415

    rule = "Fix branches are cut from release/v1.24.1 and merged back into it."
    note = (
        "Followed op_1cc74bffa148495b today: the fix branch was cut from release/v1.24.1, "
        "not from main, and merged back to release/v1.24.1."
    )
    judgment, _calls = _judge(note, [_rule(rule)], relation)
    expected = "accept_as_directive" if relation == "follows" else "decline"
    assert judgment.decision == expected
