"""1.24.0 slice 5 (ADR 0020 D8): the fleet automation level. ``fleet.yaml`` ``automation:
auto | supervised | manual``; a scope's effective level is the STRICTER of it and its
``human_review``; ``supervised`` holds retire and supersede, never an addition."""

from __future__ import annotations

import ast
import logging
from pathlib import Path

import pytest
import yaml

from strata import review
from strata.fleet_config import FleetConfig
from strata.forgetting import retire_directive
from strata.record_store import ContributorRef
from tests.v121_126_support import NEW_RULE, TOKENS, World, directive_answer, write_fleet

RETIRE = [{"op": "retire", "id": "c_tokens", "changed_circumstance": "No longer so."}]
SUPERSEDE = [{"op": "supersede", "id": "c_tokens"}, {"op": "append"}]


def _world(tmp_path: Path, automation: object = None, levels: dict | None = None) -> World:
    w = World(tmp_path, levels)
    if automation is not None:
        path = tmp_path / "fleet.yaml"
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        raw["automation"] = automation
        path.write_text(yaml.dump(raw), encoding="utf-8")
        w.fleet = FleetConfig.load(path)
    return w


def _held(w: World, contribution_id: str) -> str:
    judgment = w.store.get_judgment(contribution_id)
    return judgment.disposition or "none"


# -- the setting ---------------------------------------------------------------------------------


def test_absent_means_auto(tmp_path: Path) -> None:
    w = _world(tmp_path)
    assert w.fleet.automation == "auto"
    assert w.fleet.effective_automation("g_org") == "auto"
    w.close()


@pytest.mark.parametrize("value", ["auto", "supervised", "manual"])
def test_the_three_values_load(tmp_path: Path, value: str) -> None:
    w = _world(tmp_path, value)
    assert w.fleet.automation == value
    w.close()


@pytest.mark.parametrize("value", ["paranoid", "", 3, None, ["auto"]])
def test_an_unknown_value_warns_and_falls_back_to_auto_never_a_load_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, value: object
) -> None:
    write_fleet(tmp_path)
    path = tmp_path / "fleet.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["automation"] = value
    path.write_text(yaml.dump(raw), encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        fleet = FleetConfig.load(path)
    assert fleet.automation == "auto"
    assert any("automation" in r.getMessage() for r in caplog.records)


# -- the stricter of the fleet level and the scope's human_review ----------------------------------


@pytest.mark.parametrize(
    ("fleet_level", "review_level", "expected"),
    [
        ("auto", 0, "auto"),
        ("supervised", 0, "supervised"),
        ("manual", 0, "manual"),
        ("auto", 1, "manual"),  # the scope is stricter than the fleet
        ("supervised", 1, "manual"),
        ("manual", 1, "manual"),
    ],
)
def test_the_effective_level_is_the_stricter_of_the_two(
    tmp_path: Path, fleet_level: str, review_level: int, expected: str
) -> None:
    w = _world(tmp_path, fleet_level, {"g_org": review_level})
    assert w.fleet.effective_automation("g_org") == expected
    # a scope with no human_review of its own follows the fleet
    assert w.fleet.effective_automation("g_web") == fleet_level
    w.close()


# -- supervised holds retire and supersede, never an addition -------------------------------------


def test_the_control_auto_applies_a_judge_retire(tmp_path: Path) -> None:
    w = _world(tmp_path, "auto")
    outcome = w.propose(directive_answer(RETIRE), supersedes="c_tokens")
    assert "c_tokens" not in w.org_ids() and _held(w, outcome.contribution_id) != "held"
    w.close()


def test_supervised_holds_a_judge_retire(tmp_path: Path) -> None:
    w = _world(tmp_path, "supervised")
    outcome = w.propose(directive_answer(RETIRE), supersedes="c_tokens")
    assert "c_tokens" in w.org_ids()  # still binding
    assert _held(w, outcome.contribution_id) == "held"
    assert review.list_held(record_store=w.store).count == 1
    w.close()


def test_supervised_holds_a_judge_supersede(tmp_path: Path) -> None:
    w = _world(tmp_path, "supervised")
    outcome = w.propose(directive_answer(SUPERSEDE), supersedes="c_tokens")
    assert "c_tokens" in w.org_ids() and NEW_RULE not in w.binding_contents("g_web")
    assert _held(w, outcome.contribution_id) == "held"
    w.close()


def test_supervised_still_applies_an_addition(tmp_path: Path) -> None:
    w = _world(tmp_path, "supervised")
    outcome = w.propose(directive_answer([{"op": "append"}]))
    assert NEW_RULE in [d.content for d in w.summaries.read("g_org").directives]
    assert _held(w, outcome.contribution_id) != "held"
    assert review.list_held(record_store=w.store).count == 0
    w.close()


def test_supervised_holds_a_bound_sessions_own_retire(tmp_path: Path) -> None:
    w = _world(tmp_path, "supervised")
    actor = ContributorRef(scope_id="g_org", skill=None, session_id="s_org", ts="t")
    result = retire_directive("g_org", "c_tokens", "currency", "No longer so.", actor, **w.kw())
    assert "c_tokens" in w.org_ids()  # the directive keeps binding
    assert getattr(result, "disposition", None) == "held"
    assert review.list_held(record_store=w.store).count == 1
    w.close()


def test_auto_lets_a_bound_sessions_retire_through(tmp_path: Path) -> None:
    w = _world(tmp_path, "auto")
    actor = ContributorRef(scope_id="g_org", skill=None, session_id="s_org", ts="t")
    retire_directive("g_org", "c_tokens", "currency", "No longer so.", actor, **w.kw())
    assert "c_tokens" not in w.org_ids()
    w.close()


def test_manual_is_level_one_it_holds_an_addition_too(tmp_path: Path) -> None:
    w = _world(tmp_path, "manual")
    outcome = w.propose(directive_answer([{"op": "append"}]))
    assert NEW_RULE not in [d.content for d in w.summaries.read("g_org").directives]
    assert _held(w, outcome.contribution_id) == "held"
    w.close()


def test_a_scope_with_human_review_one_holds_even_in_an_auto_fleet(tmp_path: Path) -> None:
    w = _world(tmp_path, "auto", {"g_org": 1})
    outcome = w.propose(directive_answer([{"op": "append"}]))
    assert _held(w, outcome.contribution_id) == "held"
    w.close()


def test_the_stricter_of_rule_is_what_holds_it_a_supervised_scope_with_review_one_holds_adds(
    tmp_path: Path,
) -> None:
    """Mutation target: with the stricter-of rule removed (the fleet level alone decides) this
    scope would be supervised and let the addition through."""
    w = _world(tmp_path, "supervised", {"g_org": 1})
    outcome = w.propose(directive_answer([{"op": "append"}]))
    assert _held(w, outcome.contribution_id) == "held"
    w.close()


# -- approving what supervised held ---------------------------------------------------------------


def test_the_operator_approves_a_held_supervised_retire(tmp_path: Path) -> None:
    w = _world(tmp_path, "supervised")
    outcome = w.propose(directive_answer(RETIRE), supersedes="c_tokens")
    review.approve(outcome.contribution_id, operator="oren", **w.kw())
    assert "c_tokens" not in w.org_ids()
    assert TOKENS not in w.binding_contents("g_web")
    w.close()


# -- the editing path: the existing fleet-change flow ---------------------------------------------


def test_set_automation_is_a_fleet_change_only_the_operator_applies(tmp_path: Path) -> None:
    from strata.fleet_changes import (
        Actor,
        FleetChangeError,
        apply_as_operator,
        parse_change,
        propose,
    )

    w = _world(tmp_path)
    change = parse_change("set_automation", {"level": "supervised"})
    pending = propose(w.fleet, w.store, change, proposer=Actor("g_org"))
    assert pending.status == "pending"  # a scope cannot apply a fleet-wide change
    assert FleetConfig.load(tmp_path / "fleet.yaml").automation == "auto"
    apply_as_operator(w.fleet, w.store, change)
    assert FleetConfig.load(tmp_path / "fleet.yaml").automation == "supervised"
    with pytest.raises(FleetChangeError):
        parse_change("set_automation", {"level": "paranoid"})
    with pytest.raises(FleetChangeError):
        parse_change("set_automation", {"level": "auto", "scope_id": "g_org"})
    w.close()


def test_strata_fleet_show_prints_the_level_and_each_scopes_effective_level(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from strata.__main__ import main

    w = _world(tmp_path, "supervised", {"g_api": 1})
    monkeypatch.chdir(tmp_path)
    assert (
        main(
            [
                "fleet",
                "--db",
                str(tmp_path / "strata.db"),
                "--fleet",
                str(tmp_path / "fleet.yaml"),
                "show",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "automation: supervised" in out
    assert "g_api" in out and "manual" in out and "g_web" in out
    w.close()


# -- the operator stratum is never written by an automatic path -----------------------------------


def test_no_automatic_path_writes_the_operator_stratum() -> None:
    """Every call to the operator-act writer lives in operator.py (the operator's own door)."""
    src = Path(__file__).resolve().parents[1] / "src" / "strata"
    callers = []
    for path in sorted(src.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "append_operator_act"
            ):
                callers.append(path.relative_to(src).as_posix())
    assert callers and set(callers) == {"operator.py"}, callers
    operator_entry_points = {
        "operator_publish",
        "operator_supersede",
        "operator_retire",
        "operator_retire_item",
        "operator_supersede_item",
    }
    engine_modules = ("scope_manager.py", "forgetting.py", "review.py", "notices.py", "pending.py")
    for name in engine_modules:
        text = (src / name).read_text(encoding="utf-8")
        for entry in operator_entry_points:
            assert f"{entry}(" not in text, f"{name} calls {entry}"


def test_stats_memory_shows_the_level(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from strata.__main__ import main
    from strata.settings import get_settings

    w = _world(tmp_path, "supervised")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(tmp_path / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", str(tmp_path / "strata.db"))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(tmp_path / "summaries"))
    get_settings.cache_clear()
    assert main(["stats", "memory"]) == 0
    assert "Fleet automation level: supervised" in capsys.readouterr().out
    assert main(["stats", "memory", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["automation"] == "supervised"
    w.close()
