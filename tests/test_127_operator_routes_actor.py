"""Two operator writes refuse a request naming an actor, as the fleet routes do."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_126_settings_engine import _client, _data, project  # noqa: F401  (fixture)

KEY = "[memory] publication_max_words"


@pytest.mark.parametrize("actor", ["actor", "as_scope", "bound_scope"])
def test_settings_write_naming_an_actor_is_refused_and_changes_nothing(
    project: Path,  # noqa: F811
    actor: str,
) -> None:
    before = project.read_bytes()
    body = {"action": "set", "key": KEY, "value": "900", actor: "g_a"}
    with _client(project) as client:
        response = client.post("/settings", json=body)
        plain = {"action": "set", "key": KEY, "value": "9"}
        query = client.post(f"/settings?{actor}=g_a", json=plain)
    assert response.status_code == 400 and "operator action" in response.json()["detail"]
    assert query.status_code == 400
    assert project.read_bytes() == before


def test_settle_naming_an_actor_is_refused(project: Path) -> None:  # noqa: F811
    with _client(project) as client:
        response = client.post("/attention/x1/settle", json={"reason": "fine", "as_scope": "g_a"})
    assert response.status_code == 400 and "operator action" in response.json()["detail"]


def test_a_plain_operator_write_still_works(project: Path) -> None:  # noqa: F811
    with _client(project) as client:
        done = client.post("/settings", json={"action": "set", "key": KEY, "value": "900"})
    assert done.status_code == 200
    assert _data(project)["memory"]["publication_max_words"] == 900
