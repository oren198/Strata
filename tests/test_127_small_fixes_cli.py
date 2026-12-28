"""1.27 (#334, part a): small faults found while releasing and using 1.26.0."""

from __future__ import annotations

from pathlib import Path

import pytest

import strata
from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml

# ---------------------------------------------------------------------------
# The MCP server's version
# ---------------------------------------------------------------------------


async def test_the_initialize_answer_names_stratas_version(tmp_path: Path) -> None:
    import anyio
    from mcp import ClientSession
    from mcp.shared.memory import create_client_server_memory_streams

    (tmp_path / "summaries").mkdir()
    mod = _load_mcp_module(
        _make_db(tmp_path), str(tmp_path / "summaries"), str(_make_fleet_yaml(tmp_path))
    )
    server = mod.mcp._mcp_server
    async with (
        create_client_server_memory_streams() as (client, served),
        anyio.create_task_group() as tasks,
    ):
        tasks.start_soon(server.run, *served, server.create_initialization_options())
        async with ClientSession(*client) as session:
            answer = await session.initialize()
        tasks.cancel_scope.cancel()

    assert answer.serverInfo.name == "strata"
    assert answer.serverInfo.version == strata.__version__
