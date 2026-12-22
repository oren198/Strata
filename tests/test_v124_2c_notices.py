"""Slice 2c fix round (CEO ruling 3): the notice backstop, lineage tolerance, the prompt, and the
memory_health / retry behaviour after a failed condense. Scripted judge, no live calls."""

from __future__ import annotations

import pytest

from strata import memory_settings as ms
from strata import pending
from strata.app import JudgeUnavailable
from strata.condense import CONDENSE_SYSTEM_PROMPT

from .v124_2c_support import CondenseWorld, condensed, resp, text, verdict

pytestmark = pytest.mark.usefixtures("relation_stub")

CONDENSE = "submit_condensed_context"
RETIRED = (
    "2027-04-14 notice: the directive 'every ledger deploy needs two approvals' was retired on "
    "2027-04-14 by the scope authority (g_ledger). Do not apply the old rule."
)
CORRECTION = "2027-04-21 correction: the audit export runs on the 3rd business day; that was wrong."


@pytest.fixture
def w(tmp_path):  # noqa: ANN001, ANN201
    world = CondenseWorld(tmp_path / "w")
    world.seed()
    yield world
    world.close()


def _config(w: CondenseWorld, body: str) -> None:
    cfg = w.root / ".strata"
    cfg.mkdir(exist_ok=True)
    (cfg / "config.toml").write_text(body)
    w.manager.config_path = cfg / "config.toml"


_PAD = " ".join(f"status{i}" for i in range(40))  # keeps a short answer above the 25-word floor


def _answer(*lines: str, dropped: tuple[str, ...] = ()) -> dict:
    lines = (*lines, _PAD)
    return {
        "new_context": "\n".join(lines),
        "context_lineage": [{"line": i + 1, "sources": []} for i in range(len(lines))],
        "dropped_note_ids": list(dropped),
        "reasoning": "kept the current state of each topic",
    }


def _context(*special: str, filler: int = 600) -> str:
    """An over-budget context: *special* lines (numbered like the c2c items) among filler lines."""
    body = text(filler).split("\n")
    lines = [f"L{i + 1:02d} {ln}" for i, ln in enumerate(body)]
    lines[3:3] = [f"L99 {s}" for s in special]
    return "\n".join(lines)


def _fails(w: CondenseWorld) -> JudgeUnavailable:
    with pytest.raises(JudgeUnavailable) as caught:
        w.contribute()
    return caught.value


def _held(w: CondenseWorld):  # noqa: ANN202
    return w.rs.list_held_condenses(scope_id=w.scope_id, disposition="held")


def _words(s: str) -> int:
    return len(s.split())


# -- the notice backstop -------------------------------------------------------------------------


def test_a_missing_notice_gets_one_retry_naming_it_verbatim_then_the_condense_is_written(w):
    w.set_context(_context(RETIRED))
    w.condense_script = [resp(_answer("a short status line")), resp(_answer("short", RETIRED))]
    w.script = [resp(verdict("accept_as_context", RETIRED + "\n" + text(30, "v")))]
    w.contribute()
    assert w.order.count(CONDENSE) == 2
    retry = str(w.condense_calls()[1]["messages"][-1])
    assert RETIRED in retry and "verbatim" in retry.lower()
    assert RETIRED in w.rs_context_before_verdict()  # the condensed context kept it verbatim
    assert not _held(w) and not w.rows("condense_failed")


def test_a_notice_missing_twice_is_held_and_never_written(w):
    old = _context(RETIRED)
    w.set_context(old)
    w.condense_script = [resp(_answer("only status")), resp(_answer("only status again"))]
    err = _fails(w)
    assert err.error_class == "CondenseFailed" and "notice lines missing" in str(err)
    assert w.context() == old and "submit_judgment" not in w.order
    (row,) = _held(w)
    assert "notice lines missing" in row.reason and RETIRED[:40] in row.reason
    (fail,) = w.rows("condense_failed")
    assert fail["detail"]["cause"] == "CondenseNoticeHold"


def test_a_held_notice_condense_appears_for_the_operator(w):
    from strata import review

    w.set_context(_context(RETIRED))
    w.condense_script = [resp(_answer("x")), resp(_answer("y"))]
    _fails(w)
    (row,) = _held(w)
    item = next(i for i in review.list_held(record_store=w.rs).items if i.id == row.id)
    assert item.kind == "condense" and "notice lines missing" in item.summary


def test_notice_lines_that_alone_exceed_the_budget_hold_without_any_condense_call(w):
    big = " ".join(f"w{i}" for i in range(260))
    w.set_context(_context(f"was retired: {big}", f"correction: {big}"))
    err = _fails(w)
    assert CONDENSE not in w.order  # never a loop
    assert "notice lines missing" in str(err) or "exceed" in str(err)
    (row,) = _held(w)
    assert "exceed the budget" in row.reason


def test_a_retry_over_budget_because_of_the_notices_is_held_not_a_failure(w):
    notice = "was retired: " + " ".join(f"n{i}" for i in range(300))
    w.set_context(_context(notice))
    filler = " ".join(f"f{i}" for i in range(400))
    w.condense_script = [resp(_answer("short")), resp(_answer(notice, filler))]
    err = _fails(w)
    assert "CondenseOverBudget" not in str(err) and len(_held(w)) == 1
    assert w.rows("condense_failed")[0]["detail"]["cause"] == "CondenseNoticeHold"


def test_over_budget_for_a_reason_other_than_the_notices_is_still_a_condense_failure(w):
    w.set_context(_context(RETIRED))
    w.condense_script = [
        resp(_answer(RETIRED, text(700, "z"))),
        resp(_answer(RETIRED, text(700, "z"))),
    ]
    err = _fails(w)
    assert "CondenseOverBudget" in str(err) and not _held(w)


def test_false_positive_an_ordinary_line_that_says_retired_is_kept_harmlessly(w):
    line = "the old build server was retired last year"
    w.set_context(_context(line))
    w.condense_script = [resp(_answer("status")), resp(_answer("status", line))]
    w.script = [resp(verdict("accept_as_context", line + "\n" + text(30, "v")))]
    w.contribute()
    assert line in w.rs_context_before_verdict()  # kept verbatim: it only over-keeps


def test_known_gap_a_free_text_notice_outside_the_lexicon_is_not_protected(w):
    gap = "we got the export day wrong; it is the 3rd"  # no marker word
    w.set_context(_context(gap))
    w.condense_script = [resp(_answer("only status"))]
    w.script = [resp(verdict("accept_as_context", text(30, "v")))]
    w.contribute()
    assert w.order.count(CONDENSE) == 1  # no retry: nothing matched
    assert gap not in w.rs_context_before_verdict()  # documented gap: the prompt is the only guard


def test_the_label_prefix_is_ignored_and_matching_is_case_insensitive_on_whole_words(w):
    w.set_context(_context("RETIRED rule, no replacement"))
    w.condense_script = [resp(_answer("status", "RETIRED rule, no replacement"))]
    w.script = [
        resp(verdict("accept_as_context", "RETIRED rule, no replacement\n" + text(30, "v")))
    ]
    w.contribute()
    assert w.order.count(CONDENSE) == 1  # the L99 prefix of the old line did not matter
    w.reset_calls()
    w.set_context(_context("a retirement of the old rule"))  # 'retirement' is not 'retired'
    w.condense_script = [resp(_answer("status"))]
    w.script = [resp(verdict("accept_as_context", text(30, "v")))]
    w.contribute()
    assert w.order.count(CONDENSE) == 1


def test_an_empty_marker_list_switches_the_check_off_and_a_custom_list_replaces_it(w):
    _config(w, "[memory]\ncondense_enabled = true\ncondense_notice_markers = []\n")
    w.set_context(_context(RETIRED))
    w.condense_script = [resp(_answer("status"))]
    w.script = [resp(verdict("accept_as_context", text(30, "v")))]
    w.contribute()
    assert w.order.count(CONDENSE) == 1 and not _held(w)
    _config(w, '[memory]\ncondense_enabled = true\ncondense_notice_markers = ["decommissioned"]\n')
    w.reset_calls()
    old = _context("the gateway was decommissioned in May")
    w.set_context(old)
    w.condense_script = [resp(_answer("a")), resp(_answer("b"))]
    err = _fails(w)
    assert "notice lines missing" in str(err) and len(_held(w)) == 1


def test_the_notice_markers_setting_default_override_and_bad_values(tmp_path):
    assert ms.read(None, ms.CONDENSE_NOTICE_MARKERS) == [
        "retired",
        "withdrawn",
        "withdrawal",
        "correction",
        "was wrong",
        "superseded by",
        "no longer applies",
    ]
    assert ms.CONDENSE_NOTICE_MARKERS.section == "memory"
    cfg = tmp_path / ".strata" / "config.toml"
    cfg.parent.mkdir()
    cfg.write_text('[memory]\ncondense_notice_markers = ["gone"]\n')
    assert ms.read(cfg, ms.CONDENSE_NOTICE_MARKERS) == ["gone"]
    for bad in ('"retired"', "[1, 2]", "5"):
        cfg.write_text(f"[memory]\ncondense_notice_markers = {bad}\n")
        assert ms.read(cfg, ms.CONDENSE_NOTICE_MARKERS)[0] == "retired"


def test_batch_twin_notices_missing_twice_fails_every_member_and_holds_one_item(w):
    from tests.test_v124_2c_condense import _batch, _members  # noqa: PLC0415

    old = _context(RETIRED)
    w.set_context(old)
    members = _members(w)
    w.reset_calls()
    w.condense_script = [resp(_answer("a")), resp(_answer("b"))]
    results = _batch(w, members)
    assert {r.error_class for r in results} == {"CondenseFailed"}
    assert w.context() == old and len(_held(w)) == 1


# -- the prompt (one change) ---------------------------------------------------------------------


def test_the_prompt_asks_for_notices_verbatim_and_for_superseded_status_to_go():
    assert "VERBATIM" in CONDENSE_SYSTEM_PROMPT
    assert "correction, retirement or withdrawal" in CONDENSE_SYSTEM_PROMPT
    assert "later status on the same topic" in CONDENSE_SYSTEM_PROMPT


# -- lineage tolerance -----------------------------------------------------------------------------


def test_an_unknown_id_in_the_lineage_is_dropped_with_a_warning_when_the_rest_is_valid(w):
    w.set_context(text(700))
    answer = _answer("a status line", "another status line")
    answer["context_lineage"][0]["sources"] = ["c_not_a_note"]
    w.condense_script = [resp(answer)]
    w.script = [resp(verdict("accept_as_context", text(30, "v")))]
    w.contribute()
    (row,) = [r for r in w.rows("context_shrink") if r["detail"].get("source") == "condense"]
    assert any("c_not_a_note" in x for x in row["detail"]["lineage_warnings"])
    assert not w.rows("condense_failed")


def test_a_malformed_lineage_still_fails_by_name(w):
    w.set_context(text(700))
    answer = _answer("a status line")
    answer["context_lineage"] = [{"line": 9, "sources": []}]  # no such line
    w.condense_script = [resp(answer)]
    assert "CondenseBadLineage" in str(_fails(w))


def test_an_unknown_id_in_dropped_note_ids_is_ignored_with_a_recorded_warning(w):
    w.set_context(text(700))
    w.condense_script = [resp(_answer("a status line", dropped=("L01", "c_not_a_note")))]
    w.script = [resp(verdict("accept_as_context", text(30, "v")))]
    w.contribute()
    (row,) = [r for r in w.rows("context_shrink") if r["detail"].get("source") == "condense"]
    warned = " ".join(row["detail"]["lineage_warnings"])
    assert "L01" in warned and "c_not_a_note" in warned
    assert row["detail"]["dropped_note_ids"] == [] and not w.rows("condense_failed")


def _health(w: CondenseWorld) -> list[dict]:
    block = pending.build_pending(
        w.rs, w.scope_id, session_id="s1", config_path=None, record_shown=False
    )
    items = [] if block is None else block["items"]
    return [i for i in items if i["kind"] == "memory_health"]


def _over_twice(
    w: CondenseWorld,
) -> None:  # a 700-word context answered with 600: under 25% progress
    w.condense_script = [resp(_answer(text(600, "z"))), resp(_answer(text(600, "z")))]
    assert "CondenseOverBudget" in str(_fails(w))


def test_memory_health_opens_at_three_consecutive_condense_failures_and_not_at_two(w):
    w.set_context(text(700))
    _over_twice(w)
    _over_twice(w)
    assert _health(w) == []
    _over_twice(w)
    (item,) = _health(w)
    assert item["about"]["failures"] == 3


def test_after_a_condense_over_budget_the_contribution_waits_and_the_next_attempt_condenses_afresh(
    w,
):
    w.set_context(text(700))
    w.condense_script = [resp(_answer(text(600, "z"))), resp(_answer(text(600, "z")))]
    err = _fails(w)
    assert w.rs.get_judgment(err.contribution_id) is None  # waits; nothing retries by itself
    w.reset_calls()
    w.condense_script = [resp(_answer(text(400, "n")))]
    w.script = [resp(verdict("accept_as_context", text(410, "v")))]
    from strata.app import rejudge_contribution

    rejudge_contribution(
        err.contribution_id,
        fleet=w.fleet,
        record_store=w.rs,
        summary_store=w.summaries,
        scope_manager=w.manager,
        summary_max_words=500,
    )
    assert w.order[0] == CONDENSE  # a fresh condense on the next attempt
    assert w.rs.get_judgment(err.contribution_id) is not None


# -- the target margin (condense_target_ratio) ----------------------------


def test_the_condense_is_asked_for_the_target_not_the_budget(w):
    w.set_context(text(900))
    w.condense_script = [resp(condensed(300))]
    w.script = [resp(verdict("accept_as_context", text(310, "v")))]
    w.contribute()
    sent = str(w.condense_calls()[0]["messages"][0])
    assert "WORD BUDGET: 500" in sent and "TARGET: at most 400" in sent


def test_a_first_answer_at_520_gets_a_retry_naming_520_and_the_400_target(w):
    w.set_context(text(900))
    w.condense_script = [resp(condensed(520)), resp(condensed(380))]
    w.script = [resp(verdict("accept_as_context", text(390, "v")))]
    w.contribute()
    retry = str(w.condense_calls()[1]["messages"][-1])
    assert "520 words by our count" in retry and "at most 400" in retry


def test_the_fits_check_stays_at_the_budget_so_an_answer_between_target_and_budget_is_written(w):
    w.set_context(text(900))
    w.condense_script = [resp(condensed(450))]
    w.script = [resp(verdict("accept_as_context", text(460, "v")))]
    w.contribute()
    assert w.order.count(CONDENSE) == 1 and not w.rows("condense_failed")


def test_the_target_ratio_setting_default_override_and_bad_values(w, tmp_path):
    assert ms.read(None, ms.CONDENSE_TARGET_RATIO) == 0.8
    _config(w, "[memory]\ncondense_enabled = true\ncondense_target_ratio = 0.5\n")
    w.set_context(text(900))
    w.condense_script = [resp(condensed(240))]
    w.script = [resp(verdict("accept_as_context", text(250, "v")))]
    w.contribute()
    assert "TARGET: at most 250" in str(w.condense_calls()[0]["messages"][0])
    cfg = tmp_path / "c.toml"
    for bad in ("0.0", "1.5", '"x"'):
        cfg.write_text(f"[memory]\ncondense_target_ratio = {bad}\n")
        assert ms.read(cfg, ms.CONDENSE_TARGET_RATIO) == 0.8
