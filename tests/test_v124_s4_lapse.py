"""1.24.0 slice 4 (D7): a date lapse announces itself exactly as a manual retire does, is
acknowledged the same way, and is counted per period in ``strata stats memory``."""

from __future__ import annotations

from strata import notices
from strata.forgetting import ENGINE_ACTOR, retire_directive, sweep_date_lapses
from strata.perspective import compose_perspective
from strata.summary_store import EndCondition
from tests import test_v18_243_publication_exception as t243
from tests.test_v120_forgetting_core import NOTICE, NOW, OWNER, _kw, _set_end

world = t243.world


def _audience(world, directive_id: str) -> dict[str, list[str]]:  # noqa: ANN001
    store = world[1]
    return {
        scope: sorted(
            e.kind
            for e in store.list_change_events(scope_id=scope)
            if e.item_id == directive_id and e.kind == "directive_retired"
        )
        for scope in ("g_org", "g_web", "g_api")
    }


def _read_as(world, scope_id: str, session_id: str) -> int:  # noqa: ANN001
    fleet, store, summaries = world
    perspective = compose_perspective(
        scope_id,
        fleet=fleet,
        summary_store=summaries,
        change_event_reader=lambda s: store.list_change_events(scope_id=s),
    )
    return notices.record_deliveries(
        store, perspective, scope_id=scope_id, session_id=session_id, config_path=None
    )


def test_a_lapse_reaches_the_same_audience_as_a_manual_retire(world) -> None:  # noqa: ANN001
    _set_end(world, "c_suite", EndCondition(kind="date", until="2026-11-09"))
    retire_directive("g_org", "c_tokens", "currency", NOTICE, OWNER, **_kw(world))
    lapsed = sweep_date_lapses("g_org", now=NOW, **_kw(world))
    assert [r.directive_id for r in lapsed] == ["c_suite"]
    assert lapsed[0].actor_session_id == ENGINE_ACTOR and lapsed[0].cause == "date_lapse"
    manual, lapse = _audience(world, "c_tokens"), _audience(world, "c_suite")
    assert manual == lapse and manual["g_web"] == ["directive_retired"]
    assert set(manual) == {"g_org", "g_web", "g_api"}


def test_a_lapse_is_acknowledged_the_same_way(world) -> None:  # noqa: ANN001
    _set_end(world, "c_suite", EndCondition(kind="date", until="2026-11-09"))
    sweep_date_lapses("g_org", now=NOW, **_kw(world))
    assert _read_as(world, "g_web", "s_web_1") == 1
    assert _read_as(world, "g_web", "s_web_1") == 0  # a repeat read: no duplicate
    rows = world[1].list_notice_deliveries()
    assert [(r["session_id"]) for r in rows] == ["s_web_1"]


def test_lapses_per_period_are_counted(world) -> None:  # noqa: ANN001
    _set_end(world, "c_suite", EndCondition(kind="date", until="2026-11-09"))
    sweep_date_lapses("g_org", now=NOW, **_kw(world))
    retire_directive("g_org", "c_tokens", "currency", NOTICE, OWNER, **_kw(world))  # not a lapse
    stats = notices.delivery_stats(world[1], since_days=7)
    assert stats["lapses"] == 1
    assert world[1].notice_delivery_counts()["lapses"] == 1
