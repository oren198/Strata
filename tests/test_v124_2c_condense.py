"""Slice 2c: an over-budget context is condensed in its own call BEFORE the verdict, with its own
checks. A scripted judge routed by tool name; no live judge."""

from __future__ import annotations

import pytest

from strata import memory_settings as ms
from strata.app import JudgeUnavailable, _judge_batch_and_record, _scope_lock
from strata.lineage import context_hash

from .lost_directive_world import contributor
from .v124_2c_support import CondenseWorld, condensed, cut, resp, text, verdict

pytestmark = pytest.mark.usefixtures("relation_stub")

CONDENSE = "submit_condensed_context"
VERDICT = "submit_judgment"


@pytest.fixture
def w(tmp_path):  # noqa: ANN001, ANN201
    world = CondenseWorld(tmp_path / "w")
    world.seed()
    yield world
    world.close()


def _config(w: CondenseWorld, body: str):  # noqa: ANN202
    cfg = w.root / ".strata"
    cfg.mkdir(exist_ok=True)
    path = cfg / "config.toml"
    path.write_text(body)
    w.manager.config_path = path
    return path


def _words(s: str) -> int:
    return len(s.split())


def _fails(w: CondenseWorld) -> JudgeUnavailable:
    with pytest.raises(JudgeUnavailable) as caught:
        w.contribute()
    return caught.value


# -- the trigger -----


def test_an_over_budget_context_is_condensed_and_then_judged_in_that_order(w):
    w.set_context(text(700))
    w.condense_script = [resp(condensed(400))]
    w.script = [resp(verdict("accept_as_context"))]
    w.contribute()
    assert w.order[0] == CONDENSE and VERDICT in w.order[1:2]
    assert w.order.count(CONDENSE) == 1
    # the verdict was shown the CONDENSED context, not the 700-word one
    verdict_call = next(c for c in w.calls if (c.get("tool_choice") or {}).get("name") == VERDICT)
    shown = str(verdict_call["messages"])
    assert "n0 n1 n2" in shown and "w0 w1 w2" not in shown


def test_a_within_budget_context_makes_no_condense_call(w):
    w.set_context(text(500))  # exactly the budget: not over
    w.script = [resp(verdict("accept_as_context"))]
    w.contribute()
    assert CONDENSE not in w.order


def test_condense_enabled_false_means_no_condense_call(w):
    _config(w, "[memory]\ncondense_enabled = false\n")
    w.set_context(text(700))
    w.script = [resp(verdict("accept_as_context"))]
    w.contribute()
    assert CONDENSE not in w.order


def test_the_condense_input_carries_the_context_and_budget_but_no_directive_and_no_contribution(w):
    w.set_context(text(700))
    w.condense_script = [resp(condensed(400))]
    w.script = [resp(verdict())]
    w.contribute("A DISTINCTIVE CONTRIBUTION SENTENCE.")
    (call,) = w.condense_calls()
    sent = str(call["messages"]) + str(call["system"])
    assert "w0 w1 w2" in sent and "500" in sent
    assert "DISTINCTIVE CONTRIBUTION" not in sent
    assert "backward compatible" not in sent  # the seeded directive's text


# -- the checks -----


def test_an_over_budget_result_gets_one_retry_naming_the_overage_and_then_passes(w):
    w.set_context(text(900))
    w.condense_script = [resp(condensed(600)), resp(condensed(420))]
    w.script = [resp(verdict())]
    w.contribute()
    assert w.order.count(CONDENSE) == 2
    retry = str(w.condense_calls()[1]["messages"][-1])
    assert "600 words" in retry and "budget is 500" in retry
    assert _words(w.context()) <= 500


def test_over_budget_twice_fails_by_name_skips_the_verdict_and_leaves_it_pending(w):
    old = text(700)
    w.set_context(old)
    w.condense_script = [resp(condensed(600)), resp(condensed(550))]
    err = _fails(w)
    assert err.error_class == "CondenseFailed" and "CondenseOverBudget" in str(err)
    assert VERDICT not in w.order  # the verdict is skipped
    assert w.context() == old  # nothing written
    assert w.rs.get_judgment(err.contribution_id) is None  # still pending
    (row,) = w.rows("condense_failed")
    assert row["detail"]["cause"] == "CondenseOverBudget"
    assert w.rows("judgment_outcome")[-1]["detail"]["error_class"] == "CondenseFailed"


def test_one_word_over_the_budget_twice_fails_and_exactly_the_budget_passes(w):
    old = text(640)
    w.set_context(old)
    w.condense_script = [resp(condensed(501)), resp(condensed(501))]
    assert "CondenseOverBudget" in str(_fails(w)) and w.context() == old
    w.condense_script = [resp(condensed(500))]
    w.script = [resp(verdict())]
    w.contribute()
    assert _words(w.context()) >= 500 - 100  # the 500-word condense was written


def test_batch_twin_over_budget_twice_fails_every_member_and_writes_nothing(w):
    old = text(700)
    w.set_context(old)
    members = _members(w)
    w.reset_calls()
    w.condense_script = [resp(condensed(600)), resp(condensed(600))]
    results = _batch(w, members)
    assert {getattr(r, "error_class", None) for r in results} == {"CondenseFailed"}
    assert all("CondenseOverBudget" in str(r) for r in results) and w.context() == old


def test_a_collapse_below_the_condense_floor_is_held_and_the_verdict_skipped(w):
    old = text(1741)
    w.set_context(old)
    w.condense_script = [resp(condensed(20))]
    err = _fails(w)
    assert err.error_class == "CondenseFailed" and "ContextLossHold" in str(err)
    assert VERDICT not in w.order and w.context() == old
    (hold,) = w.rows("context_loss_hold")
    assert (hold["detail"]["old_words"], hold["detail"]["new_words"]) == (1741, 20)


@pytest.mark.parametrize(("words", "held"), [(24, True), (25, False), (180, False)])
def test_the_condense_floor_is_005_of_the_budget(w, words, held):
    w.set_context(text(900))
    w.condense_script = [resp(condensed(words))]
    w.script = [resp(verdict())]
    if held:
        assert _fails(w).error_class == "CondenseFailed"
    else:
        w.contribute()
        assert _words(w.context()) >= words


def test_the_condense_floor_setting_changes_what_is_held(w):
    _config(
        w, "[memory]\ncondense_enabled = true\ncondense_loss_floor = 0.4\n"
    )  # 200 words at a 500 budget
    w.set_context(text(900))
    w.condense_script = [resp(condensed(150))]
    assert _fails(w).error_class == "CondenseFailed"


def test_a_lineage_line_that_does_not_exist_fails_by_name(w):
    """(CEO ruling 3: an unknown id in the lineage is dropped with a warning instead; a bad line
    number is still a named failure.)"""
    w.set_context(text(700))
    answer = condensed(400)
    answer["context_lineage"][0]["line"] = 999
    w.condense_script = [resp(answer)]
    err = _fails(w)
    assert "CondenseBadLineage" in str(err) and VERDICT not in w.order


def test_a_dropped_id_that_is_not_a_note_of_this_scope_is_ignored_with_a_warning(w):
    """(CEO ruling 4: the drop list ignores unknown ids; the lineage drops them too.)"""
    w.set_context(text(700))
    w.condense_script = [resp(condensed(400, dropped=("c_not_a_note",)))]
    w.script = [resp(verdict())]
    w.contribute()
    assert not w.rows("condense_failed")


def test_a_missing_lineage_fails_by_name(w):
    w.set_context(text(700))
    answer = condensed(400)
    del answer["context_lineage"]
    w.condense_script = [resp(answer)]
    assert "CondenseBadLineage" in str(_fails(w))


def test_an_unreadable_answer_fails_by_name(w):
    w.set_context(text(700))
    w.condense_script = [resp({})]
    err = _fails(w)
    assert err.error_class == "CondenseFailed" and VERDICT not in w.order


def test_truncated_twice_fails_by_name_with_the_condense_call_kind(w):
    w.set_context(text(700))
    w.condense_script = [cut(), cut(output_tokens=16000)]
    err = _fails(w)
    assert err.error_class == "CondenseFailed" and "JudgeOutputTruncated" in str(err)
    assert VERDICT not in w.order
    kinds = [r["detail"]["call_kind"] for r in w.rows("judge_output_truncated")]
    assert kinds and set(kinds) == {"condense"}


def test_the_condense_call_kind_is_named_and_gated():
    from strata.judge_usage import call_kind_from_request, kind_is_gated

    request = {"tools": [{"name": CONDENSE}], "tool_choice": {"type": "tool", "name": CONDENSE}}
    kind = call_kind_from_request({**request, "messages": [{"role": "user", "content": "x"}]})
    assert kind == "condense" and kind_is_gated(kind)


# -- rule B with recorded drops (2a condition 1) -----


def _notes_with_lineage(w: CondenseWorld, n: int, context: str) -> list[str]:
    ids = []
    for i in range(n):
        c = w.rs.append_contribution(
            scope_id=w.scope_id,
            content=f"note {i} standing fact",
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=contributor(w.scope_id),
        )
        w.rs.record_judgment(
            contribution_id=c.id, decision="accept_as_context", judged_by="scope-manager"
        )
        ids.append(c.id)
    lines = [ln for ln in context.split("\n") if ln.strip()]
    w.rs.store_context_lineage(
        w.scope_id,
        context_hash(context),
        [(i + 1, [ids[i % n]]) for i in range(len(lines))],
        1,
    )
    return ids


def _rule_b_world(w: CondenseWorld, dropped: tuple[str, ...]):  # noqa: ANN202
    old = text(1741)
    w.set_context(old)
    ids = _notes_with_lineage(w, 4, old)
    keep = ids[0]
    answer = condensed(480, lineage=[[keep]] * 48, dropped=tuple(dropped_ids(ids, dropped)))
    w.condense_script = [resp(answer)]
    w.script = [resp(verdict())]
    return ids


def dropped_ids(ids: list[str], which: tuple[str, ...]) -> list[str]:
    return [ids[1], ids[2], ids[3]] if which else []


def test_a_condense_with_its_dropped_notes_recorded_passes_rule_b(w):
    ids = _rule_b_world(w, ("record",))
    w.contribute()
    assert _words(w.context()) == 480
    rows = w.rs.list_condensation_drops(scope_id=w.scope_id)
    assert sorted(r.contribution_id for r in rows) == sorted(ids[1:])


def test_the_same_condense_with_the_drops_not_recorded_is_held_by_rule_b(w):
    _rule_b_world(w, ())
    err = _fails(w)
    assert "ContextLossHold" in str(err)
    (hold,) = w.rows("context_loss_hold")
    assert hold["detail"]["rule"] == "B" and hold["detail"]["lost_ids"]


# -- the g_arch replay -----


def test_g_arch_replay_1741_words_condensed_to_480_then_admitted(w):
    old = text(1741)
    w.set_context(old)
    w.condense_script = [resp(condensed(480))]
    w.script = [resp(verdict("accept_as_context", text(490, "n")))]
    outcome = w.contribute()
    assert outcome.decision == "accept_as_context"
    assert _words(w.context()) == 490  # the verdict wrote on top of the condensed 480
    summary = w.summaries.read(w.scope_id)
    assert [d.content for d in summary.directives]  # the directive is untouched
    # the condense is its own write: its lineage is stored under the condensed text's hash
    assert w.rs.context_lineage_for(w.scope_id, context_hash(text(480, "n"))) is not None
    # the record carries a note naming the condense
    notes = [
        c.content
        for c in w.rs.list_contributions(scope_id=w.scope_id)
        if "ondensed" in c.content and c.subject == "change-emission-failed"
    ]
    assert notes and "1741" in notes[0] and "480" in notes[0]
    assert w.order[:2] == [CONDENSE, VERDICT]


def test_a_verdict_that_fails_after_a_good_condense_keeps_the_condensed_context(w):
    w.set_context(text(900))
    w.condense_script = [resp(condensed(400))]
    w.script = [RuntimeError("the judge went away")]
    err = _fails(w)
    assert err.error_class == "RuntimeError"
    assert _words(w.context()) == 400  # passed its own checks: not a partial write


# -- batch and drain-refresh twins -----


def _members(w: CondenseWorld, n: int = 2):  # noqa: ANN202
    return [
        w.rs.append_contribution(
            scope_id=w.scope_id,
            content=f"batch note {i}",
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=contributor(w.scope_id),
        )
        for i in range(n)
    ]


def _batch(w: CondenseWorld, members, **kw):  # noqa: ANN001, ANN003, ANN202
    with _scope_lock(w.scope_id):
        return _judge_batch_and_record(
            contributions=members,
            scope=w.scope,
            stratum=w.stratum,
            fleet=w.fleet,
            record_store=w.rs,
            summary_store=w.summaries,
            scope_manager=w.manager,
            summary_max_words=500,
            **kw,
        )


def _batch_answer(members) -> dict:  # noqa: ANN001
    return {
        "verdicts": [
            {"contribution_id": m.id, "decision": "accept_as_context", "reasoning": "r"}
            for m in members
        ],
        "directive_ops": [],
        "new_context": None,
    }


def test_batch_twin_condenses_once_then_judges_the_batch(w):
    w.set_context(text(900))
    members = _members(w)
    w.reset_calls()
    w.condense_script = [resp(condensed(400))]
    w.script = [resp(_batch_answer(members))]
    _batch(w, members)
    assert w.order[0] == CONDENSE and w.order.count(CONDENSE) == 1
    assert "submit_batch_judgment" in w.order
    assert _words(w.context()) == 400


def test_batch_twin_a_failed_condense_fails_every_member_and_skips_the_batch(w):
    old = text(900)
    w.set_context(old)
    members = _members(w)
    w.reset_calls()
    w.condense_script = [resp(condensed(20))]
    results = _batch(w, members)
    assert {getattr(r, "error_class", None) for r in results} == {"CondenseFailed"}
    assert "submit_batch_judgment" not in w.order and w.context() == old


def test_drain_refresh_twin_condenses_before_the_refresh_verdict(w):
    w.set_context(text(900))
    members = _members(w)
    w.reset_calls()
    w.condense_script = [resp(condensed(400))]
    w.script = [resp(_batch_answer(members))]
    _batch(w, members, mode="input_change_refresh", input_changes=[], change_ids=[], hop=1)
    assert w.order[0] == CONDENSE


# -- the settings -----


def test_condense_max_tokens_default_and_override(w, tmp_path):
    assert ms.read(None, ms.CONDENSE_MAX_TOKENS) == 8192
    assert ms.CONDENSE_MAX_TOKENS.section == "judge"
    w.set_context(text(700))
    w.condense_script = [resp(condensed(400))]
    w.script = [resp(verdict())]
    w.contribute()
    assert w.condense_calls()[0]["max_tokens"] == 8192
    _config(w, "[memory]\ncondense_enabled = true\n[judge]\ncondense_max_tokens = 3000\n")
    w.set_context(text(700))
    w.condense_script = [resp(condensed(400))]
    w.contribute()
    assert w.condense_calls()[0]["max_tokens"] == 3000


def test_condense_max_tokens_bad_value_falls_back(tmp_path):
    cfg = tmp_path / ".strata" / "config.toml"
    cfg.parent.mkdir()
    cfg.write_text("[judge]\ncondense_max_tokens = 0\n")
    assert ms.read(cfg, ms.CONDENSE_MAX_TOKENS) == 8192


def test_condense_enabled_default_override_and_bad_value(tmp_path):
    assert ms.read(None, ms.CONDENSE_ENABLED) is False  # off by default in 1.24
    assert ms.CONDENSE_ENABLED.section == "memory"
    cfg = tmp_path / ".strata" / "config.toml"
    cfg.parent.mkdir()
    cfg.write_text("[memory]\ncondense_enabled = true\n")
    assert ms.read(cfg, ms.CONDENSE_ENABLED) is True
    cfg.write_text('[memory]\ncondense_enabled = "yes"\n')
    assert ms.read(cfg, ms.CONDENSE_ENABLED) is False


def test_condense_loss_floor_default_override_and_bad_value(tmp_path):
    assert ms.read(None, ms.CONDENSE_LOSS_FLOOR) == 0.05
    assert ms.CONDENSE_LOSS_FLOOR.section == "memory"
    cfg = tmp_path / ".strata" / "config.toml"
    cfg.parent.mkdir()
    cfg.write_text("[memory]\ncondense_loss_floor = 0.3\n")
    assert ms.read(cfg, ms.CONDENSE_LOSS_FLOOR) == 0.3
    cfg.write_text("[memory]\ncondense_loss_floor = 2\n")
    assert ms.read(cfg, ms.CONDENSE_LOSS_FLOOR) == 0.05


def test_the_verdict_path_floor_stays_at_half(w):
    """A within-budget rewrite is still guarded at 0.5 (2a), not at the condense floor."""
    w.set_context(text(400))
    w.script = [resp(verdict("accept_as_context", text(120, "n")))]
    err = _fails(w)
    assert err.error_class == "ContextLossHold"
