"""#318: a scope sets its own automation mode under ``scopes[].settings.automation``.

On one scope its own ``automation`` decides; without it ``human_review: 1`` means ``manual`` as in
1.26, and without either the fleet's mode applies. Only the operator sets it. No live call: the
judge is the real ScopeManager with a scripted client.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

import strata.mcp.server as mcp_server
from strata import digest
from strata.__main__ import _build_parser, main
from strata.app import create_app
from strata.fleet_changes import (
    Actor,
    FleetChangeError,
    apply_as_operator,
    cli_fleet,
    parse_change,
    propose,
    structure_act_views,
)
from strata.fleet_config import FleetConfig
from strata.forgetting import retire_directive
from strata.record_store import ContributorRef
from strata.settings import Settings, get_settings
from tests.v121_126_support import NEW_RULE, World, directive_answer

pytestmark = pytest.mark.usefixtures("relation_stub")

RETIRE = [{"op": "retire", "id": "c_tokens", "changed_circumstance": "No longer so."}]
SUPERSEDE = [{"op": "supersede", "id": "c_tokens"}, {"op": "append"}]
APPEND = [{"op": "append"}]
NOTE = "The audit closed on 9 November."
CONTEXT = {
    "decision": "accept_as_context",
    "reasoning": "A plain fact.",
    "directive_ops": [],
    "new_context": "The audit closed on 9 November.",
}
DECLINE = {
    "decision": "decline",
    "reasoning": "Not about this scope's work.",
    "directive_ops": [],
    "new_context": None,
}


def _world(
    tmp_path: Path,
    fleet_level: str | None = None,
    *,
    review: dict[str, int] | None = None,
    own: dict[str, Any] | None = None,
) -> World:
    """A world whose fleet has *fleet_level*, ``human_review`` per *review* and
    ``settings.automation`` per *own*."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    w = World(tmp_path, review)
    path = tmp_path / "fleet.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if fleet_level is not None:
        raw["automation"] = fleet_level
    for entry in raw["scopes"]:
        if own and entry["id"] in own:
            entry["settings"] = {"automation": own[entry["id"]]}
    path.write_text(yaml.dump(raw), encoding="utf-8")
    w.fleet = FleetConfig.load(path)
    return w


def _held(w: World, contribution_id: str) -> bool:
    return (w.store.get_judgment(contribution_id).disposition or "") == "held"


def _bound_retire(w: World) -> bool:
    actor = ContributorRef(scope_id="g_org", skill=None, session_id="s_org", ts="t")
    result = retire_directive("g_org", "c_tokens", "currency", "No longer so.", actor, **w.kw())
    return getattr(result, "disposition", None) == "held"


#: Each judgment the tests run, and how to run it on a fresh world.
_RUNS = {
    "append": lambda w, s: _held(
        w, w.propose(directive_answer(APPEND), scope_id=s).contribution_id
    ),
    "retire": lambda w, s: _held(
        w, w.propose(directive_answer(RETIRE), supersedes="c_tokens").contribution_id
    ),
    "supersede": lambda w, s: _held(
        w, w.propose(directive_answer(SUPERSEDE), supersedes="c_tokens").contribution_id
    ),
    "context": lambda w, s: _held(
        w, w.propose(CONTEXT, scope_id=s, content=NOTE, classification="context").contribution_id
    ),
    "decline": lambda w, s: _held(
        w, w.propose(DECLINE, scope_id=s, content="Lunch is at noon.").contribution_id
    ),
    "own retire": lambda w, s: _bound_retire(w),
}


def _holds(tmp_path: Path, kind: str, scope_id: str = "g_org", **world: Any) -> bool:  # noqa: ANN401
    w = _world(tmp_path / kind.replace(" ", "_") / scope_id, **world)
    try:
        return _RUNS[kind](w, scope_id)
    finally:
        w.close()


# -- 1. a fleet that sets nothing behaves as before ----------------------------------------------

#: What 1.26.0 holds in a scope with ``human_review: 1`` (ADR 0018 D5): every directive change,
#: under any fleet mode; context and a decline are never held.
_HELD_IN_1_26 = {
    "append": True,
    "retire": True,
    "supersede": True,
    "own retire": True,
    "context": False,
    "decline": False,
}


@pytest.mark.parametrize("fleet_level", [None, "auto", "supervised", "manual"])
def test_a_fleet_with_only_human_review_1_behaves_as_in_1_26(
    tmp_path: Path, fleet_level: str | None
) -> None:
    w = _world(tmp_path / "probe", fleet_level, review={"g_org": 1})
    assert w.fleet.scope_automation("g_org") == ("manual", "human_review")
    assert w.fleet.effective_automation("g_org") == "manual"
    w.close()

    held = {
        kind: _holds(tmp_path, kind, fleet_level=fleet_level, review={"g_org": 1}) for kind in _RUNS
    }
    assert held == _HELD_IN_1_26
    # the same judgments in the same fleet, with the scope set to `manual` the 1.26 way (the
    # fleet mode) and no human_review: they hold the same
    same = {kind: _holds(tmp_path / "fleet_manual", kind, fleet_level="manual") for kind in _RUNS}
    assert same == held


def test_a_fleet_that_sets_nothing_holds_nothing_and_says_default(tmp_path: Path) -> None:
    w = _world(tmp_path / "probe")
    assert w.fleet.scope_automation("g_org") == ("auto", "default")
    w.close()
    assert not any(_holds(tmp_path, kind) for kind in _RUNS)


# -- 2. a scope's own mode, either direction -----------------------------------------------------


def test_scope_manual_under_fleet_auto_holds_every_directive_change_for_that_scope_only(
    tmp_path: Path,
) -> None:
    world = {"fleet_level": "auto", "own": {"g_org": "manual"}}
    held = {kind: _holds(tmp_path, kind, **world) for kind in _RUNS}
    assert held == _HELD_IN_1_26
    # another scope in the same fleet follows the fleet: the hold seam reads this level
    w = _world(tmp_path / "web", **world)
    assert w.fleet.scope_automation("g_web") == ("auto", "fleet")
    w.close()
    assert not _holds(tmp_path / "web", "append", "g_web", **world)


def test_scope_auto_under_fleet_manual_holds_nothing_for_that_scope(tmp_path: Path) -> None:
    world = {"fleet_level": "manual", "own": {"g_org": "auto"}}
    assert not any(_holds(tmp_path, kind, **world) for kind in _RUNS)
    w = _world(tmp_path / "web", **world)
    assert w.fleet.scope_automation("g_web") == ("manual", "fleet")  # the others stay manual
    w.close()
    assert _holds(tmp_path / "web", "append", "g_web", **world)


def test_scope_supervised_holds_retires_and_supersedes_only(tmp_path: Path) -> None:
    world = {"fleet_level": "auto", "own": {"g_org": "supervised"}}
    held = {kind: _holds(tmp_path, kind, **world) for kind in _RUNS}
    assert held == {
        "append": False,
        "retire": True,
        "supersede": True,
        "own retire": True,
        "context": False,
        "decline": False,
    }
    w = _world(tmp_path / "applied", **world)
    w.propose(directive_answer(APPEND))
    assert NEW_RULE in [d.content for d in w.summaries.read("g_org").directives]
    w.close()


# -- 3. setting a mode replaces human_review -----------------------------------------------------


def _cli(tmp_path: Path, *argv: str) -> int:
    args = _build_parser().parse_args(["fleet", *argv])
    args.db = str(tmp_path / "strata.db")
    args.fleet_path = str(tmp_path / "fleet.yaml")
    return cli_fleet(args)


def _raw_org(tmp_path: Path) -> dict:
    raw = yaml.safe_load((tmp_path / "fleet.yaml").read_text(encoding="utf-8"))
    return next(s for s in raw["scopes"] if s["id"] == "g_org")


def test_setting_automation_on_a_human_review_scope_replaces_it_and_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    w = _world(tmp_path, review={"g_org": 1})
    capsys.readouterr()

    assert _cli(tmp_path, "set", "g_org", "automation", "auto") == 0
    out = capsys.readouterr().out
    assert "human_review" in out and "replace" in out
    assert _raw_org(tmp_path)["settings"] == {"automation": "auto"}

    fleet = FleetConfig.load(tmp_path / "fleet.yaml")
    assert fleet.scope_automation("g_org") == ("auto", "scope")
    w.fleet = fleet
    outcome = w.propose(directive_answer(APPEND))
    assert not _held(w, outcome.contribution_id)

    # unset: human_review: 1 decides again, exactly as before the set
    assert _cli(tmp_path, "set", "g_org", "automation", "--unset") == 0
    assert "settings" not in _raw_org(tmp_path)
    assert FleetConfig.load(tmp_path / "fleet.yaml").scope_automation("g_org") == (
        "manual",
        "human_review",
    )
    w.close()


@pytest.mark.parametrize(
    ("mode", "says"),
    [
        ("auto", "directive changes in this scope no longer wait for a person"),
        ("supervised", "new directives in this scope no longer wait for a person, only retires"),
    ],
)
def test_a_looser_mode_says_plainly_that_notes_no_longer_wait(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], mode: str, says: str
) -> None:
    w = _world(tmp_path, review={"g_org": 1})
    capsys.readouterr()
    assert _cli(tmp_path, "set", "g_org", "automation", mode) == 0
    out = capsys.readouterr().out
    assert f"scope g_org: automation {mode} replaces its human_review: 1; {says}" in out
    assert "unset automation to go back" in out
    w.close()


def test_a_stricter_or_equal_mode_keeps_the_plain_replace_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    w = _world(tmp_path, review={"g_org": 1})
    capsys.readouterr()
    assert _cli(tmp_path, "set", "g_org", "automation", "manual") == 0
    out = capsys.readouterr().out
    assert (
        "scope g_org: automation manual replaces its human_review: 1, which no longer decides "
        "what is held there (unset automation to go back to it)." in out
    )
    assert "no longer wait for a person" not in out
    w.close()


def test_a_scope_without_human_review_gets_no_replace_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    w = _world(tmp_path)
    capsys.readouterr()
    assert _cli(tmp_path, "set", "g_org", "automation", "manual") == 0
    assert "human_review" not in capsys.readouterr().out
    assert FleetConfig.load(tmp_path / "fleet.yaml").scope_automation("g_org") == (
        "manual",
        "scope",
    )
    w.close()


# -- 4. only the operator; invalid refused on write, ignored on load -----------------------------


def _set(value: object, scope_id: str = "g_org"):  # noqa: ANN202
    return parse_change("set_setting", {"scope_id": scope_id, "key": "automation", "value": value})


def test_the_operator_sets_it_and_the_act_is_recorded(tmp_path: Path) -> None:
    w = _world(tmp_path)
    result = apply_as_operator(w.fleet, w.store, _set("manual"))
    assert result.status == "applied" and result.act_id
    act = w.store.get_fleet_structure_act(result.act_id)
    assert act.change_type == "set_setting"
    assert act.after_topology["g_org"]["setting"] == {"key": "automation", "value": "manual"}
    views = {v["id"]: v["summary"] for v in structure_act_views(w.store, w.fleet)}
    assert "automation" in views[result.act_id] and "manual" in views[result.act_id]
    assert "word budget" not in views[result.act_id]
    w.close()


@pytest.mark.parametrize("proposer", ["g_org", "g_web"])
def test_a_scoped_actor_is_refused(tmp_path: Path, proposer: str) -> None:
    w = _world(tmp_path)
    with pytest.raises(FleetChangeError) as err:
        propose(w.fleet, w.store, _set("auto"), proposer=Actor(proposer))
    assert err.value.kind == "operator_only"
    assert "settings" not in _raw_org(tmp_path)
    assert w.store.list_fleet_change_proposals() == []
    w.close()


async def test_a_bound_session_is_refused_through_mcp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = _world(tmp_path)
    monkeypatch.setattr(mcp_server, "_AGENT_SCOPE", "g_org")
    monkeypatch.setattr(mcp_server, "_UNRESOLVED", False)
    monkeypatch.setattr(mcp_server, "_record_store", w.store)
    monkeypatch.setattr(mcp_server, "_load_fleet", lambda: w.fleet)
    monkeypatch.setattr(mcp_server, "_session_store", None)
    with pytest.raises(RuntimeError, match="Only the operator"):
        await mcp_server.strata_fleet_propose(
            "set_setting", json.dumps({"scope_id": "g_org", "key": "automation", "value": "auto"})
        )
    assert "settings" not in _raw_org(tmp_path)
    w.close()


def _http(tmp_path: Path) -> TestClient:
    settings = Settings(
        db_path=str(tmp_path / "strata.db"),
        summaries_dir=str(tmp_path / "summaries"),
        fleet_yaml_path=str(tmp_path / "fleet.yaml"),
        anthropic_api_key="test-key",
    )
    return TestClient(create_app(settings=settings))


def test_http_refuses_a_scoped_actor_and_applies_for_the_operator(tmp_path: Path) -> None:
    w = _world(tmp_path)
    body = {
        "change_type": "set_setting",
        "payload": {"scope_id": "g_org", "key": "automation", "value": "manual"},
    }
    with _http(tmp_path) as client:
        refused = client.post("/fleet/apply", json={**body, "as_scope": "g_org"})
        assert refused.status_code == 400
        assert "settings" not in _raw_org(tmp_path)
        bad = client.post(
            "/fleet/apply",
            json={**body, "payload": {**body["payload"], "value": "paranoid"}},
        )
        assert bad.status_code == 422
        assert "settings" not in _raw_org(tmp_path)
        assert client.post("/fleet/apply", json=body).status_code == 200
    assert _raw_org(tmp_path)["settings"] == {"automation": "manual"}
    w.close()


def test_the_cli_takes_no_scope_identity(tmp_path: Path) -> None:
    w = _world(tmp_path)
    with pytest.raises(SystemExit) as exc:
        _cli(tmp_path, "set", "g_org", "automation", "auto", "--as-scope", "g_org")
    assert exc.value.code != 0
    assert "settings" not in _raw_org(tmp_path)
    w.close()


@pytest.mark.parametrize("value", ["paranoid", "Manual", 1, True, ["auto"]])
def test_an_invalid_value_is_refused_on_write(tmp_path: Path, value: object) -> None:
    with pytest.raises(FleetChangeError) as err:
        _set(value)
    assert "auto, supervised, manual" in err.value.message


def test_the_cli_refuses_an_invalid_value(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    w = _world(tmp_path)
    assert _cli(tmp_path, "set", "g_org", "automation", "paranoid") == 1
    assert "auto, supervised, manual" in capsys.readouterr().err
    assert "settings" not in _raw_org(tmp_path)
    w.close()


@pytest.mark.parametrize("value", ["paranoid", "", 3, None, ["manual"]])
@pytest.mark.parametrize(
    ("review", "expected"),
    [(None, ("supervised", "fleet")), ({"g_org": 1}, ("manual", "human_review"))],
)
def test_an_invalid_value_on_load_warns_and_is_ignored(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    value: object,
    review: dict | None,
    expected: tuple[str, str],
) -> None:
    from strata.scope_settings import problems

    monkeypatch.setattr("strata.scope_settings._warned", set())
    with caplog.at_level(logging.WARNING):
        w = _world(tmp_path, "supervised", review=review, own={"g_org": value})
        assert w.fleet.scope_automation("g_org") == expected
    found = problems(w.fleet.get_scope("g_org"))
    assert len(found) == 1 and "automation" in found[0]
    assert any("g_org" in r.getMessage() and "automation" in r.getMessage() for r in caplog.records)
    w.close()


@pytest.mark.parametrize("value", ["paranoid", 3, None])
def test_load_alone_warns_once_about_an_invalid_value(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    value: object,
) -> None:
    from strata.scope_settings import problems

    w = _world(tmp_path, "supervised", own={"g_org": value})
    w.close()
    monkeypatch.setattr("strata.scope_settings._warned", set())
    caplog.clear()  # the world's own load already said it
    with caplog.at_level(logging.WARNING, logger="strata.scope_settings"):
        fleet = FleetConfig.load(tmp_path / "fleet.yaml")  # no mode is read here
        FleetConfig.load(tmp_path / "fleet.yaml")
    (sentence,) = problems(fleet.get_scope("g_org"))
    said = [r.getMessage() for r in caplog.records if r.name == "strata.scope_settings"]
    assert said == [f"fleet.yaml: {sentence}"]  # the same text, once
    assert fleet.get_scope("g_org").settings == {"automation": value}  # kept as written
    assert fleet.scope_automation("g_org") == ("supervised", "fleet")  # and ignored


def test_unsetting_a_scope_without_one_is_accepted(tmp_path: Path) -> None:
    w = _world(tmp_path)
    assert apply_as_operator(w.fleet, w.store, _set(None)).status == "applied"
    w.close()


# -- 5. every reader shows the mode and its source; the fleet line names the exceptions ----------


def test_the_fleet_line_names_the_exceptions(tmp_path: Path) -> None:
    w = _world(tmp_path, "manual", own={"g_web": "auto", "g_api": "supervised"})
    assert w.fleet.automation_line() == "manual, except 2 scopes (g_web: auto, g_api: supervised)"
    w.close()
    w = _world(tmp_path / "same", "manual")
    assert w.fleet.automation_line() == "manual"
    w.close()
    w = _world(tmp_path / "review", "supervised", review={"g_api": 1})
    assert w.fleet.automation_line() == "supervised, except 1 scope (g_api: manual)"
    w.close()


def test_fleet_show_gives_each_scope_its_mode_and_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    w = _world(tmp_path, "manual", review={"g_api": 1}, own={"g_web": "auto"})
    capsys.readouterr()
    assert _cli(tmp_path, "show") == 0
    lines = capsys.readouterr().out.splitlines()
    assert "automation: manual, except 1 scope (g_web: auto)" in lines
    assert "  g_web: auto (scope)" in lines
    assert "  g_api: manual (human_review)" in lines
    assert "  g_org: manual (fleet)" in lines
    w.close()


def _env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(tmp_path / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", str(tmp_path / "strata.db"))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(tmp_path / "summaries"))
    get_settings.cache_clear()


def test_status_and_stats_memory_name_the_exceptions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    w = _world(tmp_path, "manual", own={"g_web": "auto"})
    _env(tmp_path, monkeypatch)
    try:
        assert main(["status"]) == 0
        out = capsys.readouterr().out
        assert "Automation: manual, except 1 scope (g_web: auto)" in out
        assert main(["stats", "memory"]) == 0
        assert (
            "Fleet automation level: manual, except 1 scope (g_web: auto)"
            in capsys.readouterr().out
        )
        assert main(["stats", "memory", "--json"]) == 0
        report = json.loads(capsys.readouterr().out)
        assert report["automation"] == "manual"
        assert report["automation_by_scope"]["g_web"] == {"value": "auto", "source": "scope"}
        assert report["automation_by_scope"]["g_org"] == {"value": "manual", "source": "fleet"}
    finally:
        get_settings.cache_clear()
        w.close()


def test_the_scopes_api_gives_each_scope_its_mode_and_source(tmp_path: Path) -> None:
    w = _world(tmp_path, review={"g_api": 1}, own={"g_web": "supervised"})
    with _http(tmp_path) as client:
        body = client.get("/scopes").json()
    scopes = {s["id"]: s for s in body["scopes"]}
    assert scopes["g_web"]["effective_settings"]["automation"] == {
        "value": "supervised",
        "source": "scope",
    }
    assert scopes["g_api"]["effective_settings"]["automation"] == {
        "value": "manual",
        "source": "human_review",
    }
    assert scopes["g_org"]["effective_settings"]["automation"] == {
        "value": "auto",
        "source": "default",
    }
    assert body["automation"] == "auto"
    assert body["automation_line"] == "auto, except 2 scopes (g_web: supervised, g_api: manual)"
    w.close()


def test_the_digest_line_names_the_exceptions(tmp_path: Path) -> None:
    w = _world(tmp_path, "auto", own={"g_org": "manual"})
    text = digest.format_digest(digest.build_digest(w.store, w.fleet, w.summaries))
    assert "automation: auto, except 1 scope (g_org: manual)" in text.splitlines()
    w.close()
