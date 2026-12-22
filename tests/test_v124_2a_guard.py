"""Slice 2a: the context-loss guard on every context write (rules A and B), the three settings, the
`context_loss_hold` metric row, and the g_arch replay. A scripted judge through the real app."""

from __future__ import annotations

import pytest

from strata.app import JudgeUnavailable, _judge_batch_and_record, _scope_lock, run_contribution
from strata.summary_store import ScopeSummary

from .lost_directive_world import World, _single, contributor
from .test_v124_2a_truncation import cut

pytestmark = pytest.mark.usefixtures("relation_stub")

WORDS = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "iota", "kappa"]


def text(n: int, tag: str = "w") -> str:
    """Exactly n distinct words, ten to a line."""
    items = [f"{tag}{i}" for i in range(n)]
    return "\n".join(" ".join(items[i : i + 10]) for i in range(0, n, 10))


def words(s: str) -> int:
    return len(s.split())


# -- the predicate: every example row of the spec ----------------------------------------------


@pytest.mark.parametrize(
    ("old", "new", "budget", "holds"),
    [
        (1741, 33, 500, True),  # the g_arch collapse
        (1741, 500, 500, False),  # a condensation to the budget
        (200, 180, 500, False),
        (60, 20, 500, False),  # only 40 words lost: legitimate small decay
        (400, 120, 500, True),  # 280 lost, 120 < 200
        (0, 50, 500, False),  # empty old context
        (100, 0, 500, True),  # 100 lost, 0 < 50
        (99, 0, 500, False),  # 99 lost: under the minimum
    ],
)
def test_rule_a_examples_hold_or_pass(old, new, budget, holds):
    from strata.context_guard import evaluate

    result = evaluate(
        text(old), text(new, "n"), budget=budget, min_words=100, floor=0.5, rested_ids=(),
        carried_ids=(), recorded_ids=(),
    )  # fmt: skip
    assert (result is not None) is holds
    if holds:
        assert result.rule == "A" and (result.old_words, result.new_words) == (old, new)


def test_the_floor_uses_the_smaller_of_the_old_context_and_the_budget():
    from strata.context_guard import evaluate

    # old 300 over budget 200: floor = 0.5 * min(300, 200) = 100; 150 words passes though 150 lost
    assert evaluate(text(300), text(150, "n"), budget=200, min_words=100, floor=0.5) is None
    assert evaluate(text(300), text(99, "n"), budget=200, min_words=100, floor=0.5) is not None


def test_rule_b_holds_when_rested_notes_vanish_with_no_recorded_drop():
    from strata.context_guard import evaluate

    hold = evaluate(
        text(300), text(180, "n"), budget=500, min_words=100, floor=0.5,
        rested_ids=["c_a", "c_b"], carried_ids=["c_a"], recorded_ids=[],
    )  # fmt: skip
    assert hold is not None and hold.rule == "B" and hold.lost_ids == ["c_b"]


def test_rule_b_ignores_a_small_tidy_up_that_loses_a_reworded_line():
    from strata.context_guard import evaluate

    lost = evaluate(
        text(200), text(190, "n"), budget=500, min_words=100, floor=0.5, rested_ids=["c_a"]
    )
    assert lost is None  # 10 words lost: ordinary condensation, not a context loss


def test_rule_b_passes_when_the_drop_is_recorded_or_the_lineage_carries_it():
    from strata.context_guard import evaluate

    base = dict(budget=500, min_words=100, floor=0.5, rested_ids=["c_a", "c_b"])
    assert (
        evaluate(text(300), text(180, "n"), carried_ids=["c_a"], recorded_ids=["c_b"], **base)
        is None
    )
    assert (
        evaluate(text(300), text(180, "n"), carried_ids=["c_a", "c_b"], recorded_ids=[], **base)
        is None
    )


def test_an_empty_old_context_or_an_unchanged_context_never_holds():
    from strata.context_guard import evaluate

    assert evaluate("", text(500), budget=500, min_words=100, floor=0.5, rested_ids=["c_a"]) is None
    same = text(300)
    assert evaluate(same, same, budget=500, min_words=100, floor=0.5, rested_ids=["c_a"]) is None


def test_the_settings_have_documented_defaults_and_overrides(tmp_path):
    from strata import memory_settings as ms

    assert ms.read(None, ms.JUDGE_RETRY_MAX_TOKENS) == 8192
    assert ms.read(None, ms.CONTEXT_LOSS_FLOOR) == 0.5
    assert ms.read(None, ms.CONTEXT_LOSS_MIN_WORDS) == 100
    cfg = tmp_path / ".strata" / "config.toml"
    cfg.parent.mkdir()
    cfg.write_text(
        "[judge]\njudge_retry_max_tokens = 16000\n[memory]\ncontext_loss_floor = 0.25\n"
        "context_loss_min_words = 40\n"
    )
    assert ms.read(cfg, ms.JUDGE_RETRY_MAX_TOKENS) == 16000
    assert ms.read(cfg, ms.CONTEXT_LOSS_FLOOR) == 0.25
    assert ms.read(cfg, ms.CONTEXT_LOSS_MIN_WORDS) == 40
    assert (ms.JUDGE_RETRY_MAX_TOKENS.section, ms.CONTEXT_LOSS_FLOOR.section) == ("judge", "memory")


def test_bad_values_fall_back_to_the_defaults(tmp_path):
    from strata import memory_settings as ms

    cfg = tmp_path / ".strata" / "config.toml"
    cfg.parent.mkdir()
    cfg.write_text(
        "[judge]\njudge_retry_max_tokens = -5\n[memory]\ncontext_loss_floor = 1.5\n"
        'context_loss_min_words = "x"\n'
    )
    assert ms.read(cfg, ms.JUDGE_RETRY_MAX_TOKENS) == 8192
    assert ms.read(cfg, ms.CONTEXT_LOSS_FLOOR) == 0.5
    assert ms.read(cfg, ms.CONTEXT_LOSS_MIN_WORDS) == 100


# -- the app: a scripted judge, a real store ---------------------------------------------------


class ArchWorld(World):
    """A World whose scripted items may be recorded-shape responses (a cut-off)."""

    def _create(self, **kwargs):  # noqa: ANN003, ANN202
        self.calls.append(kwargs)
        item = self.script[min(len(self.calls), len(self.script)) - 1]
        if isinstance(item, Exception):
            raise item
        if hasattr(item, "stop_reason"):
            return item
        from .lost_directive_world import tool_use

        return tool_use(item() if callable(item) else item)


def _no_condense(tmp_path):  # noqa: ANN001, ANN202
    """The verdict-path guard is what these tests exercise: switch condense-first off."""
    cfg = tmp_path / "no_condense" / ".strata" / "config.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("[memory]\ncondense_enabled = false\n")
    return cfg


@pytest.fixture
def w(tmp_path):  # noqa: ANN001, ANN201
    world = ArchWorld(tmp_path / "w")
    world.seed()
    world.manager.config_path = _no_condense(tmp_path)
    yield world
    world.close()


def _set_context(w: ArchWorld, context: str) -> None:
    summary = w.summaries.read(w.scope_id)
    w.summaries.write(w.scope_id, summary.model_copy(update={"context": context}))


def _answer(new_context: str | None, decision: str = "accept_as_context") -> dict:
    payload = _single(decision, [])
    payload["new_context"] = new_context
    return payload


def _run(w: ArchWorld, script: list) -> object:
    w.script = script
    w.calls.clear()
    kw = w._kw("The deploy calendar moved to Tuesdays.")
    kw["proposed_classification"] = "context"
    return run_contribution(**kw)


def _context(w: ArchWorld) -> str:
    return w.summaries.read(w.scope_id).context


def test_g_arch_replay_a_cut_off_then_a_condensed_500_word_answer_is_admitted(w):
    old = text(1741)
    _set_context(w, old)
    outcome = _run(w, [cut(), _answer(text(500, "n"))])
    assert outcome.decision == "accept_as_context"
    assert words(_context(w)) == 500  # >= 250: never a silent collapse
    assert [c["max_tokens"] for c in w.calls][:2] == [4096, 8192]


def test_g_arch_replay_a_cut_off_then_the_33_word_answer_is_held(w):
    old = text(1741)
    _set_context(w, old)
    w.script = [cut(), _answer(text(33, "n"))]
    w.calls.clear()
    kw = w._kw("The deploy calendar moved to Tuesdays.")
    kw["proposed_classification"] = "context"
    with pytest.raises(JudgeUnavailable) as held:
        run_contribution(**kw)
    assert held.value.error_class == "ContextLossHold"
    assert _context(w) == old  # nothing applied
    assert w.rs.get_judgment(held.value.contribution_id) is None  # still pending
    (attempt,) = [
        a for a in w.rs.list_judgment_attempts(scope_id=w.scope_id)
        if a.contribution_id == held.value.contribution_id
    ]  # fmt: skip
    assert attempt.error_class == "ContextLossHold"
    (row,) = w.rs.list_metric_events(kind="context_loss_hold")
    assert row["scope_id"] == w.scope_id
    assert row["detail"]["rule"] == "A"
    assert (row["detail"]["old_words"], row["detail"]["new_words"]) == (1741, 33)
    assert row["detail"]["contribution_id"] == held.value.contribution_id


def test_a_cut_off_twice_is_recorded_as_the_attempts_error_class_and_nothing_is_written(w):
    old = text(300)
    _set_context(w, old)
    w.script = [cut(), cut()]
    w.calls.clear()
    kw = w._kw("The deploy calendar moved to Tuesdays.")
    kw["proposed_classification"] = "context"
    with pytest.raises(JudgeUnavailable) as caught:
        run_contribution(**kw)
    assert caught.value.error_class == "JudgeOutputTruncated"
    assert len(w.calls) == 2 and _context(w) == old
    assert w.rs.get_judgment(caught.value.contribution_id) is None
    kinds = {r["kind"]: r for r in w.rs.list_metric_events()}
    assert kinds["judge_output_truncated"]["detail"]["retried"] is True
    assert kinds["judge_retry_higher_limit"]["detail"]["succeeded"] is False


def test_an_ordinary_condensation_to_the_budget_passes(w):
    _set_context(w, text(1741))
    assert _run(w, [_answer(text(500, "n"))]).decision == "accept_as_context"
    assert w.rs.list_metric_events(kind="context_loss_hold") == []


def test_a_small_decay_passes_and_so_does_an_empty_old_context(w):
    _set_context(w, text(60))
    assert _run(w, [_answer(text(20, "n"))]).decision == "accept_as_context"
    _set_context(w, "")
    assert _run(w, [_answer(text(5, "m"))]).decision == "accept_as_context"


def test_a_decline_or_an_unchanged_context_writes_no_context_and_cannot_hold(w):
    old = text(300)
    _set_context(w, old)
    assert _run(w, [_answer(None, "decline")]).decision == "decline"
    assert _context(w) == old


def test_the_floor_setting_changes_what_holds(w, tmp_path, monkeypatch):
    _set_context(w, text(400))
    w.manager.config_path = None
    cfg = tmp_path / ".strata" / "config.toml"
    cfg.parent.mkdir()
    cfg.write_text("[memory]\ncontext_loss_floor = 0.1\n")  # 120 words is now above the floor
    monkeypatch.chdir(tmp_path)
    assert _run(w, [_answer(text(120, "n"))]).decision == "accept_as_context"


def test_batch_twin_a_batch_that_would_collapse_the_context_holds_every_member(w):
    old = text(900)
    _set_context(w, old)

    def collapse():  # noqa: ANN202
        ids = [c.id for c in members]
        return {
            "verdicts": [
                {"contribution_id": i, "decision": "accept_as_context", "reasoning": "r"}
                for i in ids
            ],
            "directive_ops": [],
            "new_context": text(40, "n"),
        }

    members = [
        w.rs.append_contribution(
            scope_id=w.scope_id, content=f"note {n}", proposed_classification="context",
            subject=None, supersedes=None, contributor=contributor(w.scope_id),
        )
        for n in range(2)
    ]  # fmt: skip
    w.script = [collapse]
    with _scope_lock(w.scope_id):
        results = _judge_batch_and_record(
            contributions=members, scope=w.scope, stratum=w.stratum, fleet=w.fleet,
            record_store=w.rs, summary_store=w.summaries, scope_manager=w.manager,
            summary_max_words=500,
        )  # fmt: skip
    assert [type(r).__name__ for r in results] == ["JudgeUnavailable"] * 2
    assert {r.error_class for r in results} == {"ContextLossHold"}
    assert _context(w) == old
    assert all(w.rs.get_judgment(m.id) is None for m in members)
    assert len(w.rs.list_metric_events(kind="context_loss_hold")) == 1  # one hold per write


def test_refresh_twin_a_refresh_that_would_collapse_the_context_holds(w):
    old = text(900)
    _set_context(w, old)
    notes = [
        w.rs.append_contribution(
            scope_id=w.scope_id, content=f"The parent withdrew item {n}.",
            proposed_classification="context", subject=None, supersedes=None,
            contributor=contributor(w.scope_id),
        )
        for n in range(2)
    ]  # fmt: skip
    w.script = [
        lambda: {
            "verdicts": [
                {"contribution_id": n.id, "decision": "accept_as_context", "reasoning": "r"}
                for n in notes
            ],
            "directive_ops": [],
            "new_context": text(30, "n"),
        }
    ]
    with _scope_lock(w.scope_id):
        results = _judge_batch_and_record(
            contributions=notes, scope=w.scope, stratum=w.stratum, fleet=w.fleet,
            record_store=w.rs, summary_store=w.summaries, scope_manager=w.manager,
            summary_max_words=500, mode="input_change_refresh", input_changes=[],
            change_ids=[], hop=1,
        )  # fmt: skip
    assert {getattr(r, "error_class", None) for r in results} == {"ContextLossHold"}
    assert _context(w) == old


def _accepted_note(w: ArchWorld, content: str) -> str:
    c = w.rs.append_contribution(
        scope_id=w.scope_id, content=content, proposed_classification="context",
        subject=None, supersedes=None, contributor=contributor(w.scope_id),
    )  # fmt: skip
    w.rs.record_judgment(
        contribution_id=c.id, decision="accept_as_context", judged_by="scope-manager"
    )
    return c.id


def test_rule_b_with_stored_lineage_holds_a_reworded_note_that_vanished_unrecorded(w):
    from strata.lineage import context_hash

    note_a, note_b = _accepted_note(w, "Alpha rule text."), _accepted_note(w, "Beta rule text.")
    old = "Alpha was reworded earlier.\nBeta was reworded earlier too.\n" + text(250)
    _set_context(w, old)
    w.rs.store_context_lineage(
        w.scope_id, context_hash(old),
        [(1, [note_a]), (2, [note_b])], 1,
    )  # fmt: skip
    # the rewrite keeps line 1 (lineage names note_a) and silently loses line 2 (note_b)
    new = "Alpha was reworded earlier.\n" + text(140, "n")
    answer = _answer(new)
    answer["context_lineage"] = [{"line": 1, "sources": [note_a]}]
    w.script = [answer]
    w.calls.clear()
    kw = w._kw("The deploy calendar moved to Tuesdays.")
    kw["proposed_classification"] = "context"
    with pytest.raises(JudgeUnavailable) as held:
        run_contribution(**kw)
    assert held.value.error_class == "ContextLossHold"
    (row,) = w.rs.list_metric_events(kind="context_loss_hold")
    assert row["detail"]["rule"] == "B" and row["detail"]["lost_ids"] == [note_b]
    assert _context(w) == old


def test_rule_b_with_context_items_passes_because_the_engine_records_those_drops(w):
    """A note verbatim in the old context that leaves it gets a condensation_drops row from the
    SAME write, so rule B (which needs the drop to be UNrecorded) does not hold."""
    _accepted_note(w, "Beta rule text.")
    old = "Beta rule text.\n" + text(150)
    _set_context(w, old)
    outcome = _run(w, [_answer(text(140, "n"))])
    assert outcome.decision == "accept_as_context"
    assert w.rs.list_metric_events(kind="context_loss_hold") == []
    assert len(w.rs.list_condensation_drops(scope_id=w.scope_id)) == 1


def test_the_hold_is_visible_in_stats_memory(w):
    from strata.metrics import format_memory_report, memory_report

    _set_context(w, text(1741))
    w.script = [_answer(text(33, "n"))]
    w.calls.clear()
    kw = w._kw("The deploy calendar moved to Tuesdays.")
    kw["proposed_classification"] = "context"
    with pytest.raises(JudgeUnavailable):
        run_contribution(**kw)
    report = memory_report(w.rs, since_days=30)
    assert {t["kind"] for t in report["totals"]} >= {"context_loss_hold"}
    text_report = format_memory_report(report)
    assert "context_loss_hold" in text_report and "judge_output_truncated" in text_report
    assert ScopeSummary is not None
