"""1.25 A1 follow-ups: the note status reaches the CLI and the HTTP app.

- ``strata contribution <id> [--json]`` prints one contribution by id: the same data
  `strata_read_contribution` returns, the four A1 keys included (admitted_at, in_summary,
  dropped_at, dropped_by) for an admitted note only.
- ``GET /scopes/{scope_id}/record/{contribution_id}`` adds the same four keys, for an admitted
  note only; every key it returned before is unchanged.
- ``GET /scopes/{scope_id}/record`` takes ``admitted_not_in_summary`` (default false: the
  whole record, as before), with the route's existing scope check.

The notes are the A1 fixture's (tests/test_v125_note_status.py): written through the real
engine path with a scripted judge, so the lineage and the drop row are the engine's own."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from strata.app import create_app
from strata.settings import Settings
from tests.test_v125_note_status import (
    NOTE_KEYS,
    SCOPE,
    World,
    _admit,
    _read,
    notes,  # noqa: F401 — the fixture, used by name
)


@pytest.fixture(autouse=True)
def _clear_settings_cache():  # noqa: ANN202
    from strata.settings import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# -- the CLI single-contribution read --------------------------------------------------------


def _cli(
    w: World,
    argv: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> tuple[int, str, str]:
    from strata.__main__ import main
    from strata.settings import get_settings

    monkeypatch.chdir(w.root)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(w.fleet_path))
    monkeypatch.setenv("STRATA_DB_PATH", w.db_path)
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", w.summaries_dir)
    get_settings.cache_clear()  # the engine writes may have cached other paths
    code = main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.mark.parametrize("which", ["kept", "dropped", "declined", "pending"])
async def test_the_cli_json_is_what_the_mcp_read_returns(
    notes,  # noqa: F811
    which: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    w, ids = notes
    expected = await _read(w, ids[which])
    code, out, _err = _cli(w, ["contribution", ids[which], "--json"], monkeypatch, capsys)
    assert code == 0
    assert json.loads(out) == expected


def test_the_cli_text_names_a_dropped_note_and_its_drop_row(
    notes,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    w, ids = notes
    (drop,) = w.store.list_condensation_drops(contribution_id=ids["dropped"])
    judgment = w.store.get_record_entry(ids["dropped"]).judgment
    code, out, _err = _cli(w, ["contribution", ids["dropped"]], monkeypatch, capsys)
    assert code == 0
    assert f"Contribution: {ids['dropped']}" in out
    assert f"Scope:        {SCOPE}" in out
    assert f"Admitted at:  {judgment.created_at}" in out
    assert "In summary:   no" in out
    assert f"Dropped at:   {drop.created_at}" in out
    assert f"Dropped by:   {drop.id}" in out
    assert "| beta one two" in out


def test_the_cli_text_for_a_note_still_in_the_summary(
    notes,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    w, ids = notes
    code, out, _err = _cli(w, ["contribution", ids["kept"]], monkeypatch, capsys)
    assert code == 0
    assert "In summary:   yes" in out
    assert "Dropped at:   -" in out and "Dropped by:   -" in out


def test_the_cli_text_says_unknown_when_no_lineage_is_stored(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    w = World(tmp_path / "w")
    first = w.contribute("alpha", _admit("alpha"))
    w.contribute("beta", _admit("alpha beta\ngamma"))  # a rewrite not offered the lineage field
    code, out, _err = _cli(w, ["contribution", first], monkeypatch, capsys)
    assert code == 0
    assert "In summary:   unknown" in out


def test_the_cli_text_for_a_declined_note_has_no_note_status(
    notes,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    w, ids = notes
    code, out, _err = _cli(w, ["contribution", ids["declined"]], monkeypatch, capsys)
    assert code == 0
    assert "decline" in out
    for label in ("Admitted at:", "In summary:", "Dropped at:", "Dropped by:"):
        assert label not in out


def test_the_cli_says_an_unknown_contribution_is_not_found(
    notes,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    w, _ids = notes
    code, out, err = _cli(w, ["contribution", "c_nope"], monkeypatch, capsys)
    assert code == 1
    assert out == ""
    assert "Contribution not found: 'c_nope'" in err


# -- the HTTP app ----------------------------------------------------------------------------


@pytest.fixture
def http(notes):  # noqa: ANN001, ANN201, F811
    w, ids = notes
    settings = Settings(
        db_path=w.db_path,
        summaries_dir=w.summaries_dir,
        fleet_yaml_path=str(w.fleet_path),
        manager_model="claude-haiku-4-5",
        anthropic_api_key="test-key",
    )
    with TestClient(create_app(settings=settings)) as client:
        yield client, w, ids


_OLD_ENTRY_KEYS = {"contribution", "state", "judgment", "judgment_attempts"}


@pytest.mark.parametrize("which", ["kept", "dropped"])
async def test_the_http_entry_read_adds_the_mcp_note_keys(http, which: str) -> None:  # noqa: ANN001
    client, w, ids = http
    response = client.get(f"/scopes/{SCOPE}/record/{ids[which]}")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == _OLD_ENTRY_KEYS | NOTE_KEYS
    expected = await _read(w, ids[which])
    assert {k: body[k] for k in NOTE_KEYS} == {k: expected[k] for k in NOTE_KEYS}


def test_the_http_entry_read_names_the_drop_row(http) -> None:  # noqa: ANN001
    client, w, ids = http
    (drop,) = w.store.list_condensation_drops(contribution_id=ids["dropped"])
    body = client.get(f"/scopes/{SCOPE}/record/{ids['dropped']}").json()
    assert body["in_summary"] is False
    assert body["dropped_at"] == drop.created_at and body["dropped_by"] == drop.id


@pytest.mark.parametrize("which", ["declined", "pending"])
def test_the_http_entry_read_is_unchanged_for_a_note_not_admitted(http, which: str) -> None:  # noqa: ANN001
    client, w, ids = http
    body = client.get(f"/scopes/{SCOPE}/record/{ids[which]}").json()
    assert set(body) == _OLD_ENTRY_KEYS
    entry = w.store.get_record_entry(ids[which])
    assert body["contribution"] == asdict(entry.contribution)
    assert body["state"] == asdict(entry.state)


def test_the_http_entry_read_keeps_its_old_keys_and_values(http) -> None:  # noqa: ANN001
    client, w, ids = http
    entry = w.store.get_record_entry(ids["kept"])
    body = client.get(f"/scopes/{SCOPE}/record/{ids['kept']}").json()
    assert body["contribution"] == asdict(entry.contribution)
    assert body["state"] == asdict(entry.state)
    assert body["judgment"] == asdict(entry.judgment)
    assert body["judgment_attempts"] == []


def test_the_http_entry_read_keeps_its_scope_checks(http) -> None:  # noqa: ANN001
    client, _w, ids = http
    assert client.get(f"/scopes/g_nope/record/{ids['dropped']}").status_code == 404
    assert client.get(f"/scopes/{SCOPE}/record/c_nope").status_code == 404


def test_the_http_record_filter_keeps_only_admitted_notes_no_longer_in_the_summary(
    http,  # noqa: ANN001
) -> None:
    client, _w, ids = http
    response = client.get(f"/scopes/{SCOPE}/record", params={"admitted_not_in_summary": "true"})
    assert response.status_code == 200
    body = response.json()
    assert [c["id"] for c in body["contributions"]] == [ids["dropped"]]
    assert [s["contribution_id"] for s in body["contribution_states"]] == [ids["dropped"]]
    assert body["page"]["total"] == 1 and body["page"]["next_before_id"] is None


def test_the_http_record_filter_pages_like_the_mcp_read(http) -> None:  # noqa: ANN001
    """The filter ANDs with the cursor and the limit exactly as the whole record pages."""
    client, w, ids = http
    from strata.operator import operator_retire

    rule = w.contribute(
        "Always run the tests before a merge.",
        {
            "decision": "accept_as_directive",
            "reasoning": "A rule.",
            "directive_ops": [{"op": "append"}],
            "new_context": None,
        },
        classification="directive",
    )
    operator_retire(
        SCOPE,
        rule,
        "no longer needed",
        fleet=w.fleet,
        record_store=w.store,
        summary_store=w.summaries,
    )
    first = client.get(
        f"/scopes/{SCOPE}/record", params={"admitted_not_in_summary": "true", "limit": 1}
    ).json()
    assert [c["id"] for c in first["contributions"]] == [rule]
    assert first["page"]["total"] == 2 and first["page"]["next_before_id"] == rule
    second = client.get(
        f"/scopes/{SCOPE}/record",
        params={"admitted_not_in_summary": "true", "limit": 1, "before_id": rule},
    ).json()
    assert [c["id"] for c in second["contributions"]] == [ids["dropped"]]
    assert second["page"]["next_before_id"] is None


def test_the_http_record_default_is_the_whole_record_as_before(http) -> None:  # noqa: ANN001
    client, _w, ids = http
    for params in ({}, {"admitted_not_in_summary": "false"}):
        body = client.get(f"/scopes/{SCOPE}/record", params=params).json()
        assert {c["id"] for c in body["contributions"]} == set(ids.values())
        assert body["page"]["total"] == len(ids)
        assert set(body) == {
            "contributions",
            "judgments",
            "judgment_attempts",
            "contribution_states",
            "condensation_drops",
            "page",
        }


def test_the_http_record_filter_keeps_the_scope_check(http) -> None:  # noqa: ANN001
    client, _w, _ids = http
    response = client.get("/scopes/g_nope/record", params={"admitted_not_in_summary": "true"})
    assert response.status_code == 404


def test_the_http_entry_read_refuses_a_contribution_of_another_valid_scope(notes) -> None:  # noqa: ANN001, F811
    # Review follow-up: a REAL second scope in the fleet asks for this scope's contribution by
    # id. The by-id read must 404 (the contribution belongs to another scope), never return it
    # or its note-status keys.
    w, ids = notes
    fleet = yaml.safe_load(w.fleet_path.read_text(encoding="utf-8"))
    fleet["scopes"].append({"id": "g_other", "name": "Other", "stratum_id": "L0"})
    w.fleet_path.write_text(yaml.dump(fleet), encoding="utf-8")
    settings = Settings(
        db_path=w.db_path,
        summaries_dir=w.summaries_dir,
        fleet_yaml_path=str(w.fleet_path),
        manager_model="claude-haiku-4-5",
        anthropic_api_key="test-key",
    )
    with TestClient(create_app(settings=settings)) as client:
        assert client.get(f"/scopes/{SCOPE}/record/{ids['dropped']}").status_code == 200
        for which in ("kept", "dropped", "declined"):
            response = client.get(f"/scopes/g_other/record/{ids[which]}")
            assert response.status_code == 404
            assert "in_summary" not in response.text
