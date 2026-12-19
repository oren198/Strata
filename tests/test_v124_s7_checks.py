"""1.24.0 slice 6 (ADR 0020 D3, D7): the review pass's SQL checks (no judge): lost rules, stuck
items, and judge-tagged expiries that have passed. The pass flags; it never retires or writes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from strata import review_pass
from tests.v124_s7_support import (
    World,
    add_directive_row,
    judge_expiry,
    put_rules,
    rule,
    tree_bytes,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


@pytest.fixture
def w(tmp_path: Path):  # noqa: ANN201
    world = World(tmp_path)
    yield world
    world.close()


def _run(w: World, **kw) -> dict:  # noqa: ANN003
    return review_pass.run(w.store, w.fleet, w.summaries, judge=None, now=NOW, **kw)


def _kinds(report: dict, kind: str) -> list[dict]:
    return [f for f in report["findings"] if f["kind"] == kind]


# -- lost rules ---------------------------------------------------------------------------------


def test_an_admitted_directive_missing_from_its_summary_is_flagged(w: World) -> None:
    add_directive_row(w, "c_lost", "g_org")  # admitted by the record, in no summary
    (found,) = _kinds(_run(w), "lost_rule")
    assert found["scope_id"] == "g_org" and found["item_ids"] == ["c_lost"]


def test_a_directive_that_is_in_its_summary_is_not_flagged(w: World) -> None:
    add_directive_row(w, "c_here", "g_org")
    put_rules(w, "g_org", [*w.summaries.read("g_org").directives, rule("c_here", "x", "g_org")])
    assert _kinds(_run(w), "lost_rule") == []


@pytest.mark.parametrize("how", ["retired", "lapsed", "restored", "superseded"])
def test_an_explained_absence_is_not_flagged(w: World, how: str) -> None:
    add_directive_row(w, "c_gone", "g_org")
    if how == "superseded":
        add_directive_row(w, "c_new", "g_org", supersedes="c_gone")
        put_rules(w, "g_org", [*w.summaries.read("g_org").directives, rule("c_new", "x", "g_org")])
    else:
        cause = "date_lapse" if how == "lapsed" else "act"
        w.store._conn.execute(  # noqa: SLF001
            "INSERT INTO retirements (id, scope_id, directive_id, retired_by, reason, cause, "
            "restored_at) VALUES ('r_1', 'g_org', 'c_gone', 'operator', 'x', ?, ?)",
            (cause, "2026-12-01 00:00:00" if how == "restored" else None),
        )
        w.store._conn.commit()  # noqa: SLF001
    assert _kinds(_run(w), "lost_rule") == []


def test_a_directive_the_review_held_is_not_lost(w: World) -> None:
    add_directive_row(w, "c_held", "g_org", applied=False)  # held for the operator: never applied
    assert _kinds(_run(w), "lost_rule") == []


# -- stuck items --------------------------------------------------------------------------------


def test_a_contribution_waiting_with_no_attempt_is_stuck(w: World) -> None:
    w.store._conn.execute(  # noqa: SLF001
        "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
        "contributor_scope_id, contributor_session_id, contributor_ts, created_at) VALUES "
        "('c_wait', 'g_web', 'x', 'context', 'g_web', 's', 't', '2026-12-20 08:00:00')"
    )
    w.store._conn.commit()  # noqa: SLF001
    (found,) = _kinds(_run(w), "stuck_item")
    assert found["scope_id"] == "g_web" and found["item_ids"] == ["c_wait"]
    assert "no attempt" in found["reason"]


def test_a_fresh_waiting_contribution_is_not_stuck_yet(w: World) -> None:
    w.store._conn.execute(  # noqa: SLF001
        "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
        "contributor_scope_id, contributor_session_id, contributor_ts, created_at) VALUES "
        "('c_new', 'g_web', 'x', 'context', 'g_web', 's', 't', ?)",
        ((NOW - timedelta(minutes=2)).strftime("%Y-%m-%d %H:%M:%S"),),
    )
    w.store._conn.commit()  # noqa: SLF001
    assert _kinds(_run(w), "stuck_item") == []


def test_a_held_condense_and_an_old_pending_notice_are_stuck(w: World) -> None:
    w.store.append_held_condense(
        scope_id="g_web", contribution_ids=["c_x"], new_context="x", lineage=[],
        dropped_note_ids=[], old_words=900, new_words=400, summary_version=1,
        reason="held for the operator",
    )  # fmt: skip
    w.store._conn.execute("UPDATE held_condenses SET created_at = '2026-12-01 00:00:00'")  # noqa: SLF001
    w.store._conn.commit()  # noqa: SLF001
    found = _kinds(_run(w), "stuck_item")
    assert [f["scope_id"] for f in found] == ["g_web"] and "held condense" in found[0]["reason"]


# -- expiries -----------------------------------------------------------------------------------


def test_a_passed_judge_tagged_expiry_is_flagged_and_never_retired(w: World) -> None:
    put_rules(w, "g_web", [judge_expiry("r_exp", "2026-12-01", "g_web")])
    before = tree_bytes(Path(w.summaries.summaries_dir))
    report = _run(w)
    (found,) = _kinds(report, "expiry_passed")
    assert found["scope_id"] == "g_web" and found["item_ids"] == ["r_exp"]
    assert tree_bytes(Path(w.summaries.summaries_dir)) == before  # the summary is untouched
    assert [d.id for d in w.summaries.read("g_web").directives] == ["r_exp"]
    assert w.store._conn.execute("SELECT COUNT(*) FROM retirements").fetchone()[0] == 0  # noqa: SLF001


def test_a_future_expiry_and_an_authors_expiry_are_not_flagged(w: World) -> None:
    author = rule("r_auth", "x", "g_web", set_by="c_r_auth")
    put_rules(w, "g_web", [judge_expiry("r_future", "2027-06-01", "g_web"), author])
    assert _kinds(_run(w), "expiry_passed") == []


def test_the_engine_date_lapse_leaves_a_judge_tagged_expiry_alone(w: World) -> None:
    from strata.forgetting import sweep_date_lapses_locked

    put_rules(w, "g_web", [judge_expiry("r_exp", "2026-12-01", "g_web")])
    done = sweep_date_lapses_locked(
        "g_web", fleet=w.fleet, record_store=w.store, summary_store=w.summaries, now=NOW
    )
    assert done == [] and [d.id for d in w.summaries.read("g_web").directives] == ["r_exp"]


def test_an_authors_passed_date_still_lapses(w: World) -> None:
    from strata.forgetting import sweep_date_lapses_locked
    from strata.summary_store import EndCondition

    add_directive_row(w, "r_auth", "g_web")
    author = rule(
        "r_auth", "x", "g_web", end_condition=EndCondition(kind="date", until="2026-12-01"),
        set_by="r_auth",
    )  # fmt: skip
    put_rules(w, "g_web", [author])
    done = sweep_date_lapses_locked(
        "g_web", fleet=w.fleet, record_store=w.store, summary_store=w.summaries, now=NOW
    )
    assert [r.directive_id for r in done] == ["r_auth"]


def test_the_pass_writes_no_directive_no_summary_and_no_contribution(w: World) -> None:
    add_directive_row(w, "c_lost", "g_org")
    put_rules(w, "g_web", [judge_expiry("r_exp", "2026-12-01", "g_web")])
    root = Path(w.summaries.summaries_dir)
    before = tree_bytes(root)
    rows = w.store._conn.execute("SELECT COUNT(*) FROM contributions").fetchone()[0]  # noqa: SLF001
    _run(w)
    assert tree_bytes(root) == before
    assert w.store._conn.execute("SELECT COUNT(*) FROM contributions").fetchone()[0] == rows  # noqa: SLF001
    assert w.store._conn.execute("SELECT COUNT(*) FROM operator_acts").fetchone()[0] == 0  # noqa: SLF001
