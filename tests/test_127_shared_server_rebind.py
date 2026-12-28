"""#301: where several sessions share one server (OpenCode runs one per folder), a
session the binding changed under is stopped until it confirms (real strata-mcp
over stdio)."""

from __future__ import annotations

import asyncio
import importlib
import os
import sqlite3
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import yaml
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

from strata import binding_persist as bp
from strata.migrator import run_migrations

_SRC = Path(__file__).resolve().parents[1] / "src"
_LAUNCHER = (
    "import subprocess, sys; sys.exit(subprocess.call([sys.executable, '-m', 'strata.mcp.server']))"
)
A = {"ai.opencode/sessionID": "ses_A"}
B = {"ai.opencode/sessionID": "ses_B"}
STOP = "STOP: the scope changed from 'g_a' to 'g_b'. Nothing was read or written"


def _params(root: Path, session_id: str = "", scope: str = "g_a") -> StdioServerParameters:
    strata_dir = root / ".strata"
    (strata_dir / "summaries").mkdir(parents=True)
    (strata_dir / "config.toml").write_text(
        'db = ".strata/strata.db"\n'
        'fleet_yaml = ".strata/fleet.yaml"\n'
        'summaries_dir = ".strata/summaries"\n',
        encoding="utf-8",
    )
    (strata_dir / "fleet.yaml").write_text(
        yaml.dump(
            {
                "strata": [{"id": "L0", "name": "root", "ordinal": 0}],
                "scopes": [
                    {"id": "g_a", "name": "A", "stratum_id": "L0"},
                    {"id": "g_b", "name": "B", "stratum_id": "L0"},
                ],
                "edges": [],
            }
        ),
        encoding="utf-8",
    )
    run_migrations(str(strata_dir / "strata.db"))
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(_SRC),
        "HOME": str(root),
        "STRATA_AGENT_SCOPE": scope,
        "STRATA_AGENT_SESSION_ID": session_id,
    }
    return StdioServerParameters(
        command=sys.executable, args=["-c", _LAUNCHER], env=env, cwd=str(root)
    )


@asynccontextmanager
async def _server(params: StdioServerParameters, client: str = "opencode"):
    """One server; yields ``call(tool, meta, **arguments) -> (refused, text)``."""
    async with (
        stdio_client(params) as (read, write),
        ClientSession(
            read, write, client_info=types.Implementation(name=client, version="2.6.7")
        ) as session,
    ):
        await session.initialize()

        async def call(tool: str, meta: dict | None, **arguments):
            done = await session.call_tool(tool, arguments, meta=meta)
            return bool(done.isError), done.content[0].text  # type: ignore[union-attr]

        yield call


async def _rebind(call, meta: dict | None, scope: str = "g_b") -> None:
    refused, text = await call("strata_bind", meta, scope_id=scope)
    assert not refused and "switch_pending" in text
    refused, text = await call("strata_bind", meta, scope_id=scope, confirm=True)
    assert not refused and "Switched from" in text


def _store(root: Path) -> list[str]:
    """Every row of the record store, and every summary file."""
    with sqlite3.connect(root / ".strata" / "strata.db") as db:
        rows = list(db.iterdump())
    files = sorted((root / ".strata" / "summaries").rglob("*"))
    return rows + [f"{f}:{f.read_bytes()!r}" for f in files if f.is_file()]


_WRITES = [
    (
        "strata_contribute",
        {
            "scope_id": "g_b",
            "content": "tea is at four",
            "proposed_classification": "context",
        },
    ),
    ("strata_publish", {"content": "tea is at four", "kind": "context", "anchors": ["x"]}),
    ("strata_session_closeout", {"reason": "nothing"}),
]


@pytest.mark.parametrize("client", ["opencode", "another-shared-server-app"])
def test_sessions_sharing_a_server_are_stopped_after_a_rebind_until_they_confirm(
    tmp_path: Path, client: str
) -> None:
    async def run() -> None:
        async with _server(_params(tmp_path), client) as call:
            assert not (await call("strata_read_perspective", B))[0]
            await _rebind(call, A)
            before = _store(tmp_path)

            refused, text = await call("strata_read_perspective", B)
            assert refused and STOP in text
            for tool, arguments in _WRITES:
                refused, text = await call(tool, B, **arguments)
                assert refused and STOP in text, (tool, text)
            refused, text = await call("strata_list_scopes", B)
            assert refused and STOP in text
            assert _store(tmp_path) == before
            for state in (tmp_path / ".strata" / "sessions").glob("*.json"):
                assert '"declines": 0' in state.read_text(encoding="utf-8")

            # the session that rebound is not stopped
            assert not (await call("strata_read_perspective", A))[0]

            # an unconfirmed switch is no confirmation
            assert "switch_pending" in (await call("strata_bind", B, scope_id="g_a"))[1]
            assert (await call("strata_read_perspective", B))[0]

            refused, text = await call("strata_bind", B, scope_id="g_b")
            assert not refused, text
            assert not (await call("strata_read_perspective", B))[0]
            assert not (await call("strata_session_closeout", B, reason="nothing"))[0]
            # confirming changed no binding: nobody else is stopped by it
            assert not (await call("strata_read_perspective", A))[0]

    asyncio.run(run())


def test_a_call_with_no_session_id_is_stopped_the_same_way(tmp_path: Path) -> None:
    async def run() -> None:
        async with _server(_params(tmp_path)) as call:
            await _rebind(call, A)
            before = _store(tmp_path)
            for meta in (None, {"ai.opencode/sessionID": "../x"}, None):
                refused, text = await call("strata_read_perspective", meta)
                assert refused and STOP in text and "named no session id" in text
                refused, text = await call(
                    "strata_contribute",
                    meta,
                    scope_id="g_b",
                    content="x",
                    proposed_classification="context",
                )
                assert refused and STOP in text
            assert _store(tmp_path) == before

            assert not (await call("strata_bind", None, scope_id="g_b"))[0]
            assert not (await call("strata_read_perspective", None))[0]

    asyncio.run(run())


def test_a_rebind_with_no_session_id_clears_nobody(tmp_path: Path) -> None:
    async def run() -> None:
        async with _server(_params(tmp_path)) as call:
            await _rebind(call, None)
            assert (await call("strata_read_perspective", A))[0]
            assert (await call("strata_read_perspective", None))[0]

    asyncio.run(run())


def test_a_session_that_binds_itself_is_cleared_and_stops_the_others(tmp_path: Path) -> None:
    async def run() -> None:
        async with _server(_params(tmp_path)) as call:
            await _rebind(call, A)
            await _rebind(call, B, "g_a")
            assert not (await call("strata_read_perspective", B))[0]
            refused, text = await call("strata_read_perspective", A)
            assert refused and "from 'g_b' to 'g_a'" in text

    asyncio.run(run())


def test_without_a_change_of_binding_no_session_is_stopped(tmp_path: Path) -> None:
    async def run() -> None:
        async with _server(_params(tmp_path)) as call:
            assert not (await call("strata_bind", A, scope_id="g_a"))[0]
            assert "switch_pending" in (await call("strata_bind", A, scope_id="g_b"))[1]
            for meta in (B, None):
                assert not (await call("strata_read_perspective", meta))[0]

    asyncio.run(run())


def test_one_explicit_session_id_still_tells_the_sessions_apart(tmp_path: Path) -> None:
    """``strata launch`` sets the id; its one server still serves several sessions."""

    async def run() -> None:
        async with _server(_params(tmp_path, "launch-1")) as call:
            await _rebind(call, A)
            assert not (await call("strata_read_perspective", A))[0]
            refused, text = await call("strata_read_perspective", B)
            assert refused and STOP in text

    asyncio.run(run())


FIRST = "STOP: the scope changed from none to 'g_b'. Nothing was read or written"
C = {"ai.opencode/sessionID": "ses_C"}


def test_a_first_bind_by_one_session_stops_the_other_until_it_confirms(tmp_path: Path) -> None:
    async def run() -> None:
        async with _server(_params(tmp_path, scope="")) as call:
            refused, text = await call("strata_read_perspective", B)
            assert refused and "STOP: the scope changed" not in text  # unbound

            assert not (await call("strata_bind", A, scope_id="g_b"))[0]
            before = _store(tmp_path)
            for _ in range(2):
                refused, text = await call("strata_read_perspective", B)
                assert refused and FIRST in text
                refused, text = await call(
                    "strata_contribute",
                    B,
                    scope_id="g_b",
                    content="x",
                    proposed_classification="context",
                )
                assert refused and FIRST in text
            assert _store(tmp_path) == before
            assert not (await call("strata_read_perspective", A))[0]

            assert not (await call("strata_bind", B, scope_id="g_b"))[0]
            assert not (await call("strata_read_perspective", B))[0]
            assert not (await call("strata_read_perspective", A))[0]

    asyncio.run(run())


def test_a_session_first_seen_after_a_bind_is_told_once(tmp_path: Path) -> None:
    async def run() -> None:
        async with _server(_params(tmp_path, scope="")) as call:
            assert not (await call("strata_bind", A, scope_id="g_b"))[0]
            before = _store(tmp_path)
            refused, text = await call("strata_session_closeout", C, reason="nothing")
            assert refused and FIRST in text and "Repeat the call" in text
            assert _store(tmp_path) == before
            assert not (await call("strata_session_closeout", C, reason="nothing"))[0]

            # now it is a session that was there: the next switch needs its confirmation
            await _rebind(call, A, "g_a")
            for _ in range(2):
                assert (await call("strata_read_perspective", C))[0]

    asyncio.run(run())


def test_a_binding_from_the_launch_config_stops_nobody(tmp_path: Path) -> None:
    async def run() -> None:
        async with _server(_params(tmp_path)) as call:
            assert not (await call("strata_read_perspective", A))[0]
            assert not (await call("strata_bind", A, scope_id="g_a"))[0]
            for meta in (B, C, None):
                assert not (await call("strata_read_perspective", meta))[0]

    asyncio.run(run())


def test_a_first_bind_on_a_server_no_call_names_a_session_on_stops_nobody(tmp_path: Path) -> None:
    async def run() -> None:
        async with _server(_params(tmp_path, scope=""), "claude-code") as call:
            assert not (await call("strata_bind", None, scope_id="g_b"))[0]
            assert not (await call("strata_read_perspective", None))[0]

    asyncio.run(run())


@pytest.mark.parametrize("client", ["claude-code", "codex-mcp-client"])
def test_a_server_no_call_names_a_session_on_stops_nobody(tmp_path: Path, client: str) -> None:
    """One server per session: the session rebinds and goes straight on."""

    async def run() -> None:
        async with _server(_params(tmp_path), client) as call:
            await _rebind(call, None)
            assert not (await call("strata_read_perspective", None))[0]
            assert not (await call("strata_session_closeout", None, reason="nothing"))[0]

    asyncio.run(run())


@pytest.mark.parametrize(("before", "named"), [("g_a", "'g_a'"), (None, "none")])
def test_a_reconnect_keeps_the_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before: str | None, named: str
) -> None:
    server = importlib.import_module("strata.mcp.server")
    bp.write_binding(tmp_path, "sess_auto_1", "1:2", "g_b", None, rebound_from=(before, None))
    for name, value in {
        "_sessions_dir": str(tmp_path),
        "_AGENT_SESSION_ID": "sess_auto_1",
        "_HARNESS_TOKEN": "1:2",
        "_HARNESS": "opencode",
        "_AGENT_SCOPE": "g_a",
        "_AGENT_SKILL": None,
        "_UNRESOLVED": False,
        "_STARTUP_ERRORS_CONFIG": [],
        "_STARTUP_ERRORS_BINDING": [],
        "_RESTORED_NOTICE": "",
        "_RESTORED_SCOPE": "",
        "_REBINDS": [],
        "_REBINDS_CONFIRMED": {},
        "_REBINDS_RESTORED": 0,
        "_SESSIONS_SEEN": set(),
        "_SESSIONS_NAMED": False,
    }.items():
        monkeypatch.setattr(server, name, value)
    monkeypatch.setattr(server, "_resolve_bind", lambda fleet, scope, skill: (skill, []))

    server._restore_persisted_binding(object())  # noqa: SLF001

    with pytest.raises(RuntimeError, match=f"from {named} to 'g_b'"):
        server._refuse_after_rebind()  # noqa: SLF001
