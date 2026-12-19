"""Slice 5a (ADR 0020 D10): the alerts BANNER. Sessions bound to the top stratum (or the scopes
in ``alert_banner_scopes``) see an ``alerts`` block FIRST in the perspective, before ``pending``;
with no open alert the key is absent and the perspective is unchanged."""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest

from strata import alerts
from tests.test_v124_s3_pending_handling import _judgment
from tests.test_v124_s3_pending_handling import mod as mod  # noqa: F401, PLC0414 — the MCP fixture
from tests.v124_s6_support import use_config


def _raise(mod, scope: str = "g_backend", trigger: str = "failures_in_row") -> dict:  # noqa: ANN001
    return alerts.raise_alert(mod._record_store, scope, trigger, {"failures": 3})


async def _read_as(mod, scope: str) -> dict:  # noqa: ANN001
    with patch.object(mod, "_AGENT_SCOPE", scope):
        return await mod.strata_read_perspective(scope)


async def test_the_top_stratum_sees_the_alerts_block_first(mod) -> None:  # noqa: ANN001
    alert = _raise(mod)
    seen = await _read_as(mod, "g_arch")  # g_arch is the only L0 scope
    assert next(iter(seen)) == "alerts"
    block = seen["alerts"]
    assert block["count"] == 1
    (item,) = block["items"]
    assert item["id"] == alert["id"] and item["scope_id"] == "g_backend"
    assert item["trigger"] == "failures_in_row" and item["count"] == 1
    assert {"first_seen", "last_seen", "text"} <= set(item)


async def test_a_lower_stratum_does_not_see_it(mod) -> None:  # noqa: ANN001
    _raise(mod)
    assert "alerts" not in await _read_as(mod, "g_backend")


async def test_alerts_come_before_pending(mod) -> None:  # noqa: ANN001
    _raise(mod)
    with patch.object(mod, "_AGENT_SCOPE", "g_arch"):
        with patch(
            "strata.scope_manager.ScopeManager.judge", return_value=_judgment("decline", "No.")
        ):
            await mod.strata_contribute(
                scope_id="g_arch", content="Something.", proposed_classification="context"
            )
        seen = await mod.strata_read_perspective("g_arch")
    assert list(seen)[:2] == ["alerts", "pending"]


async def test_with_no_open_alert_the_key_is_absent_and_nothing_else_changes(mod) -> None:  # noqa: ANN001
    before = await _read_as(mod, "g_arch")
    assert "alerts" not in before
    alert = _raise(mod)
    alerts.ack(mod._record_store, alert["id"], reason="seen")
    after = await _read_as(mod, "g_arch")
    assert "alerts" not in after

    def flat(p: dict) -> str:  # (the empty self layer stamps its own read time)
        text = json.dumps({k: v for k, v in p.items() if k != "nudge"})
        return re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+\+00:00", "T", text)

    assert flat(after) == flat(before)  # byte-identical


async def test_the_banner_scopes_are_a_setting(
    mod,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
) -> None:
    use_config(monkeypatch, tmp_path / "cfg", '[alerts]\nalert_banner_scopes = ["g_backend"]\n')
    _raise(mod)
    assert "alerts" in await _read_as(mod, "g_backend")
    assert "alerts" not in await _read_as(mod, "g_arch")


async def test_the_read_is_an_engine_event(mod, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    seen: list[object] = []
    monkeypatch.setattr(alerts, "on_engine_event", lambda rs, **_k: seen.append(rs))
    await _read_as(mod, "g_backend")
    assert seen
