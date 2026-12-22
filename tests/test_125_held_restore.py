"""1.25 A3: under ``supervised`` / ``manual`` a scope session's restore WAITS for the operator
(``restore_requests``, migration 0040) instead of raising; under ``auto`` nothing changes. The
operator approves (the directive comes back, with a ``rule_change`` row), rejects or lets it lapse.
A retire the operator approved carries ``operator-approved`` provenance, and a later restore of it
is the operator's. An automation-level typo raises an alert."""

from __future__ import annotations

import pytest

from strata import alerts, forgetting, pending, review
from strata.fleet_config import FleetConfig
from strata.forgetting import RestoreNotAuthority, restore_directive
from tests.test_v120_forgetting_core import NOTICE, OWNER, _org_ids
from tests.test_v124_restore_governance import _level, _retire_by
from tests.test_v124_restore_governance import world as world  # noqa: PLC0414
from tests.test_v124_s4_restore import REASON


def _kw(world, level="supervised", **kw):  # noqa: ANN001, ANN003, ANN202
    return _level(world, level, **kw)


def _held(world, level="supervised"):  # noqa: ANN001, ANN202
    _retire_by(world, "scope-session")
    return restore_directive("c_suite", REASON, OWNER, **_kw(world, level))


def _requests(world, disposition=None):  # noqa: ANN001, ANN202
    return world[1].list_restore_requests(scope_id="g_org", disposition=disposition)


@pytest.mark.parametrize("how", ["supervised", "manual", "human_review"])
def test_a_restore_under_a_non_auto_level_is_held_not_raised(world, how) -> None:  # noqa: ANN001
    _retire_by(world, "scope-session")
    kw = _kw(world, how, human_review=1 if how == "human_review" else 0)
    held = restore_directive("c_suite", REASON, OWNER, **kw)
    assert held.held is True and held.request_id.startswith("rs_")
    assert "c_suite" not in _org_ids(world)  # nothing came back yet
    (request,) = _requests(world, "held")
    assert (request.id, request.directive_id, request.actor_session_id) == (
        held.request_id,
        "c_suite",
        "s_org",
    )
    assert request.reason == REASON


def test_a_second_restore_of_the_same_directive_reuses_the_held_request(world) -> None:  # noqa: ANN001
    first = _held(world)
    again = restore_directive("c_suite", REASON, OWNER, **_kw(world))
    assert again.request_id == first.request_id and len(_requests(world)) == 1
    assert again.held is True and len(_requests(world, "held")) == 1
    assert first.already_waiting is False and again.already_waiting is True


def test_auto_is_unchanged(world) -> None:  # noqa: ANN001
    _retire_by(world, "scope-session")
    done = restore_directive("c_suite", REASON, OWNER, **_kw(world, "auto"))
    assert getattr(done, "held", False) is False and "c_suite" in _org_ids(world)
    assert _requests(world) == []


def test_restore_needs_operator_stays_importable_as_a_deprecated_name() -> None:
    assert issubclass(forgetting.RestoreNeedsOperator, PermissionError)
    assert "deprecated" in (forgetting.RestoreNeedsOperator.__doc__ or "").lower()


def test_approving_brings_the_directive_back_with_a_rule_change_row(world) -> None:  # noqa: ANN001
    held = _held(world)
    act = review.approve(held.request_id, operator="oren", **_kw(world))
    assert act.action == "approve" and "c_suite" in _org_ids(world)
    assert _requests(world)[0].disposition == "approved"
    rows = world[1].list_metric_events(kind="rule_change", scope_id="g_org")
    assert [r["detail"]["op"] for r in rows] == ["restore"]
    assert rows[0]["detail"]["approved_by"] == "oren"
    restored_at, restored_by = world[1].restoration_of(
        world[1].retirement_for_directive("c_suite").id
    )
    assert restored_at and restored_by == "operator-approved:oren"


def test_rejecting_is_recorded_and_changes_nothing(world) -> None:  # noqa: ANN001
    held = _held(world)
    act = review.reject(held.request_id, "Not now.", operator="oren", **_kw(world))
    assert act.action == "reject" and act.reason == "Not now."
    assert "c_suite" not in _org_ids(world)
    (request,) = _requests(world)
    assert (request.disposition, request.resolution) == ("rejected", "Not now.")


def test_an_approval_after_the_directive_came_back_lapses(world) -> None:  # noqa: ANN001
    from strata.operator import operator_restore_directive  # noqa: PLC0415

    held = _held(world)
    operator_restore_directive("g_org", "c_suite", REASON, **_kw(world))
    act = review.approve(held.request_id, operator="oren", **_kw(world))
    assert act.action == "lapse" and _requests(world)[0].disposition == "lapsed"
    assert world[1].list_metric_events(kind="rule_change", scope_id="g_org") == []


def test_a_held_restore_is_on_the_review_list_and_the_scopes_pending_list(world) -> None:  # noqa: ANN001
    held = _held(world)
    items = review.list_held(record_store=world[1], scope_id="g_org").items
    (item,) = [i for i in items if i.id == held.request_id]
    assert item.kind == "restore_request" and "c_suite" in item.summary
    listed = pending.build_pending(
        world[1], "g_org", session_id="s_org", config_path=None, directive_content={}
    )
    (shown,) = [i for i in listed["items"] if i["id"] == f"held_{held.request_id}"]
    assert shown["kind"] == "held_review" and shown["about"]
    with pytest.raises(pending.PendingRefused):
        pending.dismiss_pending(
            world[1],
            f"held_{held.request_id}",
            "no",
            agent_scope="g_org",
            session_id="s",
            config_path=None,
        )


def test_a_retire_the_operator_approved_has_operator_approved_provenance(world) -> None:  # noqa: ANN001
    request = review.request_retirement(
        "g_org", "c_suite", "currency", NOTICE, actor_session_id="s_org", **_kw(world, "manual")
    )
    review.approve(request.id, operator="oren", **_kw(world, "manual"))
    assert world[1].retirement_for_directive("c_suite").retired_by == "operator-approved"


@pytest.mark.parametrize("level", ["auto", "supervised"])
def test_a_restore_of_an_operator_approved_retire_is_the_operators(world, level) -> None:  # noqa: ANN001
    request = review.request_retirement(
        "g_org", "c_suite", "currency", NOTICE, actor_session_id="s_org", **_kw(world, "manual")
    )
    review.approve(request.id, operator="oren", **_kw(world, "manual"))
    with pytest.raises(RestoreNotAuthority) as raised:
        restore_directive("c_suite", REASON, OWNER, **_kw(world, level))
    assert "strata operator restore-directive g_org c_suite" in str(raised.value)
    assert _requests(world) == []


def test_an_automation_typo_is_remembered_on_the_loaded_fleet() -> None:
    assert FleetConfig.model_validate(_minimal("supervize")).automation_invalid == "supervize"
    assert FleetConfig.model_validate(_minimal("manual")).automation_invalid is None
    assert FleetConfig.model_validate(_minimal(None, absent=True)).automation_invalid is None


def _minimal(value, absent=False):  # noqa: ANN001, ANN202
    data = {
        "strata": [{"id": "L0", "name": "x", "ordinal": 0}],
        "scopes": [{"id": "g_a", "name": "A", "stratum_id": "L0"}],
        "edges": [],
    }
    if not absent:
        data["automation"] = value
    return data


def _open(store):  # noqa: ANN001, ANN202
    return [a for a in alerts.list_alerts(store) if a["trigger"] == alerts.AUTOMATION_INVALID]


def test_an_automation_typo_raises_an_alert_and_a_fixed_value_closes_it(world) -> None:  # noqa: ANN001
    store = world[1]
    bad = FleetConfig.model_validate(_minimal("supervize"))
    alerts.evaluate_for_operator(store, fleet=bad)
    (alert,) = _open(store)
    assert "supervize" in alert["text"] and "auto" in alert["text"]
    alerts.evaluate_for_operator(store, fleet=FleetConfig.model_validate(_minimal("supervised")))
    assert _open(store) == []
