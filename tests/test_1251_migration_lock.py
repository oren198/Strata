"""Several processes opening a store from an earlier version at once all start; a lock that does
not come free is reported in one plain line (1.25.1)."""

from __future__ import annotations

import asyncio
import contextlib
import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from strata import migrator
from strata.__main__ import main
from strata.settings import Settings, get_settings
from tests.test_upgrade_from_1241 import (
    NEW_FILES,
    _applied,
    _columns,
    _rows,
    unpack,
    with_recorded_approval,
)

_PROCESS = """
import sys, time
from pathlib import Path
from strata.migrator import run_migrations
Path(sys.argv[3]).write_text("")
while not Path(sys.argv[2]).exists():
    time.sleep(0.001)
print(",".join(run_migrations(sys.argv[1])))
"""


def test_four_processes_open_one_old_store_at_once(tmp_path: Path) -> None:
    for n in range(4):
        root = tmp_path / str(n)
        root.mkdir()
        db = unpack(root)
        columns = _columns(db)
        rows = _rows(db, columns)
        ready = [root / f"ready{i}" for i in range(4)]
        go = root / "go"
        running = [
            subprocess.Popen(  # noqa: S603
                [sys.executable, "-c", _PROCESS, db, str(go), str(flag)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for flag in ready
        ]
        while not all(flag.exists() for flag in ready):
            assert all(p.poll() is None for p in running), "a process died before the start"
        go.write_text("")
        done = [(p, *p.communicate(timeout=60)) for p in running]
        assert [p.returncode for p, _out, _err in done] == [0] * 4, [e[-300:] for *_, e in done]
        applied = [name for _p, out, _e in done for name in out.strip().split(",") if name]
        assert sorted(applied) == NEW_FILES  # each file by exactly one of them
        assert _applied(db)[-len(NEW_FILES) :] == NEW_FILES
        assert len(_applied(db)) == len(set(_applied(db)))
        assert _rows(db, columns) == with_recorded_approval(columns, rows)


@contextlib.contextmanager
def _held(db: str) -> Iterator[None]:
    """Another connection holds the write lock."""
    other = sqlite3.connect(db, isolation_level=None)
    other.execute("PRAGMA journal_mode=WAL")
    other.execute("BEGIN IMMEDIATE")
    try:
        yield
    finally:
        other.execute("ROLLBACK")
        other.close()


@pytest.fixture
def short_wait(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("STRATA_MIGRATION_LOCK_TIMEOUT_S", "0.2")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_the_wait_is_a_setting_with_a_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STRATA_MIGRATION_LOCK_TIMEOUT_S", raising=False)
    assert Settings().migration_lock_timeout_s == 30


@pytest.mark.parametrize("value", ["", "soon", "-1", "0", "nan", "inf"])
def test_an_unusable_wait_falls_back(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("STRATA_MIGRATION_LOCK_TIMEOUT_S", value)
    assert Settings().migration_lock_timeout_s == 30


def _project(root: Path) -> str:
    """A registered project around an old store."""
    (root / ".strata").mkdir()
    db = unpack(root)
    (root / "fleet.yaml").write_text(
        "strata:\n- {id: L0, name: org, ordinal: 0}\n"
        "scopes:\n- {id: g_one, name: One, stratum_id: L0}\nedges: []\n"
    )
    (root / ".strata" / "config.toml").write_text(
        f'db = "{Path(db).relative_to(root)}"\nfleet_yaml = "fleet.yaml"\n'
        'summaries_dir = "summaries"\n'
    )
    return db


def _open_app() -> None:
    from strata.app import create_app

    with TestClient(create_app()):
        pass


def _open_embedded() -> None:
    from strata.stores import open_embedded_stores

    with open_embedded_stores():
        pass


def _open_fleet_cli() -> None:
    from strata.fleet_changes import _open_cli

    _open_cli(None, None)


@pytest.mark.parametrize("open_it", [_open_app, _open_embedded, _open_fleet_cli])
def test_every_way_in_waits_as_set_and_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, short_wait: None, open_it
) -> None:
    db = _project(tmp_path)
    monkeypatch.chdir(tmp_path)
    with _held(db), pytest.raises(migrator.MigrationLockTimeout, match="another process"):
        open_it()
    assert _applied(db)[-1] < NEW_FILES[0]


@pytest.mark.parametrize("command", [["migrate", "--db"], ["start", "--skip-preflight", "--db"]])
def test_the_command_line_says_it_in_one_line(
    command: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    short_wait: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db = _project(tmp_path)
    monkeypatch.chdir(tmp_path)
    with _held(db):
        assert main([*command, db]) == 1
    err = capsys.readouterr().err.strip()
    print(err)
    assert "another process" in err and "\n" not in err


def test_a_session_without_memory_says_why_in_one_line(tmp_path: Path) -> None:
    db = _project(tmp_path)
    env = {
        **os.environ,
        "STRATA_MIGRATION_LOCK_TIMEOUT_S": "0.2",
        "STRATA_AGENT_SCOPE": "g_one",
        "HOME": str(tmp_path),
    }
    server = StdioServerParameters(
        command=sys.executable, args=["-m", "strata.mcp.server"], env=env, cwd=str(tmp_path)
    )

    async def ask() -> list:
        with (tmp_path / "server.log").open("w") as log:
            async with (
                stdio_client(server, errlog=log) as (read, write),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                return [
                    await session.call_tool("strata_read_perspective", {}),
                    await session.call_tool("strata_bind", {"scope_id": "g_one"}),
                ]

    with _held(db):
        answers = asyncio.run(ask())
    for answer in answers:
        said = answer.content[0].text
        print(said)
        assert answer.isError and "another process" in said and "\n" not in said.strip()
    assert "another process" in (tmp_path / "server.log").read_text()
