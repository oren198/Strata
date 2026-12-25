"""S12b (#299): rename a scope, set its skills, move it to another layer.

Operator only. The preview is the apply without the write. No judge is called.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from strata.__main__ import main
from strata.fleet_changes import (
    Actor,
    FleetChangeError,
    apply_as_operator,
    parse_change,
    preview_as_operator,
    propose,
)
from strata.fleet_config import FleetConfig
from strata.record_store import RecordStore
from strata.skill_folders import skill_list
from tests.test_fleet_changes import _FLEET, _world

NEW_TYPES = {
    "rename": {"scope_id": "g_a", "name": "Alpha"},
    "set_skills": {"scope_id": "g_a", "permitted_skills": ["dev"], "default_skill": "dev"},
    "set_layer": {
        "scope_id": "g_other",
        "stratum_id": "s3",
        "stratum_name": "Deep",
        "stratum_ordinal": 3,
    },
}


def _skill(root: Path, name: str) -> None:
    (root / ".claude" / "skills" / name).mkdir(parents=True)
    (root / ".claude" / "skills" / name / "SKILL.md").write_text("---\n---\n", encoding="utf-8")


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:  # noqa: ANN401
    monkeypatch.chdir(tmp_path)
    for name in ("dev", "ops"):
        _skill(tmp_path, name)
    fleet, store = _world(tmp_path)
    yield fleet, store, tmp_path / "fleet.yaml"
    store.close()


def _apply(world: Any, change_type: str, **payload: Any) -> Any:  # noqa: ANN401
    fleet, store, _ = world
    return apply_as_operator(fleet, store, parse_change(change_type, payload))


def test_rename(world: Any) -> None:
    result = _apply(world, "rename", scope_id="g_a", name="Alpha\nTeam")

    fleet, _store, path = world
    assert FleetConfig.load(path).get_scope("g_a").name == "Alpha Team"
    assert result.status == "applied" and result.act_id and result.backup
    assert any("name" in line for line in result.notices)


def test_set_skills_and_clear_them(world: Any) -> None:
    _apply(
        world, "set_skills", scope_id="g_a", permitted_skills=["dev", "ops"], default_skill="ops"
    )
    scope = FleetConfig.load(world[2]).get_scope("g_a")
    assert (scope.permitted_skills, scope.default_skill) == (["dev", "ops"], "ops")

    _apply(world, "set_skills", scope_id="g_a", permitted_skills=None, default_skill=None)
    scope = FleetConfig.load(world[2]).get_scope("g_a")
    assert (scope.permitted_skills, scope.default_skill) == (None, None)


def test_set_layer_creates_the_new_layer_in_the_same_change(world: Any) -> None:
    _apply(world, "set_layer", **NEW_TYPES["set_layer"])

    fleet = FleetConfig.load(world[2])
    assert fleet.get_scope("g_other").stratum_id == "s3"
    assert [(s.id, s.name, s.ordinal) for s in fleet.strata][-1] == ("s3", "Deep", 3)


@pytest.mark.parametrize(
    ("payload", "why"),
    [
        ({"scope_id": "g_a1", "stratum_id": "s3"}, "name"),
        (
            {"scope_id": "g_a1", "stratum_id": "s3", "stratum_name": "Deep", "stratum_ordinal": 2},
            "ordinal",
        ),
        (
            {"scope_id": "g_a1", "stratum_id": "s2", "stratum_name": "Deep", "stratum_ordinal": 3},
            "exists",
        ),
        ({"scope_id": "g_a1", "stratum_id": "s2"}, "already"),
        # g_a1 would no longer sit below its parent g_a
        ({"scope_id": "g_a1", "stratum_id": "s0"}, "edge"),
        # g_a would read g_b as its parent or child, not as a peer
        ({"scope_id": "g_a", "stratum_id": "s2"}, "edge"),
    ],
)
def test_set_layer_refusals_write_nothing(world: Any, payload: dict, why: str) -> None:
    before = world[2].read_bytes()

    with pytest.raises(Exception, match=why):
        _apply(world, "set_layer", **payload)

    assert world[2].read_bytes() == before


@pytest.mark.parametrize("change_type", NEW_TYPES)
def test_an_agent_may_not_propose_it(world: Any, change_type: str) -> None:
    fleet, store, path = world
    before = path.read_bytes()

    with pytest.raises(FleetChangeError, match="operator") as caught:
        propose(
            fleet,
            store,
            parse_change(change_type, NEW_TYPES[change_type]),
            proposer=Actor("g_root"),
        )

    assert caught.value.kind == "operator_only"
    assert path.read_bytes() == before and store.list_fleet_change_proposals() == []


@pytest.mark.parametrize("change_type", NEW_TYPES)
def test_the_preview_writes_nothing_and_agrees_with_the_apply(world: Any, change_type: str) -> None:
    fleet, store, path = world
    change = parse_change(change_type, NEW_TYPES[change_type])
    before = path.read_bytes()

    preview = preview_as_operator(fleet, change)

    assert path.read_bytes() == before and preview["refused"] is None
    assert list(preview["notices"]) == list(apply_as_operator(fleet, store, change).notices)


def test_the_preview_of_a_refused_change_says_why(world: Any) -> None:
    fleet, _store, path = world
    change = parse_change("remove_scope", {"scope_id": "g_a"})

    preview = preview_as_operator(fleet, change)

    with pytest.raises(Exception) as caught:  # noqa: PT011
        apply_as_operator(fleet, _store, change)
    assert preview["refused"] == caught.value.message


def test_the_commands(world: Any, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    where = ["fleet", "--db", str(tmp_path / "strata.db"), "--fleet", str(world[2])]

    assert main([*where, "rename", "g_a", "--name", "Alpha"]) == 0
    assert main([*where, "set-skills", "g_a", "--permitted", "dev,ops", "--default", "dev"]) == 0
    assert main([*where, "set-layer", "g_other", "s3", "--name", "Deep", "--ordinal", "3"]) == 0

    scope = FleetConfig.load(world[2]).get_scope("g_a")
    assert (scope.name, scope.permitted_skills, scope.default_skill) == (
        "Alpha",
        ["dev", "ops"],
        "dev",
    )
    with RecordStore(str(tmp_path / "strata.db")) as store:
        assert [a.change_type for a in store.list_fleet_structure_acts()] == [
            "rename",
            "set_skills",
            "set_layer",
        ]


LAYER = {"scope_id": "g_other", "stratum_id": "s3", "stratum_name": "Deep", "stratum_ordinal": 2}


def _skills(permitted: list[str] | None, default: str | None) -> dict[str, Any]:
    return {"scope_id": "g_a", "permitted_skills": permitted, "default_skill": default}


@pytest.mark.parametrize(
    ("change_type", "payload", "why"),
    [
        ("set_layer", LAYER, "ordinal"),
        ("set_layer", {**LAYER, "stratum_id": "s2"}, "already exists"),
        ("set_layer", {"scope_id": "g_a1", "stratum_id": "s2"}, "already in layer"),
        ("set_layer", {"scope_id": "g_a1", "stratum_id": "s0"}, "edge"),
        ("rename", {"scope_id": "g_none", "name": "N"}, "g_none"),
        ("set_skills", _skills(["dev"], "ops"), "ops"),
        ("set_skills", _skills([], None), "empty"),
    ],
)
def test_a_refused_preview_says_what_the_apply_says(
    world: Any, change_type: str, payload: dict, why: str
) -> None:
    fleet, store, path = world
    change = parse_change(change_type, payload)
    before = path.read_bytes()

    preview = preview_as_operator(fleet, change)

    with pytest.raises(Exception) as caught:  # noqa: PT011
        apply_as_operator(fleet, store, change)
    assert preview["refused"] == caught.value.message and why in preview["refused"]
    assert path.read_bytes() == before


def test_the_command_refuses_an_empty_skill_list(
    world: Any, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    where = ["fleet", "--db", str(tmp_path / "strata.db"), "--fleet", str(world[2])]
    before = world[2].read_bytes()

    assert main([*where, "set-skills", "g_a", "--permitted", ""]) == 1
    assert "empty" in capsys.readouterr().err and world[2].read_bytes() == before


def test_a_name_another_scope_has_is_warned_about_not_refused(world: Any) -> None:
    result = _apply(world, "rename", scope_id="g_a", name="b")

    assert FleetConfig.load(world[2]).get_scope("g_a").name == "b"
    (warning,) = result.notices
    assert "g_b" in warning and "name" in warning


@pytest.mark.parametrize("payload", [_skills(["dev", "nope"], None), _skills(None, "nope")])
def test_a_skill_without_a_folder_is_set_with_a_notice(world: Any, payload: dict) -> None:
    fleet, store, path = world
    change = parse_change("set_skills", payload)

    preview = preview_as_operator(fleet, change)
    result = apply_as_operator(fleet, store, change)

    said = "No skill folder for nope under .claude/skills; agents can still bind it by name."
    assert preview == {"refused": None, "notices": [said]}
    assert list(result.notices) == [said]
    scope = FleetConfig.load(path).get_scope("g_a")
    assert "nope" in [*(scope.permitted_skills or []), scope.default_skill]


@pytest.mark.parametrize("under", [".strata", "."])
def test_the_folders_are_those_of_the_fleet_files_project_wherever_it_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, under: str
) -> None:
    project = tmp_path / "project"
    (project / under).mkdir(parents=True, exist_ok=True)
    _skill(project, "dev")
    fleet_path = project / under / "fleet.yaml"
    fleet_path.write_text(_FLEET, encoding="utf-8")
    elsewhere = tmp_path / "elsewhere"
    _skill(elsewhere, "nope")
    monkeypatch.chdir(elsewhere)
    fleet = FleetConfig.load(fleet_path)

    assert [row["name"] for row in skill_list(fleet)["skills"]] == ["dev"]
    change = parse_change("set_skills", _skills(["dev"], "dev"))
    assert preview_as_operator(fleet, change) == {"refused": None, "notices": []}
