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


# -- (i) the notice check on the verdict's own rewrite ---------------------------------


def test_a_verdict_that_drops_a_notice_is_held_pending_and_visible(w):
    old = _with_notice(300)
    w.set_context(old)
    w.script = [resp(verdict("accept_as_context", text(280, "v")))]
    err = _fails(w)
    assert err.error_class == "NoticeLossHold" and "notice line" in str(err)
    assert w.context() == old and w.rs.get_judgment(err.contribution_id) is None
    (row,) = w.rows("context_loss_hold")
    assert row["detail"]["rule"] == "notice" and NOTICE[:30] in row["detail"]["lost_lines"][0]
    (item,) = _health(w)  # a hold opens memory_health on the first one
    assert item["about"]["context_loss_holds"] == 1


def test_a_verdict_that_keeps_the_notice_is_written(w):
    w.set_context(_with_notice(300))
    new = NOTICE + "\n" + text(250, "v")
    w.script = [resp(verdict("accept_as_context", new))]
    w.contribute()
    assert w.context() == new and not w.rows("context_loss_hold")


def test_the_notice_check_follows_the_markers_setting(w, tmp_path):
    cfg = w.root / ".strata"
    cfg.mkdir(exist_ok=True)
    (cfg / "config.toml").write_text("[memory]\ncondense_notice_markers = []\n")
    w.manager.config_path = cfg / "config.toml"
    w.set_context(_with_notice(300))
    w.script = [resp(verdict("accept_as_context", text(280, "v")))]
    w.contribute()  # the check is off: written
    assert not w.rows("context_loss_hold")


def test_batch_twin_a_batch_that_drops_a_notice_holds_every_member(w):
    old = _with_notice(300)
    w.set_context(old)
    members = _members(w)
    w.reset_calls()
    w.script = [resp({**_batch_answer(members), "new_context": text(280, "v")})]
    results = _batch(w, members)
    assert {r.error_class for r in results} == {"NoticeLossHold"} and w.context() == old


def test_refresh_twin_a_refresh_that_drops_a_notice_holds(w):
    old = _with_notice(300)
    w.set_context(old)
    members = _members(w)
    w.reset_calls()
    w.script = [resp({**_batch_answer(members), "new_context": text(280, "v")})]
    results = _batch(w, members, mode="input_change_refresh", input_changes=[], change_ids=[])
    assert {r.error_class for r in results} == {"NoticeLossHold"} and w.context() == old


def test_a_notice_hold_is_counted_in_stats_memory(w):
    w.set_context(_with_notice(300))
    w.script = [resp(verdict("accept_as_context", text(280, "v")))]
    _fails(w)
    report = memory_report(w.rs, since_days=30, now=datetime.now(UTC))
    assert report["scopes"][w.scope_id]["context_loss_holds_since_success"] == 1
    assert report["judge_output"]["context_loss_hold"] == 1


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
    (c / "config.toml").write_text("[memory]\ncondense_partial_min_shrink = 0.5\n")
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
