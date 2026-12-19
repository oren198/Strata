"""1.24.0 slice 4: restore a retired directive (ADR 0020 D9) — core, authority, conflict, audience,
the operator's CLI door and the MCP tool's shape."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from strata import forgetting
from strata.forgetting import (
    RestoreNotAuthority,
    RestoreRefused,
    restore_directive,
    retire_directive,
)
from strata.record_store import ContributorRef
from tests import test_v18_243_publication_exception as t243
from tests.test_v120_forgetting_core import NOTICE, OWNER, _kw, _org_ids

world = t243.world

REASON = "The retirement was a mistake; the rule still binds."


def _retire(world, directive_id: str = "c_suite"):  # noqa: ANN001, ANN202
    return retire_directive("g_org", directive_id, "currency", NOTICE, OWNER, **_kw(world))


def _restore(world, actor=OWNER, directive_id: str = "c_suite"):  # noqa: ANN001, ANN202
    return restore_directive(directive_id, REASON, actor, **_kw(world))


def _session(scope_id: str, session_id: str = "s_x") -> ContributorRef:
    return ContributorRef(scope_id=scope_id, skill=None, session_id=session_id, ts="t")


def _kinds_for(world, kind: str) -> dict[str, int]:  # noqa: ANN001
    store = world[1]
    out: dict[str, int] = {}
    for scope in ("g_org", "g_web", "g_api"):
        n = len([e for e in store.list_change_events(scope_id=scope) if e.kind == kind])
        if n:
            out[scope] = n
    return out


def test_the_authority_restores_the_same_id_and_bytes(world) -> None:  # noqa: ANN001
    before = world[2].read("g_org").directives[0]
    assert before.id == "c_suite"
    _retire(world)
    assert "c_suite" not in _org_ids(world)
    done = _restore(world)
    assert done.directive_id == "c_suite"
    restored = next(d for d in world[2].read("g_org").directives if d.id == "c_suite")
    assert restored.model_dump() == before.model_dump()  # same id, same bytes, same created_at


def test_the_restore_is_recorded_as_an_act_on_the_retirement(world) -> None:  # noqa: ANN001
    retirement = _retire(world)
    assert world[1].restoration_of(retirement.id) is None
    _restore(world)
    restored_at, restored_by = world[1].restoration_of(retirement.id)
    assert restored_at and restored_by == "session:s_org"
    events = [r for r in world[1].list_metric_events(kind="directive_restored", scope_id="g_org")]
    assert events and events[0]["detail"]["directive_id"] == "c_suite"


def test_the_restore_notice_reaches_the_audience_of_the_retirement(world) -> None:  # noqa: ANN001
    _retire(world)
    retired = _kinds_for(world, "directive_retired")
    _restore(world)
    restored = _kinds_for(world, "directive_restored")
    assert retired and restored
    assert set(restored) == set(retired)
    assert {"g_web", "g_api"} <= set(restored)


@pytest.mark.parametrize("scope_id", ["g_web", "g_api", "g_other"])
def test_a_non_authority_is_refused_and_nothing_is_written(world, scope_id: str) -> None:  # noqa: ANN001
    # g_web and g_api are CHILDREN of the issuing scope; g_other is not in the fleet at all.
    _retire(world)
    with pytest.raises(RestoreNotAuthority):
        _restore(world, actor=_session(scope_id))
    assert "c_suite" not in _org_ids(world)
    assert _kinds_for(world, "directive_restored") == {}
    assert world[1].list_metric_events(kind="directive_restored", scope_id="g_org") == []


def test_a_parent_scope_is_refused(world) -> None:  # noqa: ANN001
    """A directive issued by a CHILD scope cannot be restored by its parent."""
    from strata.summary_store import Directive

    summaries = world[2]
    web = summaries.read("g_web")
    summaries.write(
        "g_web",
        web.model_copy(
            update={
                "directives": [
                    *web.directives,
                    Directive(
                        id="c_web_x",
                        content="Web deploys happen on weekdays only.",
                        source_scope_id="g_web",
                        created_at="2026-10-01T00:00:00+00:00",
                    ),
                ]
            }
        ),
    )
    web_actor = _session("g_web", "s_web")
    retire_directive("g_web", "c_web_x", "currency", NOTICE, web_actor, **_kw(world))
    with pytest.raises(RestoreNotAuthority):
        restore_directive("c_web_x", REASON, OWNER, **_kw(world))  # the parent, g_org
    assert "c_web_x" not in [d.id for d in summaries.read("g_web").directives]
    restore_directive("c_web_x", REASON, web_actor, **_kw(world))
    assert "c_web_x" in [d.id for d in summaries.read("g_web").directives]


def test_the_engine_actor_is_refused(world) -> None:  # noqa: ANN001
    _retire(world)
    with pytest.raises(RestoreNotAuthority):
        _restore(world, actor=_session("g_org", forgetting.ENGINE_ACTOR))
    assert "c_suite" not in _org_ids(world)


def test_an_unknown_id_is_refused(world) -> None:  # noqa: ANN001
    with pytest.raises(RestoreRefused, match="nothing to restore"):
        _restore(world, directive_id="c_nope")


def test_a_directive_that_was_never_retired_is_refused(world) -> None:  # noqa: ANN001
    with pytest.raises(RestoreRefused):
        _restore(world, directive_id="c_tokens")
    assert "c_tokens" in _org_ids(world)


def test_a_restore_twice_is_refused(world) -> None:  # noqa: ANN001
    _retire(world)
    _restore(world)
    with pytest.raises(RestoreRefused):
        _restore(world)
    assert _org_ids(world).count("c_suite") == 1


def _contribute(store, scope_id: str, content: str, supersedes: str | None = None):  # noqa: ANN001, ANN202
    return store.append_contribution(
        scope_id=scope_id,
        content=content,
        proposed_classification="directive",
        subject=None,
        supersedes=supersedes,
        contributor=_session(scope_id, "s_org"),
    )


def test_a_superseded_directive_points_at_its_superseder(world) -> None:  # noqa: ANN001
    old = _contribute(world[1], "g_org", "The older token rule.")
    newer = _contribute(world[1], "g_org", "The newer token rule.", supersedes=old.id)
    with pytest.raises(RestoreRefused, match=newer.id) as raised:
        _restore(world, directive_id=old.id)
    assert "superseder" in str(raised.value)


def test_an_inherited_conflict_refuses_and_writes_nothing(world) -> None:  # noqa: ANN001
    """The retired directive now contradicts a rule inherited from above: it is not restored."""
    from strata.summary_store import Directive

    fleet, store, summaries = world
    web = summaries.read("g_web")
    summaries.write(
        "g_web",
        web.model_copy(
            update={
                "directives": [
                    *web.directives,
                    Directive(
                        id="c_web_tokens",
                        content="Access tokens expire after at most 60 minutes.",
                        source_scope_id="g_web",
                        created_at="2026-10-01T00:00:00+00:00",
                    ),
                ]
            }
        ),
    )
    web_actor = _session("g_web", "s_web")
    retire_directive("g_web", "c_web_tokens", "currency", NOTICE, web_actor, **_kw(world))
    before = [d.id for d in summaries.read("g_web").directives]
    with pytest.raises(RestoreRefused, match="[Rr]estore refused"):
        restore_directive("c_web_tokens", REASON, web_actor, **_kw(world))
    assert [d.id for d in summaries.read("g_web").directives] == before
    assert _kinds_for(world, "directive_restored") == {}
    assert store.restoration_of(store.retirement_for_directive("c_web_tokens").id) is None


def test_a_reason_is_required(world) -> None:  # noqa: ANN001
    _retire(world)
    with pytest.raises(ValueError, match="reason"):
        restore_directive("c_suite", "  ", OWNER, **_kw(world))
    assert "c_suite" not in _org_ids(world)


def test_a_retirement_before_the_snapshot_is_rebuilt_from_its_contribution(world) -> None:  # noqa: ANN001
    """A row with no stored directive (written before 1.24.0) falls back to the contribution."""
    fleet, store, summaries = world
    contribution = _contribute(store, "g_org", "Old rule from the log.")
    from strata.summary_store import Directive

    summary = summaries.read("g_org")
    summaries.write(
        "g_org",
        summary.model_copy(
            update={
                "directives": [
                    *summary.directives,
                    Directive(
                        id=contribution.id,
                        content="Old rule from the log.",
                        source_scope_id="g_org",
                        created_at="2026-10-01T00:00:00+00:00",
                    ),
                ]
            }
        ),
    )
    retire_directive("g_org", contribution.id, "currency", NOTICE, OWNER, **_kw(world))
    store._conn.execute("UPDATE retirements SET directive_json = NULL")  # noqa: SLF001
    done = restore_directive(contribution.id, REASON, OWNER, **_kw(world))
    assert done.directive_id == contribution.id
    assert contribution.id in _org_ids(world)


# -- the operator's door ----------------------------------------------------------------------


def test_the_operator_restores_in_person(world) -> None:  # noqa: ANN001
    from strata.operator import operator_restore_directive

    _retire(world)
    done = operator_restore_directive("g_org", "c_suite", REASON, **_kw(world))
    assert done.directive_id == "c_suite"
    assert "c_suite" in _org_ids(world)
    assert world[1].restoration_of(done.retirement_id)[1] == "operator"
    assert {"g_web", "g_api"} <= set(_kinds_for(world, "directive_restored"))


def test_the_operator_cli_twin_restores_and_a_refusal_writes_nothing(
    world, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:  # noqa: ANN001
    import argparse

    from strata import __main__ as cli

    fleet, store, summaries = world

    class _Stores:
        fleet_config = fleet
        record_store = store
        summary_store = summaries

        def __enter__(self):  # noqa: ANN204
            return self

        def __exit__(self, *exc):  # noqa: ANN002, ANN204
            return False

    import strata.stores as stores_module

    monkeypatch.setattr(stores_module, "open_embedded_stores", lambda: _Stores())
    _retire(world)
    args = argparse.Namespace(scope_id="g_org", directive_id="c_suite", reason=REASON)
    assert cli.cmd_operator_restore_directive(args) == 0
    assert "c_suite" in _org_ids(world)
    assert "Restored directive c_suite" in capsys.readouterr().out
    # not retired any more: a second restore is refused, the summary unchanged
    assert cli.cmd_operator_restore_directive(args) == 1
    assert _org_ids(world).count("c_suite") == 1
    parser_text = inspect.getsource(cli)
    assert '"restore-directive"' in parser_text


# -- the MCP tool ----------------------------------------------------------------------------


async def test_the_tool_takes_no_scope_or_actor_and_carries_the_read_signal(tmp_path: Path) -> None:
    from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml

    mod = _load_mcp_module(
        _make_db(tmp_path), str(tmp_path / "summaries"), str(_make_fleet_yaml(tmp_path))
    )
    params = inspect.signature(mod.strata_restore_directive).parameters
    assert list(params) == ["directive_id", "reason"]
    assert "scope_id" not in params and "actor" not in params
    with pytest.raises(TypeError):
        await mod.strata_restore_directive("c_keep", "why", scope_id="g_other")
    tool = mod.mcp._tool_manager._tools["strata_restore_directive"]
    schema = tool.parameters if isinstance(tool.parameters, dict) else tool.parameters.model_dump()
    assert "scope_id" not in (schema.get("properties") or {})
    assert "actor" not in (schema.get("properties") or {})
    source = Path(mod.__file__).read_text(encoding="utf-8")
    block = source[source.index("async def strata_restore_directive") - 80 :]
    assert "@_with_read_signal" in block.split("async def strata_restore_directive")[0]


async def test_an_unbound_session_gets_the_not_bound_error(tmp_path: Path) -> None:
    from unittest.mock import patch

    from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml

    mod = _load_mcp_module(
        _make_db(tmp_path), str(tmp_path / "summaries"), str(_make_fleet_yaml(tmp_path))
    )
    with (
        patch.object(mod, "_UNRESOLVED", True),
        patch.object(mod, "_STARTUP_ERRORS_BINDING", ["this session is not bound"]),
        pytest.raises(RuntimeError, match="not bound"),
    ):
        await mod.strata_restore_directive("c_keep", REASON)


async def test_the_tool_restores_for_the_bound_scope_and_refuses_another(tmp_path: Path) -> None:
    from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml
    from tests.test_v120_forgetting_peripherals import _bound, _write_summary

    summaries = str(tmp_path / "summaries")
    mod = _load_mcp_module(_make_db(tmp_path), summaries, str(_make_fleet_yaml(tmp_path)))
    _write_summary(summaries, "g_arch")
    with _bound(mod, "g_arch"):
        await mod.strata_retire("c_keep", "currency", NOTICE)
        assert mod._summary_store.read("g_arch").directives == []
    with _bound(mod, "g_backend"), pytest.raises(RuntimeError, match="RestoreNotAuthority"):
        await mod.strata_restore_directive("c_keep", REASON)
    assert mod._summary_store.read("g_arch").directives == []
    with _bound(mod, "g_arch"):
        result = await mod.strata_restore_directive("c_keep", REASON)
    assert result["restored"] is True and result["directive_id"] == "c_keep"
    assert [d.id for d in mod._summary_store.read("g_arch").directives] == ["c_keep"]
