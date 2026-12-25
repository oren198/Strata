"""S16: opening a page writes nothing. Every GET route is called on a store that 1.24.1 wrote and
this version has upgraded, and the whole database and summary files are compared around each."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from strata.app import create_app
from strata.console_guard import protect_console
from strata.migrator import run_migrations
from strata.settings import get_settings
from tests.test_upgrade_from_1241 import SCOPES, unpack


@pytest.fixture
def old(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    db = unpack(tmp_path)
    run_migrations(db)
    fleet = next(tmp_path.glob("*.yaml"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(fleet))
    monkeypatch.setenv("STRATA_DB_PATH", str(db))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(tmp_path / "summaries"))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def _state(root: Path) -> dict[str, str]:
    """A sha of every table's rows, and of every summary file with its time of change."""
    (db,) = root.glob("*.db")
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        state = {
            t: hashlib.sha256(
                repr(conn.execute(f'SELECT * FROM "{t}"').fetchall()).encode()
            ).hexdigest()  # noqa: S608
            for t in tables
        }
    for path in sorted((root / "summaries").rglob("*")):
        if path.is_file() and path.suffix != ".lock":
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            state[path.name] = f"{digest} {path.stat().st_mtime_ns}"
    return state


def _paths(root: Path) -> list[str]:
    """Every GET route, with each id in the store for a route that asks for one."""
    (db,) = root.glob("*.db")
    with sqlite3.connect(db) as conn:
        notes = [r[0] for r in conn.execute("SELECT id FROM contributions")]
        owned = conn.execute("SELECT scope_id, id FROM contributions").fetchall()
        held = [r[0] for r in conn.execute("SELECT id FROM held_condenses")]
    skills = [p.parent.name for p in root.glob(".claude/skills/*/SKILL.md")]
    values = {
        ("scope_id",): [(s,) for s in SCOPES],
        ("directive_id",): [(n,) for n in notes],
        ("item_id",): [(n,) for n in notes + held],
        ("name",): [(n,) for n in skills or ["none"]],
        ("scope_id", "contribution_id"): owned,
    }
    paths, unknown = [], []
    for route in create_app().routes:
        if not isinstance(route, APIRoute) or "GET" not in route.methods:
            continue
        params = tuple(re.findall(r"{(\w+)(?::\w+)?}", route.path))
        if not params:
            paths.append(route.path)
        elif params in values:
            for given in values[params]:
                names = iter(given)
                paths.append(re.sub(r"{[^}]+}", lambda _m: next(names), route.path))  # noqa: B023
        else:
            unknown.append(route.path)
    assert unknown == [], "give these routes a value"
    return paths


#: Routes that write on purpose, left as they are:
#: - a perspective first lapses every end date that is over, as the agent's read would
#:   (``perspective_view.composed_for_viewer``);
#: - one record entry seeds the context lines of a store from before 1.25, on first read
#:   (``note_status.summary_membership``).
ON_PURPOSE = re.compile(r"/perspective$|/record/c_[0-9a-z]+$")


def test_no_read_writes(old: Path) -> None:
    app = protect_console(create_app())
    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as http:
        paths = _paths(old)
        assert any(p.startswith("/history/") for p in paths)
        before, wrote, failed = _state(old), {}, []
        for path in paths:
            if http.get(path).status_code >= 500:
                failed.append(path)
            after = _state(old)
            changed = sorted(
                k for k in before.keys() | after.keys() if before.get(k) != after.get(k)
            )
            if changed and not ON_PURPOSE.search(path):
                wrote[path] = changed
            before = after
    assert (wrote, failed) == ({}, [])
