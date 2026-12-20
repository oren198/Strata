"""1.25 A2: ``strata_read_perspective(since_version=N)`` returns only what changed in the scope's
OWN layer since summary version N (``delta_layers: ["self"]``); everything else is as today. The
snapshots that make it possible live in the record DB (``summary_snapshots``), pruned to
``[memory] delta_history_versions``. A gap, an unknown N or a too-old N returns the full view with
a reason; the first read of a session is always full; the delivery is metrics only.

The equality test is written against the composed VIEWS (full(N) + delta == full(M)), not the diff
internals, so it stays valid when ADR 0021 D2 gives context lines ids."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from strata import memory_settings as ms
from strata.summary_store import Directive, ScopeSummary
from tests.test_v124_s3_pending_handling import mod as _base_mod  # noqa: F401 — MCP fixture

SCOPE = "g_backend"


@pytest.fixture
def mod(_base_mod):  # noqa: ANN001, ANN201, F811, PT004
    """The MCP module with its stores initialised the way production does (snapshots attached)."""
    _base_mod._init_stores()  # noqa: SLF001
    return _base_mod


def _directive(i: str, text: str, at: str = "2026-12-01T00:00:00Z") -> Directive:
    return Directive(id=i, content=text, source_scope_id=SCOPE, created_at=at)


def _write(mod, directives: list[Directive], context: str) -> int:  # noqa: ANN001
    base = ScopeSummary(
        scope_id=SCOPE, directives=directives, context=context, updated_at="2026-12-20T00:00:00Z"
    )
    return mod._summary_store.write(SCOPE, base).version  # noqa: SLF001


def _self(view: dict) -> dict:
    return next(layer for layer in view["layers"] if layer["relation"] == "self")


def _apply(full_n: dict, delta: dict) -> dict:
    """Rebuild the self summary of version M from the full view at N and the delta."""
    base = _self(full_n)["summary"]
    change = _self(delta)["summary_delta"]
    retired = set(change["directives_retired"])
    changed = {d["id"]: d for d in change["directives_changed"]}
    directives = [changed.get(d["id"], d) for d in base["directives"] if d["id"] not in retired]
    directives += change["directives_added"]
    removed = list(change["context_removed"])
    lines = []
    for line in base["context"].splitlines():
        if line in removed:
            removed.remove(line)
        else:
            lines.append(line)
    lines += change["context_added"]
    return {"directives": directives, "context": "\n".join(lines)}


def _comparable(summary: dict) -> tuple[list, list]:
    return (
        sorted((d["id"], d["content"]) for d in summary["directives"]),
        sorted(summary["context"].splitlines()),
    )


async def _full(mod, **kw) -> dict:  # noqa: ANN001
    return await mod.strata_read_perspective(SCOPE, **kw)


async def test_delta_is_full_m_minus_full_n_across_several_versions(mod) -> None:  # noqa: ANN001
    r1, r2 = _directive("c_1", "Use tabs."), _directive("c_2", "Deploy on Fridays.")
    v1 = _write(mod, [r1], "Line A\nLine B")
    full_n = await _full(mod)
    assert _self(full_n)["summary"]["version"] == v1
    _write(mod, [r1, r2], "Line A\nLine B\nLine C")  # added a rule and a line
    _write(mod, [r1.model_copy(update={"content": "Use spaces."})], "Line A\nLine C")  # changed
    v4 = _write(mod, [r1.model_copy(update={"content": "Use spaces."})], "Line A\nLine C\nLine D")
    full_m = await _full(mod)
    delta = await _full(mod, since_version=v1)
    assert delta["delta"] is True and delta["delta_layers"] == ["self"]
    assert (delta["base_version"], delta["version"]) == (v1, v4)
    assert _comparable(_apply(full_n, delta)) == _comparable(_self(full_m)["summary"])


async def test_the_delta_carries_only_what_changed(mod) -> None:  # noqa: ANN001
    r1, r2 = _directive("c_1", "Use tabs."), _directive("c_2", "Deploy on Fridays.")
    v1 = _write(mod, [r1, r2], "Line A\nLine B")
    await _full(mod)
    _write(mod, [r1], "Line A\nLine B\nLine C")  # r2 retired, one line added
    change = _self(await _full(mod, since_version=v1))["summary_delta"]
    assert change["directives_retired"] == ["c_2"]
    assert change["directives_added"] == [] and change["directives_changed"] == []
    assert change["context_added"] == ["Line C"] and change["context_removed"] == []
    assert "summary" not in _self(await _full(mod, since_version=v1))


async def test_other_layers_come_back_in_full_as_today(mod) -> None:  # noqa: ANN001
    v1 = _write(mod, [_directive("c_1", "Use tabs.")], "Line A")
    full = await _full(mod)
    _write(mod, [_directive("c_1", "Use tabs.")], "Line A\nLine B")
    delta = await _full(mod, since_version=v1)
    others = lambda v: [layer for layer in v["layers"] if layer["relation"] != "self"]  # noqa: E731
    assert others(delta) == others(full)
    assert [layer["relation"] for layer in delta["layers"]] == [
        layer["relation"] for layer in full["layers"]
    ]


@pytest.mark.parametrize("n", [999, 0, -3])
async def test_an_unknown_or_future_n_falls_back_to_the_full_view(mod, n: int) -> None:  # noqa: ANN001
    _write(mod, [_directive("c_1", "Use tabs.")], "Line A")
    await _full(mod)
    view = await _full(mod, since_version=n)
    assert view["delta"] is False and view["delta_reason"]
    assert "summary" in _self(view) and "summary_delta" not in _self(view)


async def test_a_too_old_n_falls_back_to_the_full_view(mod, tmp_path: Path) -> None:  # noqa: ANN001
    cfg = tmp_path / ".strata" / "config.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("[memory]\ndelta_history_versions = 2\n", encoding="utf-8")
    ms_cfg = mod._memory_settings  # noqa: SLF001
    from unittest.mock import patch  # noqa: PLC0415

    with patch.object(ms_cfg, "project_config_path", return_value=cfg):
        v1 = _write(mod, [_directive("c_1", "Use tabs.")], "Line A")
        await _full(mod)
        for n in range(4):
            _write(mod, [_directive("c_1", "Use tabs.")], f"Line A\nLine {n}")
        view = await _full(mod, since_version=v1)
        assert view["delta"] is False and "too old" in view["delta_reason"]
        kept = [
            r[0]
            for r in mod._record_store._conn.execute(  # noqa: SLF001
                "SELECT version FROM summary_snapshots WHERE scope_id = ? ORDER BY version",
                (SCOPE,),
            )
        ]
        assert len(kept) == 2 and kept == sorted(kept) and v1 not in kept


async def test_no_argument_is_the_full_view_and_unchanged(mod) -> None:  # noqa: ANN001
    _write(mod, [_directive("c_1", "Use tabs.")], "Line A")
    view = await _full(mod)
    assert "delta" not in view and "summary" in _self(view)


async def test_the_first_read_of_a_session_is_full_even_with_since_version(mod) -> None:  # noqa: ANN001
    v1 = _write(mod, [_directive("c_1", "Use tabs.")], "Line A")
    _write(mod, [_directive("c_1", "Use tabs.")], "Line A\nLine B")
    first = await _full(mod, since_version=v1)  # nothing read yet in this session
    assert first["delta"] is False and "session" in first["delta_reason"]
    assert "summary" in _self(first)
    second = await _full(mod, since_version=v1)  # now the session holds a full view
    assert second["delta"] is True


async def test_delivery_is_counted_for_metrics_and_never_decides_what_is_sent(mod) -> None:  # noqa: ANN001
    v1 = _write(mod, [_directive("c_1", "Use tabs.")], "Line A")
    await _full(mod)
    _write(mod, [_directive("c_1", "Use tabs.")], "Line A\nLine B")
    served = await _full(mod, since_version=v1)
    assert served["delta"] is True
    rows = mod._record_store._conn.execute(  # noqa: SLF001
        "SELECT detail FROM metrics_events WHERE kind = 'delta_read_served'"
    ).fetchall()
    assert len(rows) == 1
    mod._record_store._conn.execute("DELETE FROM notice_deliveries")  # noqa: SLF001
    again = await _full(mod, since_version=v1)
    assert again["delta"] is True  # no delivery record was consulted


def test_the_snapshot_is_written_with_the_summary_write(mod) -> None:  # noqa: ANN001
    v1 = _write(mod, [_directive("c_1", "Use tabs.")], "Line A")
    (row,) = mod._record_store._conn.execute(  # noqa: SLF001
        "SELECT version, rendered FROM summary_snapshots WHERE scope_id = ?", (SCOPE,)
    ).fetchall()
    assert row[0] == v1 and "Line A" in row[1] and "[c_1]" in row[1]


def test_delta_history_versions_default_and_invalid_falls_back(tmp_path: Path) -> None:
    spec = ms.DELTA_HISTORY_VERSIONS
    assert (spec.name, spec.section, spec.default, spec.minimum) == (
        "delta_history_versions",
        "memory",
        20,
        1,
    )
    assert ms.read(None, spec) == 20
    for bad in ("0", "-5", '"many"', "2.5"):
        cfg = tmp_path / f"c{bad}.toml"
        cfg.write_text(f"[memory]\ndelta_history_versions = {bad}\n", encoding="utf-8")
        assert ms.read(cfg, spec) == 20, bad
    good: Any = tmp_path / "ok.toml"
    good.write_text("[memory]\ndelta_history_versions = 3\n", encoding="utf-8")
    assert ms.read(good, spec) == 3


def test_memory_report_loads_the_fleet_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The caller's loaded fleet is forwarded; fleet.yaml is not read a second time."""
    from strata import health  # noqa: PLC0415
    from strata.fleet_config import FleetConfig  # noqa: PLC0415
    from strata.metrics import memory_report  # noqa: PLC0415
    from strata.migrator import run_migrations  # noqa: PLC0415
    from strata.record_store import RecordStore  # noqa: PLC0415
    from tests.test_mcp_server import _make_fleet_yaml  # noqa: PLC0415

    db = str(tmp_path / "r.db")
    run_migrations(db)
    fleet_yaml = _make_fleet_yaml(tmp_path)
    loads: list[str] = []
    real = FleetConfig.load
    monkeypatch.setattr(
        FleetConfig, "load", classmethod(lambda cls, p: (loads.append(str(p)), real(p))[1])
    )
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(fleet_yaml))
    health_fleet = real(fleet_yaml)
    with RecordStore(db) as store:
        memory_report(store, since_days=7, fleet=health_fleet)
    assert loads == []
    assert health.fleet_scope_ids(health_fleet)


async def test_a_console_path_write_keeps_a_snapshot_so_a_delta_is_right_or_falls_back(mod) -> None:  # noqa: ANN001
    """The Console's per-request SummaryStore (no record store at hand) also snapshots: a version
    it wrote can be the base of a delta. Served correctly or a fallback with a reason."""
    from types import SimpleNamespace  # noqa: PLC0415

    from strata.app import get_summary_store  # noqa: PLC0415

    r1 = _directive("c_1", "Use tabs.")
    _write(mod, [r1], "Line A")
    paths = SimpleNamespace(
        summaries_dir=str(mod._summary_store.summaries_dir),  # noqa: SLF001
        db_path=mod._db_path,  # noqa: SLF001
    )
    v2 = (
        get_summary_store(paths)
        .write(
            SCOPE,
            ScopeSummary(
                scope_id=SCOPE,
                directives=[r1],
                context="Line A\nLine B",
                updated_at="2026-12-21T00:00:00Z",
            ),
        )
        .version
    )
    full_n = await _full(mod)  # version v2, written by the Console path
    assert _self(full_n)["summary"]["version"] == v2
    _write(mod, [r1, _directive("c_2", "Deploy on Fridays.")], "Line A\nLine B\nLine C")
    served = await _full(mod, since_version=v2)
    if served["delta"]:
        assert _comparable(_apply(full_n, served)) == _comparable(
            _self(await _full(mod))["summary"]
        )
    else:
        assert served["delta_reason"]
    assert served["delta"] is True  # the Console write snapshots, so this is served, not a fallback


def test_a_read_time_conflict_annotation_does_not_make_an_unchanged_directive_changed(
    tmp_path: Path,
) -> None:
    """ADR 0014 D8 puts ``annotation`` on an own directive with an open conflict, at read time.
    The stored directive is the same at N and M, so ``directives_changed`` stays empty, and the
    LIVE annotation text rides in ``annotations`` (an agent always gets the current conflict)."""
    from strata.perspective import delta_view  # noqa: PLC0415
    from strata.summary_store import _render_summary  # noqa: PLC0415
    from tests.test_d8_structure_core import _LINE, _compose  # noqa: PLC0415

    full = _compose(tmp_path)
    own = next(layer for layer in full["layers"] if layer["relation"] == "self")
    assert own["summary"]["directives"][0].get("annotation") == _LINE  # the premise
    stored = ScopeSummary.model_validate(
        {
            **own["summary"],
            "version": 4,
            "directives": [
                {k: v for k, v in d.items() if k != "annotation"}
                for d in own["summary"]["directives"]
            ],
        }
    )
    own["summary"]["version"] = 5
    view = delta_view(
        full,
        scope_id="g_child",
        since_version=4,
        snapshot=lambda _scope, _version: _render_summary(stored),
    )
    assert view["delta"] is True
    change = next(layer for layer in view["layers"] if layer["relation"] == "self")["summary_delta"]
    assert change["directives_changed"] == []
    assert change["annotations"] == {"c_own": _LINE}
