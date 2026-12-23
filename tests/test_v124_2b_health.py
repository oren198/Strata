"""Slice 2b: the memory_health pending item. Derived from the outcome rows: a frozen scope learns it
is frozen. Opens after N consecutive failed outcomes or on any context-loss hold, closes at the next
success, one open item per scope, first in the list, dismissable with a reason."""

from __future__ import annotations

import pytest

from strata import memory_settings as ms
from strata import pending
from strata.app import JudgeUnavailable

from .v124_2b_support import OutcomeWorld, answer, resp, text

pytestmark = pytest.mark.usefixtures("relation_stub")


def _no_condense(tmp_path):  # noqa: ANN001, ANN202
    """The verdict-path guard is what these tests exercise: switch condense-first off."""
    cfg = tmp_path / "no_condense" / ".strata" / "config.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("[memory]\ncondense_enabled = false\n")
    return cfg


@pytest.fixture
def w(tmp_path):  # noqa: ANN001, ANN201
    world = OutcomeWorld(tmp_path / "w")
    world.seed()
    world.manager.config_path = _no_condense(tmp_path)
    yield world
    world.close()


def _health(w: OutcomeWorld, *, config_path=None):  # noqa: ANN001, ANN202
    block = pending.build_pending(
        w.rs, w.scope_id, session_id="s1", config_path=config_path, record_shown=False
    )
    items = [] if block is None else block["items"]
    return [i for i in items if i["kind"] == "memory_health"]


def test_it_opens_after_three_failures_and_not_after_two(w):
    w.fail(2)
    assert _health(w) == []
    w.fail(1)
    (item,) = _health(w)
    assert item["id"].startswith("mh_")
    assert item["about"]["failures"] == 3


def test_it_opens_on_the_first_context_loss_hold(w):
    w.set_context(text(900))
    w.script = [resp(answer(new_context=text(30, "n")))]
    with pytest.raises(JudgeUnavailable):
        w.contribute()
    (item,) = _health(w)
    assert "context" in item["reason"] and "900" in item["reason"] and "30" in item["reason"]
    assert "the contribution is pending" in item["reason"]


def test_later_failures_update_the_one_item_and_never_stack(w):
    w.fail(3)
    (first,) = _health(w)
    w.fail(2)
    (later,) = _health(w)
    assert later["id"] == first["id"]
    assert later["about"]["failures"] == 5


def test_the_text_names_the_classes_and_the_last_success(w):
    w.fail(3)
    (item,) = _health(w)
    reason = item["reason"]
    assert "has not accepted a contribution since" in reason
    assert "the last 3 attempts failed" in reason and "RuntimeError" in reason
    assert "nothing is lost" in reason and "tell the operator" in reason


def test_a_success_closes_it_and_writes_the_acted_row(w):
    w.fail(3)
    assert _health(w)
    w.script = [resp(answer("accept_as_context"))]
    w.contribute()
    assert _health(w) == []
    handled = [
        r for r in w.rs.list_metric_events(kind="pending_handled") if r["scope_id"] == w.scope_id
    ]
    assert (
        handled[-1]["detail"]["how"] == "acted"
        and handled[-1]["detail"]["item_kind"] == "memory_health"
    )


def test_a_decline_is_a_success_for_this_purpose(w):
    w.fail(3)
    w.script = [resp(answer("decline"))]
    w.contribute()
    assert _health(w) == []


def test_a_new_episode_opens_a_new_item_after_a_success(w):
    w.fail(3)
    (first,) = _health(w)
    w.script = [resp(answer("accept_as_context"))]
    w.contribute()
    w.fail(3)
    (second,) = _health(w)
    assert second["id"] != first["id"]


def test_it_shows_first_before_declined(w):
    w.script = [resp(answer("decline"))]
    w.contribute()  # a declined notice
    w.fail(3)
    block = pending.build_pending(
        w.rs, w.scope_id, session_id="s1", config_path=None, record_shown=False
    )
    kinds = [i["kind"] for i in block["items"]]
    assert kinds[0] == "memory_health" and "declined" in kinds


def test_the_scope_can_dismiss_it_with_a_reason(w):
    w.fail(3)
    (item,) = _health(w)
    with pytest.raises(pending.PendingRefused):
        pending.dismiss_pending(
            w.rs, item["id"], " ", agent_scope=w.scope_id, session_id="s1", config_path=None
        )
    out = pending.dismiss_pending(
        w.rs, item["id"], "known outage", agent_scope=w.scope_id, session_id="s1", config_path=None
    )
    assert out["state"] == "dismissed" and out["kind"] == "memory_health"
    assert _health(w) == []
    w.fail(1)  # the same episode stays dismissed
    assert _health(w) == []


def test_another_scope_cannot_dismiss_it(w):
    w.fail(3)
    (item,) = _health(w)
    with pytest.raises(pending.PendingRefused):
        pending.dismiss_pending(
            w.rs, item["id"], "no", agent_scope="g_other", session_id="s1", config_path=None
        )


def test_daily_cap_failures_never_count_toward_memory_health(w, monkeypatch):
    from strata.judge_usage import JudgeDailyCapReached

    w.fail(5, JudgeDailyCapReached(10, 10))
    assert _health(w) == []
    w.fail(2)
    assert _health(w) == []  # only the two real failures count


def test_the_threshold_setting_default_override_and_bad_value(tmp_path):
    assert ms.read(None, ms.MEMORY_HEALTH_FAILURES) == 3
    cfg = tmp_path / ".strata" / "config.toml"
    cfg.parent.mkdir()
    cfg.write_text("[pending]\nmemory_health_failures = 1\n")
    assert ms.read(cfg, ms.MEMORY_HEALTH_FAILURES) == 1
    assert ms.MEMORY_HEALTH_FAILURES.section == "pending"
    cfg.write_text("[pending]\nmemory_health_failures = 0\n")
    assert ms.read(cfg, ms.MEMORY_HEALTH_FAILURES) == 3


def test_the_threshold_setting_changes_when_it_opens(w, tmp_path):
    cfg = tmp_path / ".strata" / "config.toml"
    cfg.parent.mkdir()
    cfg.write_text("[pending]\nmemory_health_failures = 1\n")
    w.fail(1)
    assert len(_health(w, config_path=cfg)) == 1
    assert _health(w) == []  # the default of 3 is not reached


def test_an_escalated_item_is_listed_for_the_operator_only_while_open(w):
    w.fail(3)
    (item,) = _health(w)
    w.rs.escalate_pending(
        item_id=item["id"], scope_id=w.scope_id, kind="memory_health", reason="days"
    )
    assert [r["item_id"] for r in pending.operator_pending(w.rs, scope_id=w.scope_id)] == [
        item["id"]
    ]
    w.script = [resp(answer("accept_as_context"))]
    w.contribute()
    assert pending.operator_pending(w.rs, scope_id=w.scope_id) == []


def test_the_open_item_is_counted_in_the_pending_report(w):
    w.fail(3)
    report = pending.pending_report(w.rs, scope_id=w.scope_id)
    assert report["open_by_kind"].get("memory_health") == 1


def test_g_arch_replay_three_holds_open_memory_health_and_the_stats_show_it(w):
    from datetime import UTC, datetime

    from strata.metrics import format_memory_report, memory_report

    w.set_context(text(1741))
    for _ in range(3):
        w.script = [resp(answer(new_context=text(33, "n")))]
        with pytest.raises(JudgeUnavailable) as held:
            w.contribute()
        assert held.value.error_class == "ContextLossHold"
    (item,) = _health(w)
    assert "context" in item["reason"] and "1741" in item["reason"]
    report = memory_report(w.rs, since_days=30, now=datetime.now(UTC))
    scope = report["scopes"][w.scope_id]
    assert scope["failures_since_success"] == {"ContextLossHold": 3}
    assert scope["last_success_at"] is not None and scope["last_success_age_seconds"] >= 0
    assert w.scope_id in format_memory_report(report) and "ContextLossHold" in format_memory_report(
        report
    )


def test_memory_health_is_read_from_the_record_so_a_missing_metrics_table_still_shows_it(w):
    w.fail(3)
    w.rs._conn.execute("DROP TABLE metrics_events")  # noqa: SLF001
    w.rs._conn.commit()  # noqa: SLF001
    (item,) = _health(w)
    assert item["about"]["failures"] == 3


def test_memory_health_survives_the_metrics_rows_being_purged(w):
    w.fail(3)
    w.rs._conn.execute("DELETE FROM metrics_events")  # noqa: SLF001
    w.rs._conn.commit()  # noqa: SLF001
    (item,) = _health(w)
    assert item["about"]["failures"] == 3 and "RuntimeError" in item["reason"]


def test_a_loss_hold_item_is_read_from_the_record_too(w):
    w.set_context(text(900))
    w.script = [resp(answer(new_context=text(30, "n")))]
    with pytest.raises(JudgeUnavailable):
        w.contribute()
    w.rs._conn.execute("DELETE FROM metrics_events")  # noqa: SLF001
    w.rs._conn.commit()  # noqa: SLF001
    (item,) = _health(w)
    assert "900→30" in item["reason"]


def test_a_lost_dismissal_only_shows_the_item_again(w):
    w.fail(3)
    (item,) = _health(w)
    pending.dismiss_pending(
        w.rs, item["id"], "known", agent_scope=w.scope_id, session_id="s1", config_path=None
    )
    assert _health(w) == []
    w.rs._conn.execute("DELETE FROM metrics_events")  # noqa: SLF001
    w.rs._conn.commit()  # noqa: SLF001
    assert len(_health(w)) == 1
