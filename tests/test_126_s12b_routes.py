"""S12b (#299): the write routes of the Fleet page, on the app as `strata start` serves it."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from strata.app import create_app
from strata.console_guard import protect_console
from strata.fingerprints import canonical
from strata.fleet_config import FleetConfig
from strata.settings import get_settings
from tests.test_fleet_changes import _world
from tests.test_v124_2c_held import _hold
from tests.v124_2c_support import CondenseWorld

URL = "http://127.0.0.1:8000"
RENAME = {"change_type": "rename", "payload": {"scope_id": "g_a", "name": "Alpha"}}
ROUTES = [("/fleet/apply", RENAME), ("/fleet/dry-run", RENAME), ("/fleet/reload", {})]


def _env(monkeypatch: pytest.MonkeyPatch, root: Path, db: str, summaries: str) -> None:
    monkeypatch.chdir(root)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(root / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", db)
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", summaries)
    get_settings.cache_clear()


@pytest.fixture
def path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    _world(tmp_path)[1].close()
    _env(monkeypatch, tmp_path, str(tmp_path / "strata.db"), str(tmp_path / "summaries"))
    yield tmp_path / "fleet.yaml"
    get_settings.cache_clear()


@pytest.fixture
def http(path: Path) -> Iterator[TestClient]:
    with TestClient(protect_console(create_app()), base_url=URL) as client:
        yield client


def _name(path: Path) -> str:
    return FleetConfig.load(path).get_scope("g_a").name


def test_a_change_is_applied_as_the_operator_and_recorded(path: Path, http: TestClient) -> None:
    answer = http.post("/fleet/apply", json=RENAME)

    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == "applied" and _name(path) == "Alpha"
    assert [a["change_type"] for a in http.get("/fleet/acts").json()["acts"]] == ["rename"]


def test_a_preview_writes_nothing_and_says_why_a_change_is_refused(
    path: Path, http: TestClient
) -> None:
    before = path.read_bytes()
    remove = {"change_type": "remove_scope", "payload": {"scope_id": "g_a"}}

    fine = http.post("/fleet/dry-run", json=RENAME).json()
    refused = http.post("/fleet/dry-run", json=remove).json()

    assert (fine["refused"], fine["notices"]) == (None, [])
    assert refused["refused"] and path.read_bytes() == before
    applied = http.post("/fleet/apply", json=remove)
    assert applied.status_code == 422 and applied.json()["detail"] == refused["refused"]


@pytest.mark.parametrize("url", ["/fleet/apply", "/fleet/dry-run"])
def test_a_change_of_the_wrong_shape_is_refused(http: TestClient, url: str) -> None:
    answer = http.post(url, json={"change_type": "rename", "payload": {"scope_id": "g_a"}})

    assert answer.status_code == 422 and "name" in answer.json()["detail"]


@pytest.mark.parametrize(("url", "body"), ROUTES)
def test_a_request_cannot_act_as_a_scope(
    path: Path, http: TestClient, url: str, body: dict[str, Any]
) -> None:
    before = path.read_bytes()

    answer = http.post(url, json={**body, "bound_scope": "g_root"})

    assert answer.status_code == 400 and path.read_bytes() == before


@pytest.mark.parametrize(("url", "body"), ROUTES)
def test_the_route_is_behind_the_origin_check(
    path: Path, http: TestClient, url: str, body: dict[str, Any]
) -> None:
    before = path.read_bytes()

    answer = http.post(url, json=body, headers={"Origin": "http://evil.example"})

    assert answer.status_code == 403 and path.read_bytes() == before


@pytest.mark.parametrize(("url", "body"), ROUTES)
def test_the_route_needs_the_token(path: Path, url: str, body: dict[str, Any]) -> None:
    before = path.read_bytes()
    wrapped = protect_console(create_app(), token="t0ken")

    with TestClient(wrapped, base_url=URL) as client:
        refused = client.post(url, json=body)

    assert refused.status_code in (401, 403) and path.read_bytes() == before


def test_reload_shows_the_fleet_or_why_the_file_does_not_load(path: Path, http: TestClient) -> None:
    loaded = http.post("/fleet/reload", json={}).json()
    ids = ["g_a", "g_a1", "g_b", "g_other", "g_root"]
    assert loaded == {"scopes": 5, "edges": 4, "scope_ids": ids, "warning": None}

    path.write_text("strata: [", encoding="utf-8")
    broken = http.post("/fleet/reload", json={}).json()

    assert broken["scopes"] == 5 and broken["scope_ids"] == ids
    # the same words as the fleet-fault entry of `strata attention` (#320)
    (fault,) = [i for i in http.get("/attention").json()["items"] if i["kind"] == "fleet_file"]
    assert canonical(broken["warning"]) == fault["what"]


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_the_held_read_takes_no_other_method_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    w = CondenseWorld(tmp_path / "w")
    w.seed()
    row, _cid = _hold(w)
    _env(monkeypatch, w.root, w.db, str(w.summaries.summaries_dir))
    before = (w.context(), w.rs.get_held_condense(row.id).disposition)
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        answer = getattr(http, method)(f"/held/{row.id}")

    assert answer.status_code == 405
    assert (w.context(), w.rs.get_held_condense(row.id).disposition) == before
    w.close()
    get_settings.cache_clear()


def _status(item_id: str) -> int:
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        return http.get(f"/held/{item_id}").status_code


def test_a_held_condensation_can_be_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    w = CondenseWorld(tmp_path / "w")
    w.seed()
    row, _cid = _hold(w)
    _env(monkeypatch, w.root, w.db, str(w.summaries.summaries_dir))
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        shown = http.get(f"/held/{row.id}").json()
        missing = http.get("/held/hc_none")

    assert shown["id"] == row.id and shown["proposed_context"] == row.new_context
    assert shown["current_context"] == w.context() and shown["reason"] == row.reason
    assert [n["id"] for n in shown["dropped_notes"]] == list(row.dropped_note_ids)
    assert missing.status_code == 404
    assert _status(row.contribution_ids[0]) == 404  # a note, not a held condensation
    w.close()
    get_settings.cache_clear()


@pytest.mark.parametrize(
    ("change_type", "payload", "scope_id", "field", "value"),
    [
        ("reparent", {"scope_id": "g_a1", "new_parent_id": "g_b"}, "g_a1", "parent", "g_b"),
        ("set_layer", {"scope_id": "g_other", "stratum_id": "s3", "stratum_name": "Deep",
                       "stratum_ordinal": 3}, "g_other", "stratum_id", "s3"),
    ],
)  # fmt: skip
def test_a_move_and_a_change_of_layer_succeed_through_the_route(
    path: Path, http: TestClient, change_type: str, payload: dict, scope_id: str,
    field: str, value: str,
) -> None:  # fmt: skip
    body = {"change_type": change_type, "payload": payload}

    assert http.post("/fleet/dry-run", json=body).json()["refused"] is None
    answer = http.post("/fleet/apply", json=body)

    assert answer.status_code == 200, answer.text
    fleet = FleetConfig.load(path)
    parent = fleet.inter_stratum_parent(scope_id)
    held = parent.id if field == "parent" else fleet.get_scope(scope_id).stratum_id
    assert held == value


def test_a_move_to_the_wrong_layer_is_refused_in_plain_words(path: Path, http: TestClient) -> None:
    body = {"change_type": "reparent", "payload": {"scope_id": "g_a1", "new_parent_id": "g_root"}}

    refused = http.post("/fleet/dry-run", json=body).json()["refused"]

    assert refused == (
        "A1 can only sit below a scope in the layer directly above its own; Root is not there."
    )
