"""Slice 2c, final round (CEO ruling 4): the notice check on every context write (the verdict's
included), the progressive condense, and the drop list that ignores unknown ids."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from strata import memory_settings as ms
from strata import pending
from strata.app import JudgeUnavailable
from strata.metrics import format_memory_report, memory_report

from .test_v124_2c_condense import _batch, _batch_answer, _members
from .v124_2c_support import CondenseWorld, condensed, resp, text, verdict

pytestmark = pytest.mark.usefixtures("relation_stub")

CONDENSE = "submit_condensed_context"
NOTICE = "2027-04-14 notice: the directive 'every ledger deploy needs two approvals' was retired."
PAD = " ".join(f"status{i}" for i in range(40))


@pytest.fixture
def w(tmp_path):  # noqa: ANN001, ANN201
    world = CondenseWorld(tmp_path / "w")
    world.seed()
    yield world
    world.close()


def _with_notice(words: int) -> str:
    """A within-budget context of *words* words with one notice line."""
    return NOTICE + "\n" + text(words - len(NOTICE.split()))


def _fails(w: CondenseWorld) -> JudgeUnavailable:
    with pytest.raises(JudgeUnavailable) as caught:
        w.contribute()
    return caught.value


def _answer(*lines: str, words: int = 0) -> dict:
    body = [*lines, text(words, "f")] if words else list(lines)
    out = condensed(1)
    out["new_context"] = "\n".join(body)
    out["context_lineage"] = [{"line": i + 1, "sources": []} for i in range(len(body))]
    return out


def _health(w: CondenseWorld) -> list[dict]:
    block = pending.build_pending(
        w.rs, w.scope_id, session_id="s1", config_path=None, record_shown=False
    )
    return [i for i in (block or {"items": []})["items"] if i["kind"] == "memory_health"]


# -- (i) the verdict's rewrite keeps its notice lines: RE-INSERT, never hold ---------------


def _restored_ctx(old: str, new: str) -> str:
    return new + "\n" + NOTICE


def test_a_verdict_that_drops_a_notice_gets_it_back_verbatim_and_is_admitted(w):
    w.set_context(_with_notice(300))
    new = text(280, "v")
    w.script = [resp(verdict("accept_as_context", new))]
    out = w.contribute()
    assert out is not None and not w.rows("context_loss_hold")
    assert w.context() == _restored_ctx("", new)  # appended at the END, verbatim
    (row,) = w.rows("notice_restored")
    assert row["detail"]["lines"] == [NOTICE] and row["detail"]["words_after"] > 280
    (shrink,) = w.rows("context_shrink")
    assert shrink["detail"]["notice_restored"] == [NOTICE]
    assert _health(w) == []  # a restore is not a hold: memory_health stays closed


def test_a_verdict_that_keeps_the_notice_is_written_untouched(w):
    w.set_context(_with_notice(300))
    new = NOTICE + "\n" + text(250, "v")
    w.script = [resp(verdict("accept_as_context", new))]
    w.contribute()
    assert w.context() == new and not w.rows("notice_restored")


def test_a_false_positive_over_keeps_one_line_and_still_admits(w):
    line = "the old build server was retired last year"
    w.set_context(line + "\n" + text(300))
    w.script = [
        resp(
            verdict("accept_as_context", "Short digest after the budget change. " + text(250, "v"))
        )
    ]
    w.contribute()
    ctx = w.context()
    assert ctx.endswith(line) and ctx.startswith("Short digest")
    assert len(w.rows("notice_restored")) == 1 and not w.rows("context_loss_hold")


def test_the_a6_scenario_an_ordinary_correction_line_is_kept_and_the_contribution_admitted(w):
    digest = "Short digest after the budget correction. [n1]"
    w.set_context(digest)
    long_ctx = " ".join(f"word{i}" for i in range(60))
    w.script = [resp(verdict("accept_as_context", long_ctx))]
    w.contribute()
    ctx = w.context()
    assert digest in ctx and long_ctx in ctx
    assert w.rs.get_judgment(w.rs.list_contributions(scope_id=w.scope_id)[-1].id) is not None


def test_known_gap_a_verdict_that_clears_the_context_outright_is_not_patched(w):
    w.set_context(_with_notice(60))  # a big wipe is held by rule A; a small one is the gap
    w.script = [resp(verdict("accept_as_context", ""))]
    w.contribute()
    assert w.context() == "" and not w.rows("notice_restored")  # documented: not a rewrite


def test_the_notice_check_follows_the_markers_setting(w):
    cfg = w.root / ".strata"
    cfg.mkdir(exist_ok=True)
    (cfg / "config.toml").write_text(
        "[memory]\ncondense_enabled = true\ncondense_notice_markers = []\n"
    )
    w.manager.config_path = cfg / "config.toml"
    w.set_context(_with_notice(300))
    new = text(280, "v")
    w.script = [resp(verdict("accept_as_context", new))]
    w.contribute()
    assert w.context() == new and not w.rows("notice_restored")


def test_a_restore_that_takes_the_context_over_budget_is_written_and_the_next_condense_fixes_it(w):
    big_notice = "withdrawal notice: " + " ".join(f"n{i}" for i in range(120))
    w.set_context(big_notice + "\n" + text(360))  # 480 words, within budget
    new = text(440, "v")  # the verdict rewrites to 440 words and drops the notice
    w.script = [resp(verdict("accept_as_context", new))]
    w.contribute()
    assert big_notice in w.context() and len(w.context().split()) > 500  # over budget, written
    assert len(w.rows("notice_restored")) == 1
    # the NEXT contribution: condense runs first, keeps the notice verbatim, and fits
    w.reset_calls()
    w.condense_script = [resp(_answer(big_notice, words=250))]
    w.script = [resp(verdict("accept_as_context", None))]
    w.contribute()
    assert w.order[0] == CONDENSE
    assert big_notice in w.context() and len(w.context().split()) <= 500


def test_batch_twin_a_batch_that_drops_a_notice_gets_it_back(w):
    w.set_context(_with_notice(300))
    members = _members(w)
    w.reset_calls()
    new = text(280, "v")
    w.script = [resp({**_batch_answer(members), "new_context": new})]
    results = _batch(w, members)
    assert not any(getattr(r, "error_class", None) for r in results)
    assert w.context() == _restored_ctx("", new) and len(w.rows("notice_restored")) == 1


def test_refresh_twin_a_refresh_that_drops_a_notice_gets_it_back(w):
    w.set_context(_with_notice(300))
    members = _members(w)
    w.reset_calls()
    new = text(280, "v")
    w.script = [resp({**_batch_answer(members), "new_context": new})]
    results = _batch(w, members, mode="input_change_refresh", input_changes=[], change_ids=[])
    assert not any(getattr(r, "error_class", None) for r in results)
    assert w.context() == _restored_ctx("", new) and len(w.rows("notice_restored")) == 1


def test_notice_restored_is_counted_in_stats_memory_text_and_json(w):
    import json

    w.set_context(_with_notice(300))
    w.script = [resp(verdict("accept_as_context", text(280, "v")))]
    w.contribute()
    report = memory_report(w.rs, since_days=30, now=datetime.now(UTC))
    assert report["notice_restored"] == 1 and json.loads(json.dumps(report))["notice_restored"] == 1
    assert "notice_restored" in {t["kind"] for t in report["totals"]}
    assert "notice_restored): 1" in format_memory_report(report)


# -- (ii) the progressive condense ---------------------------------------------------------------


def test_a_partial_condense_1741_to_1000_is_written_as_progress_and_the_verdict_runs(w):
    w.set_context(text(1741))
    w.condense_script = [resp(condensed(1000)), resp(condensed(1000))]
    w.script = [resp(verdict("accept_as_context", None))]
    w.contribute()
    assert w.order[0] == CONDENSE and "submit_judgment" in w.order
    assert len(w.context().split()) == 1000  # written, the verdict left it alone
    (partial,) = w.rows("condense_partial")
    assert (partial["detail"]["old_words"], partial["detail"]["new_words"]) == (1741, 1000)
    (shrink,) = [r for r in w.rows("context_shrink") if r["detail"].get("source") == "condense"]
    assert shrink["detail"]["partial"] is True
    assert not w.rows("condense_failed")


def test_a_condense_that_shrinks_less_than_25_percent_over_budget_is_still_a_failure(w):
    old = text(1741)
    w.set_context(old)
    w.condense_script = [resp(condensed(1400)), resp(condensed(1400))]
    err = _fails(w)
    assert "CondenseOverBudget" in str(err) and w.context() == old
    assert not w.rows("condense_partial")


def test_the_exact_edge_of_the_minimum_shrink(w):
    old = text(1000)
    w.set_context(old)
    w.condense_script = [resp(condensed(751)), resp(condensed(751))]  # 24.9%
    assert "CondenseOverBudget" in str(_fails(w))
    w.condense_script = [resp(condensed(750))]  # exactly 25%
    w.script = [resp(verdict("accept_as_context", None))]
    w.contribute()
    assert len(w.context().split()) == 750


def test_a_partial_that_loses_a_notice_is_held_and_never_written(w):
    old = NOTICE + "\n" + text(1700)
    w.set_context(old)
    w.condense_script = [resp(condensed(1000)), resp(condensed(1000))]
    err = _fails(w)
    assert "notice lines missing" in str(err) and w.context() == old
    assert not w.rows("condense_partial")
    (row,) = w.rs.list_held_condenses(scope_id=w.scope_id, disposition="held")
    assert "notice lines missing" in row.reason


def test_a_collapse_is_still_held_by_the_guard_with_partials_on(w):
    old = text(1741)
    w.set_context(old)
    w.condense_script = [resp(condensed(20))]
    assert "ContextLossHold" in str(_fails(w)) and w.context() == old


def test_a_three_attempt_chain_converges_from_the_smaller_base_each_time(w):
    w.set_context(text(1741))
    sizes = []
    for answer in (1100, 700, 420):
        w.condense_script = [resp(condensed(answer)), resp(condensed(answer))]
        w.script = [resp(verdict("accept_as_context", None))]
        w.contribute()
        sizes.append(len(w.context().split()))
        if sizes[-1] <= 500:
            break
    assert sizes == [1100, 700, 420]
    # the third attempt fit the budget: a normal (not partial) condense, no third partial row
    assert len(w.rows("condense_partial")) == 2
    shrinks = [r for r in w.rows("context_shrink") if r["detail"].get("source") == "condense"]
    assert [r["detail"]["partial"] for r in shrinks] == [True, True, False]


def test_each_attempt_condenses_from_what_the_last_one_wrote(w):
    w.set_context(text(1741))
    w.condense_script = [resp(condensed(1100)), resp(condensed(1100))]
    w.script = [resp(verdict("accept_as_context", None))]
    w.contribute()
    w.reset_calls()
    w.condense_script = [resp(condensed(420))]
    w.script = [resp(verdict("accept_as_context", None))]
    w.contribute()
    assert "The context is now 1100 words" in str(w.condense_calls()[0]["messages"][0])


def test_three_consecutive_partials_still_over_budget_open_memory_health_and_two_do_not(w):
    w.set_context(text(2400))
    sizes = (1700, 1200, 900)
    for n, size in enumerate(sizes, start=1):
        w.condense_script = [resp(condensed(size)), resp(condensed(size))]
        w.script = [resp(verdict("accept_as_context", None))]
        w.contribute()
        if n < 3:
            assert _health(w) == []
    (item,) = _health(w)
    assert "still over its budget" in item["reason"]
    report = memory_report(w.rs, since_days=30, now=datetime.now(UTC))
    stat = report["scopes"][w.scope_id]
    assert stat["partial_streak"] == 3
    assert stat["last_partial"]["old_words"] == 1200 and stat["last_partial"]["new_words"] == 900
    shown = format_memory_report(report)
    assert "last partial condense" in shown and "1200 -> 900" in shown
    assert "condense_partial" in {t["kind"] for t in report["totals"]}


def test_a_fitting_condense_ends_the_partial_streak(w):
    w.set_context(text(2400))
    for size in (1700, 1200):
        w.condense_script = [resp(condensed(size)), resp(condensed(size))]
        w.script = [resp(verdict("accept_as_context", None))]
        w.contribute()
    w.condense_script = [resp(condensed(400))]
    w.script = [resp(verdict("accept_as_context", None))]
    w.contribute()
    report = memory_report(w.rs, since_days=30, now=datetime.now(UTC))
    assert report["scopes"][w.scope_id]["partial_streak"] == 0 and _health(w) == []


def test_batch_twin_a_partial_condense_is_written_and_the_batch_runs(w):
    w.set_context(text(1741))
    members = _members(w)
    w.reset_calls()
    w.condense_script = [resp(condensed(1000)), resp(condensed(1000))]
    w.script = [resp(_batch_answer(members))]
    results = _batch(w, members)
    assert not any(getattr(r, "error_class", None) for r in results)
    assert len(w.context().split()) == 1000 and len(w.rows("condense_partial")) == 1


def test_the_partial_min_shrink_setting_default_override_and_bad_values(w, tmp_path):
    assert ms.read(None, ms.CONDENSE_PARTIAL_MIN_SHRINK) == 0.25
    cfg = tmp_path / "c.toml"
    for bad in ("-0.1", "1.5", '"x"'):
        cfg.write_text(f"[memory]\ncondense_partial_min_shrink = {bad}\n")
        assert ms.read(cfg, ms.CONDENSE_PARTIAL_MIN_SHRINK) == 0.25
    # a stricter value turns the 1000-of-1741 partial (42.6%) into a failure
    c = w.root / ".strata"
    c.mkdir(exist_ok=True)
    (c / "config.toml").write_text(
        "[memory]\ncondense_enabled = true\ncondense_partial_min_shrink = 0.5\n"
    )
    w.manager.config_path = c / "config.toml"
    w.set_context(text(1741))
    w.condense_script = [resp(condensed(1000)), resp(condensed(1000))]
    assert "CondenseOverBudget" in str(_fails(w))


# -- (iii) the drop list ---------------------------------------------------------------------------


def test_line_labels_in_dropped_note_ids_do_not_fail_the_condense(w):
    w.set_context(text(700))
    answer = condensed(300, dropped=("L01", "L02"))
    w.condense_script = [resp(answer)]
    w.script = [resp(verdict("accept_as_context", None))]
    w.contribute()
    assert not w.rows("condense_failed") and len(w.context().split()) == 300


# -- the off-by-default release: the operator's way out, a named unreadable answer ------------


def test_condense_is_off_by_default_in_1_24():
    assert ms.read(None, ms.CONDENSE_ENABLED) is False


def test_a_malformed_condense_answer_is_the_named_unreadable(w):
    import json

    w.condense_script = [json.JSONDecodeError("Expecting value", "{", 1)]
    w.set_context(text(900))
    err = _fails(w)
    assert "CondenseUnreadable" in str(err)
    assert w.rows("condense_failed")[0]["detail"]["cause"] == "CondenseUnreadable"


def test_the_health_item_and_the_stats_mirror_name_n_b_and_the_setting_when_over_budget(w):
    w.set_context(text(900))
    w.condense_script = [resp(_answer(text(700, "z"))), resp(_answer(text(700, "z")))]
    assert "CondenseOverBudget" in str(_fails(w))
    w.set_context(text(900))  # the scope's context is still over its budget
    w.rs.record_metric_events(
        [
            _metric("context_size", w.scope_id, {"words": 900, "budget": 500, "over": True}),
        ],
        retention_days=30,
    )
    for _ in range(2):
        w.condense_script = [resp(_answer(text(700, "z"))), resp(_answer(text(700, "z")))]
        _fails(w)
    (item,) = _health(w)
    assert (
        "(900 of 500 words)" in item["reason"]
        and "STRATA_SUMMARY_MAX_WORDS above 900" in item["reason"]
    )
    report = memory_report(w.rs, since_days=30, now=datetime.now(UTC))
    hint = report["scopes"][w.scope_id]["over_budget_hint"]
    assert "900 of 500" in hint and "STRATA_SUMMARY_MAX_WORDS" in hint
    assert hint in format_memory_report(report)


def test_no_hint_when_the_context_is_within_budget(w):
    w.set_context(text(300))
    w.script = [resp(verdict("accept_as_context", text(310, "v")))]
    w.contribute()
    report = memory_report(w.rs, since_days=30, now=datetime.now(UTC))
    assert report["scopes"][w.scope_id]["over_budget_hint"] is None
    assert "STRATA_SUMMARY_MAX_WORDS" not in format_memory_report(report)


def _metric(kind: str, scope_id: str, detail: dict):  # noqa: ANN202
    from strata.metrics import MetricEvent

    return MetricEvent(kind, scope_id=scope_id, detail=detail)
