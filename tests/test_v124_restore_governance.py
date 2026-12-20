"""PR #261 blockers: a bound session's restore under the automation levels, and a directive the
operator retired (CEO ruling 2026-12-20: refuse with RestoreNeedsOperator, no held request)."""

from __future__ import annotations

import pytest

from strata import forgetting
from strata.forgetting import (
    RestoreNotAuthority,
    _retire_locked,
    restore_directive,
    retire_directive,
)
from tests import test_v18_243_publication_exception as t243
from tests.test_v120_forgetting_core import NOTICE, OWNER, _org_ids
from tests.test_v124_s4_restore import REASON

world = t243.world


def _level(world, level: str, *, human_review: int = 0):  # noqa: ANN001, ANN202
    fleet = world[0]
    if human_review:
        fleet.get_scope("g_org").human_review = human_review
    else:
        fleet.automation = level
    return {"fleet": fleet, "record_store": world[1], "summary_store": world[2]}


def _retire_by(world, retired_by: str):  # noqa: ANN001, ANN202
    return _retire_locked(
        "g_org",
        "c_suite",
        "currency",
        NOTICE,
        actor_session_id="s_org" if retired_by != "operator" else "operator",
        retired_by=retired_by,
        cause="act",
        end_condition=None,
        evidence_contribution_id=None,
        fleet=world[0],
        record_store=world[1],
        summary_store=world[2],
    )


def _nothing_written(world) -> None:  # noqa: ANN001
    assert "c_suite" not in _org_ids(world)
    assert world[1].list_metric_events(kind="directive_restored", scope_id="g_org") == []
    assert [
        e for e in world[1].list_change_events(scope_id="g_org") if e.kind == "directive_restored"
    ] == []


def test_restore_at_auto_is_applied(world) -> None:  # noqa: ANN001
    _retire_by(world, "scope-session")
    restore_directive("c_suite", REASON, OWNER, **_level(world, "auto"))
    assert "c_suite" in _org_ids(world)


@pytest.mark.parametrize("how", ["supervised", "manual", "human_review"])
def test_restore_under_a_non_auto_level_needs_the_operator_and_writes_nothing(world, how) -> None:  # noqa: ANN001
    _retire_by(world, "scope-session")
    kw = _level(world, how, human_review=1 if how == "human_review" else 0)
    with pytest.raises(forgetting.RestoreNeedsOperator) as raised:
        restore_directive("c_suite", REASON, OWNER, **kw)
    level = kw["fleet"].effective_automation("g_org")
    assert f"under {level}, a restore is the operator's" in str(raised.value)
    assert "strata operator restore-directive g_org c_suite" in str(raised.value)
    _nothing_written(world)
    (row,) = world[1].list_metric_events(kind="restore_refused_needs_operator", scope_id="g_org")
    detail = row["detail"]
    assert detail["directive_id"] == "c_suite" and detail["level"] == level
    assert detail["session_id"] == OWNER.session_id


@pytest.mark.parametrize("level", ["auto", "supervised"])
def test_an_operator_retired_directive_is_not_restorable_by_a_scope_session(world, level) -> None:  # noqa: ANN001
    _retire_by(world, "operator")
    with pytest.raises(RestoreNotAuthority) as raised:
        restore_directive("c_suite", REASON, OWNER, **_level(world, level))
    assert "strata operator restore-directive g_org c_suite" in str(raised.value)
    _nothing_written(world)


def test_the_operator_door_restores_an_operator_retired_directive(world) -> None:  # noqa: ANN001
    from strata.operator import operator_restore_directive  # noqa: PLC0415

    _retire_by(world, "operator")
    kw = _level(world, "manual")
    operator_restore_directive("g_org", "c_suite", REASON, **kw)
    assert "c_suite" in _org_ids(world)


def test_the_operator_door_restores_a_scope_retired_directive_unchanged(world) -> None:  # noqa: ANN001
    from strata.operator import operator_restore_directive  # noqa: PLC0415

    retire_directive("g_org", "c_suite", "currency", NOTICE, OWNER, **_level(world, "auto"))
    operator_restore_directive("g_org", "c_suite", REASON, **_level(world, "supervised"))
    assert "c_suite" in _org_ids(world)
