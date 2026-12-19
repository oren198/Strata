"""1.24.0 slice 4: acknowledgements (ADR 0020 D9, option a) — a perspective read that delivers a
retire / supersede / restore notice writes one ``notice_deliveries`` row for the server-derived
session; the setting; the metric; the lapse announcement parity."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml
from tests.test_v120_forgetting_peripherals import _bound, _write_summary

NOTICE = "The tide table changed, so this no longer binds."
REASON = "Restored: the tide table changed back."


def _mod(tmp_path: Path):  # noqa: ANN202
    summaries = str(tmp_path / "summaries")
    mod = _load_mcp_module(_make_db(tmp_path), summaries, str(_make_fleet_yaml(tmp_path)))
    _write_summary(summaries, "g_arch")
    return mod


async def _retire(mod) -> None:  # noqa: ANN001
    with _bound(mod, "g_arch", "s_arch"):
        await mod.strata_retire("c_keep", "currency", NOTICE)


def _rows(mod) -> list[dict]:  # noqa: ANN001
    return mod._record_store.list_notice_deliveries()


async def _read(mod, session: str, scope: str = "g_backend") -> dict:  # noqa: ANN001
    with _bound(mod, scope, session):
        return await _call_read(mod)


async def _call_read(mod) -> dict:  # noqa: ANN001
    result = mod.strata_read_perspective()
    if hasattr(result, "__await__"):
        result = await result
    return result


async def test_a_read_that_delivers_a_retirement_writes_one_row(tmp_path: Path) -> None:
    mod = _mod(tmp_path)
    await _retire(mod)
    assert _rows(mod) == []
    perspective = await _read(mod, "s_b1")
    kinds = [c["kind"] for c in perspective["input_changes"]]
    assert "directive_retired" in kinds
    rows = _rows(mod)
    assert len(rows) == 1 and rows[0]["session_id"] == "s_b1"
    event = next(e for e in mod._record_store.list_change_events(scope_id="g_backend"))
    assert rows[0]["change_event_id"] == event.id


async def test_a_repeat_read_writes_no_duplicate(tmp_path: Path) -> None:
    mod = _mod(tmp_path)
    await _retire(mod)
    await _read(mod, "s_b1")
    await _read(mod, "s_b1")
    assert len(_rows(mod)) == 1


async def test_each_session_is_its_own_row_and_the_server_session_id_is_used(
    tmp_path: Path,
) -> None:
    mod = _mod(tmp_path)
    await _retire(mod)
    await _read(mod, "s_b1")
    await _read(mod, "s_b2")
    assert sorted(r["session_id"] for r in _rows(mod)) == ["s_b1", "s_b2"]
    # the tool takes no session argument: the id is the bound one, never a caller's
    import inspect

    assert "session_id" not in inspect.signature(mod.strata_read_perspective).parameters


async def test_a_read_that_delivers_nothing_writes_nothing(tmp_path: Path) -> None:
    mod = _mod(tmp_path)
    await _read(mod, "s_b1")
    assert _rows(mod) == []


async def test_the_retiring_scopes_own_session_is_a_reader_too(tmp_path: Path) -> None:
    """The self-notice of a retraction reaches the scope's own sessions: its read is acked."""
    mod = _mod(tmp_path)
    await _retire(mod)
    with _bound(mod, "g_arch", "s_arch2"):
        result = await _call_read(mod)
    assert "directive_retired" in [c["kind"] for c in result["input_changes"]]
    assert [r["session_id"] for r in _rows(mod)] == ["s_arch2"]


async def test_a_failed_write_blocks_nothing(tmp_path: Path) -> None:
    mod = _mod(tmp_path)
    await _retire(mod)
    with patch.object(
        mod._record_store, "record_notice_delivery", side_effect=RuntimeError("disk full")
    ):
        perspective = await _read(mod, "s_b1")
    assert "directive_retired" in [c["kind"] for c in perspective["input_changes"]]
    assert _rows(mod) == []


async def test_the_setting_off_writes_no_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = _mod(tmp_path)
    config = tmp_path / "config.toml"
    config.write_text("[notices]\nacknowledgements = false\n", encoding="utf-8")
    monkeypatch.setattr(mod._memory_settings, "project_config_path", lambda: config)
    await _retire(mod)
    perspective = await _read(mod, "s_b1")
    assert "directive_retired" in [c["kind"] for c in perspective["input_changes"]]
    assert _rows(mod) == []


async def test_a_restore_notice_is_acknowledged_too(tmp_path: Path) -> None:
    mod = _mod(tmp_path)
    await _retire(mod)
    await _read(mod, "s_b1")
    with _bound(mod, "g_arch", "s_arch"):
        await mod.strata_restore_directive("c_keep", REASON)
    perspective = await _read(mod, "s_b1")
    assert "directive_restored" in [c["kind"] for c in perspective["input_changes"]]
    events = {e.id: e.kind for e in mod._record_store.list_change_events(scope_id="g_backend")}
    assert sorted(events[r["change_event_id"]] for r in _rows(mod)) == [
        "directive_restored",
        "directive_retired",
    ]


async def test_the_delivery_metric_in_stats_memory(tmp_path: Path) -> None:
    from strata import notices
    from strata.metrics import format_memory_report, memory_report

    mod = _mod(tmp_path)
    await _retire(mod)  # one notice row for g_backend, one self-notice row for g_arch
    await _read(mod, "s_b1")
    stats = notices.delivery_stats(mod._record_store)
    assert (stats["notices"], stats["deliveries"], stats["sessions_reached"]) == (2, 1, 1)
    assert stats["deliveries_per_notice"] == 0.5
    report = memory_report(mod._record_store, since_days=7)
    assert report["notices"] == stats
    assert "per notice 0.5, sessions reached 1" in format_memory_report(report)
    only = memory_report(mod._record_store, since_days=7, scope_id="g_backend")["notices"]
    assert (only["notices"], only["deliveries"]) == (1, 1) and only["deliveries_per_notice"] == 1.0
