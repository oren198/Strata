"""A NEW id is checked on every write path (ADR 0002 addendum, D2): refused if it can't be used
safely, if it holds a control or line-separator character, or if it is ``operator`` in any case;
warned about if it is outside the recommended form. Ids already in the file are never re-checked,
so a fleet that works today can still be edited.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

from strata.fleet_changes import (
    Actor,
    FleetChangeError,
    apply_as_operator,
    approve,
    parse_change,
    propose,
)
from strata.fleet_config import FleetConfig
from strata.migrator import run_migrations
from strata.record_store import RecordStore
from tests.test_fleet_changes import _FLEET, _console_settings, _world

REFUSED = [
    "operator",
    "Operator",
    "OPERATOR",
    "g\na",
    "g\ra",
    "g\x00a",
    "g\x1ba",
    "g a",
    "g a",
    "g\x85a",
    "../x",
    "/abs",
    "a/../../x",
    "operator/x",
]
ACCEPTED_WITH_WARNING = ["team a", "team.a", "a/b", "équipe", "x.pub", "_lead", "-lead", "a" * 80]
ACCEPTED_CLEAN = ["g_new", "g-new", "G1", "a" * 64]
RESERVED = ["engine", "scope-manager", "mechanical-propagation", "Engine"]


def _add(scope_id: str, parent: str = "g_root") -> object:
    return parse_change(
        "add_scope",
        {"id": scope_id, "name": "N", "stratum_id": "s1", "parent_id": parent},
    )


@pytest.mark.parametrize("bad", REFUSED)
def test_a_new_scope_id_that_can_not_be_used_is_refused_on_every_write_path(
    tmp_path: Path, bad: str
) -> None:
    fleet, store = _world(tmp_path)
    before = fleet._path.read_bytes()
    with pytest.raises(FleetChangeError) as op:
        apply_as_operator(fleet, store, _add(bad))
    assert op.value.kind == "invalid_id"
    with pytest.raises(FleetChangeError) as prop:
        propose(fleet, store, _add(bad), proposer=Actor("g_a"))
    assert prop.value.kind == "invalid_id"
    assert fleet._path.read_bytes() == before  # nothing written
    assert repr(bad) in str(op.value)  # shown with repr, so a line break is visible


@pytest.mark.parametrize("fine", ACCEPTED_WITH_WARNING)
def test_an_odd_but_safe_new_id_is_accepted_with_a_warning(tmp_path: Path, fine: str) -> None:
    fleet, store = _world(tmp_path)
    result = apply_as_operator(fleet, store, _add(fine))
    assert result.status == "applied"
    assert any("recommended" in n and repr(fine) in n for n in result.notices), result.notices
    assert FleetConfig.load(fleet._path).get_scope(fine) is not None


@pytest.mark.parametrize("fine", ACCEPTED_CLEAN)
def test_a_recommended_new_id_has_no_warning(tmp_path: Path, fine: str) -> None:
    fleet, store = _world(tmp_path)
    result = apply_as_operator(fleet, store, _add(fine))
    assert not [n for n in result.notices if "recommended" in n or "engine" in n.lower()]


@pytest.mark.parametrize("word", RESERVED)
def test_the_engines_own_words_get_a_warning_not_a_refusal(tmp_path: Path, word: str) -> None:
    fleet, store = _world(tmp_path)
    result = apply_as_operator(fleet, store, _add(word))
    assert result.status == "applied"
    assert any(repr(word) in n and "engine" in n.lower() for n in result.notices), result.notices


def test_a_stratum_id_is_checked_as_a_new_id_too(tmp_path: Path) -> None:
    from strata.fleet_changes import _id_report

    before = yaml.safe_load(_FLEET)
    after = yaml.safe_load(_FLEET)
    after["strata"].append({"id": "x\ny", "name": "Bad", "ordinal": 9})
    assert _id_report(before, after).refusals
    after["strata"][-1]["id"] = "s3"
    assert not _id_report(before, after).refusals


def test_a_proposal_stored_before_the_fix_is_checked_when_it_is_approved(tmp_path: Path) -> None:
    fleet, store = _world(tmp_path)
    store.insert_fleet_change_proposal(
        change_type="add_scope",
        payload={"id": "g_x\ny", "name": "N", "stratum_id": "s2", "parent_id": "g_a"},
        proposer_position="g_a1",
        owner_scope_id="g_a",
        widens_proposer_reach=False,
        changes_proposer_binding=False,
    )
    pending = store.list_fleet_change_proposals(status="pending")
    before = fleet._path.read_bytes()
    with pytest.raises(FleetChangeError) as raised:
        approve(fleet, store, pending[0].id, approver=Actor("g_a"))
    assert raised.value.kind == "invalid_id"
    assert fleet._path.read_bytes() == before


def test_ids_already_in_the_file_are_never_rechecked(tmp_path: Path) -> None:
    """A fleet with an odd, safe, OLD id can still be edited by every write path."""
    fleet_path = tmp_path / "fleet.yaml"
    document = yaml.safe_load(_FLEET)
    document["scopes"].append({"id": "team a", "name": "T", "stratum_id": "s1"})
    document["scopes"].append({"id": "a/b", "name": "T2", "stratum_id": "s1"})
    fleet_path.write_text(yaml.safe_dump(document), encoding="utf-8")
    db_path = str(tmp_path / "strata.db")
    run_migrations(db_path)
    fleet, store = FleetConfig.load(fleet_path), RecordStore(db_path)
    result = apply_as_operator(
        fleet, store, parse_change("describe", {"scope_id": "team a", "description": "ok"})
    )
    assert result.status == "applied"
    result = apply_as_operator(fleet, store, _add("g_next"))
    assert result.status == "applied"


# -- PUT /fleet and POST /fleet/validate ------------------------------------------------------


def _client(tmp_path: Path, text: str = _FLEET):  # noqa: ANN202
    from fastapi.testclient import TestClient

    from strata.app import create_app

    fleet_path = tmp_path / "fleet.yaml"
    fleet_path.write_text(text, encoding="utf-8")
    db_path = str(tmp_path / "strata.db")
    run_migrations(db_path)
    client = TestClient(create_app(settings=_console_settings(str(fleet_path), db_path)))
    return client, fleet_path


def _with_scope(scope_id: str, rename: str | None = None) -> str:
    document = yaml.safe_load(_FLEET)
    if rename is not None:
        for scope in document["scopes"]:
            if scope["id"] == rename:
                scope["id"] = scope_id
        for edge in document["edges"]:
            for end in ("from", "to"):
                if edge[end] == rename:
                    edge[end] = scope_id
    else:
        document["scopes"].append({"id": scope_id, "name": "N", "stratum_id": "s1"})
    return yaml.safe_dump(document, allow_unicode=True)


@pytest.mark.parametrize("bad", ["operator", "g\ny", "../x"])
def test_put_and_validate_refuse_a_new_unsafe_id(tmp_path: Path, bad: str) -> None:
    with _client(tmp_path)[0] as client:  # noqa: PLR1704
        c, path = client, tmp_path / "fleet.yaml"
        etag = c.get("/fleet").json()["etag"]
        before = path.read_bytes()
        body = _with_scope(bad)
        validate = c.post("/fleet/validate", json={"yaml": body})
        put = c.put("/fleet", json={"yaml": body, "etag": etag})
    # an id whose files leave the store is refused by the load check itself ("invalid_fleet")
    expected = "invalid_fleet" if bad == "../x" else "invalid_id"
    assert validate.status_code == 422 and validate.json()["detail"]["error"] == expected
    assert put.status_code == 422 and put.json()["detail"]["error"] == expected
    assert path.read_bytes() == before


def test_renaming_an_id_in_a_save_is_checked_as_a_new_id(tmp_path: Path) -> None:
    client, path = _client(tmp_path)
    with client:
        etag = client.get("/fleet").json()["etag"]
        put = client.put(
            "/fleet", json={"yaml": _with_scope("operator", rename="g_b"), "etag": etag}
        )
    assert put.status_code == 422 and put.json()["detail"]["error"] == "invalid_id"
    assert b"g_b" in path.read_bytes()


def test_a_save_with_an_odd_new_id_succeeds_and_carries_the_warning(tmp_path: Path) -> None:
    client, path = _client(tmp_path)
    with client:
        etag = client.get("/fleet").json()["etag"]
        body = _with_scope("team a")
        validate = client.post("/fleet/validate", json={"yaml": body})
        put = client.put("/fleet", json={"yaml": body, "etag": etag})
    assert validate.status_code == 200 and put.status_code == 200
    assert any("recommended" in w for w in validate.json()["warnings"])
    assert any("recommended" in w for w in put.json()["warnings"])


def test_an_unchanged_odd_id_in_a_save_is_not_rechecked(tmp_path: Path) -> None:
    odd = _with_scope("team a")
    client, _path = _client(tmp_path, odd)
    with client:
        etag = client.get("/fleet").json()["etag"]
        edited = odd.replace("name: Root", "name: Root renamed", 1)
        put = client.put("/fleet", json={"yaml": edited, "etag": etag})
    assert put.status_code == 200
    assert not put.json().get("warnings")


def test_the_four_templates_pass_the_new_id_check_with_no_warning() -> None:
    from strata.fleet_changes import _id_report

    root = Path(__import__("strata").__file__).parent / "_templates"
    for template in ("dev-team.yaml", "minimal.yaml", "research-group.yaml", "support-org.yaml"):
        report = _id_report({}, yaml.safe_load((root / template).read_text(encoding="utf-8")))
        assert not report.refusals and not report.warnings, (template, report)


def test_a_copy_shaped_fleet_has_no_warning() -> None:
    from strata.fleet_changes import _id_report

    document = {
        "strata": [{"id": f"L{i}", "name": f"L{i}", "ordinal": i} for i in range(3)],
        "scopes": [{"id": f"g_s{i}", "name": f"S{i}", "stratum_id": f"L{i % 3}"} for i in range(7)],
        "edges": [{"from": "g_s1", "to": "g_s0", "kind": "chain"}],
    }
    report = _id_report({}, document)
    assert not report.refusals and not report.warnings


def test_the_digest_of_the_fleet_file_is_unchanged_by_a_refusal(tmp_path: Path) -> None:
    fleet, store = _world(tmp_path)
    digest = hashlib.sha256(fleet._path.read_bytes()).hexdigest()
    with pytest.raises(FleetChangeError):
        apply_as_operator(fleet, store, _add("operator"))
    assert hashlib.sha256(fleet._path.read_bytes()).hexdigest() == digest


def test_a_trailing_newline_in_a_saved_id_is_refused(tmp_path: Path) -> None:
    """A regex ``$`` would let ``g_new\\n`` through; the YAML text can carry it."""
    client, path = _client(tmp_path)
    document = yaml.safe_load(_FLEET)
    document["scopes"].append({"id": "g_new\n", "name": "N", "stratum_id": "s1"})
    with client:
        etag = client.get("/fleet").json()["etag"]
        put = client.put("/fleet", json={"yaml": yaml.safe_dump(document), "etag": etag})
    assert put.status_code == 422 and put.json()["detail"]["error"] == "invalid_id"


def test_a_save_that_repairs_a_broken_file_does_not_treat_existing_ids_as_new(
    tmp_path: Path,
) -> None:
    """The file can't be parsed, so its ids are those of the last good fleet the server holds."""
    from strata.app import _fleet_etag

    with_operator = _with_scope("operator")
    client, path = _client(tmp_path, with_operator)  # a fleet that already has a scope `operator`
    with client:
        assert client.get("/fleet").status_code == 200  # the server holds this fleet
        path.write_text("scopes: [unclosed\n", encoding="utf-8")  # then the file is broken
        etag = _fleet_etag(path.read_bytes())
        validate = client.post("/fleet/validate", json={"yaml": with_operator})
        put = client.put("/fleet", json={"yaml": with_operator, "etag": etag})
    assert validate.status_code == 200, validate.text
    assert put.status_code == 200, put.text
    assert yaml.safe_load(path.read_text("utf-8")) == yaml.safe_load(with_operator)


def test_a_save_that_adds_operator_to_a_broken_file_is_still_refused(tmp_path: Path) -> None:
    from strata.app import _fleet_etag

    client, path = _client(tmp_path)
    with client:
        assert client.get("/fleet").status_code == 200
        path.write_text("scopes: [unclosed\n", encoding="utf-8")
        etag = _fleet_etag(path.read_bytes())
        put = client.put("/fleet", json={"yaml": _with_scope("operator"), "etag": etag})
    assert put.status_code == 422 and put.json()["detail"]["error"] == "invalid_id"
