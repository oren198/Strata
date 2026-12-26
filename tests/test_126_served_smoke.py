"""The app as ``strata start`` serves it answers every read without a server error.

``strata start`` runs ``strata.console_server:app``: ``create_app()`` with no ``settings`` passed,
behind :func:`protect_console`. A route that reads ``create_app``'s ``settings`` argument instead
of ``Depends(get_settings)`` gets ``None`` there, which a test passing ``settings=`` never sees
(GET /scopes returned 500 on the release branch after #306). Every GET route is called, found from
the app's own route list so a new route is covered without editing this file.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from strata.app import create_app
from strata.console_guard import protect_console
from strata.fleet_config import FleetConfig
from strata.settings import get_settings

FORTY = Path(__file__).parent / "fixtures" / "console_40_scopes.yaml"


@pytest.fixture
def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, str]]:
    fleet_path = tmp_path / "fleet.yaml"
    shutil.copy(FORTY, fleet_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(fleet_path))
    monkeypatch.setenv("STRATA_DB_PATH", str(tmp_path / "strata.db"))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(tmp_path / "summaries"))
    get_settings.cache_clear()
    scope_id = FleetConfig.load(fleet_path).active_scopes()[0].id
    app = protect_console(create_app())  # as strata.console_server builds it: no settings passed
    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as client:
        yield client, scope_id
    get_settings.cache_clear()


def _get_paths(app_routes: list, scope_id: str) -> list[str]:
    paths = []
    for route in app_routes:
        if not isinstance(route, APIRoute) or "GET" not in route.methods:
            continue
        params = re.findall(r"{(\w+)(?::\w+)?}", route.path)
        if not params:
            paths.append(route.path)
        elif params == ["scope_id"]:
            paths.append(route.path.replace("{scope_id}", scope_id))
    return paths


def test_every_read_answers_without_a_server_error(served: tuple[TestClient, str]) -> None:
    client, scope_id = served
    inner = create_app()
    paths = _get_paths(inner.routes, scope_id)
    assert "/scopes" in paths and f"/scopes/{scope_id}/summary" in paths
    failed = {}
    for path in paths:
        response = client.get(path)
        if response.status_code >= 500:
            failed[path] = (response.status_code, response.text[:200])
    assert failed == {}
