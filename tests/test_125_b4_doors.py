"""1.25 B4: the two doors name every missing ``supersedes`` id."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from strata.fleet_config import FleetConfig
from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml
from tests.test_v1_3_1_hardening import (  # noqa: F401 — the fixture, used by name
    _contribute_body,
    parent_child_client,
)


def test_http_names_each_missing_id(parent_child_client) -> None:  # noqa: ANN001, F811
    resp = parent_child_client.post("/contribute", json=_contribute_body(supersedes="c_no1,c_no2"))
    assert resp.status_code == 422
    assert resp.json()["detail"] == {"error": "supersedes_not_found", "supersedes": "c_no1, c_no2"}


async def test_mcp_names_each_missing_id(tmp_path: Path) -> None:
    fleet_path = _make_fleet_yaml(tmp_path)
    mod = _load_mcp_module(_make_db(tmp_path), str(tmp_path / "summaries"), str(fleet_path))
    with (
        patch.object(mod, "_AGENT_SCOPE", "g_backend"),
        patch.object(mod, "_AGENT_SKILL", "strata-developer"),
        patch.object(mod, "_AGENT_SESSION_ID", "sess_test"),
        patch.object(mod, "_load_fleet", return_value=FleetConfig.load(fleet_path)),
        patch("anthropic.Anthropic", return_value=MagicMock()),
        pytest.raises(Exception, match="c_no1, c_no2"),
    ):
        await mod.strata_contribute(
            scope_id="g_arch",
            content="x",
            proposed_classification="context",
            supersedes="c_no1,c_no2",
        )
