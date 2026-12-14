"""Binding a skill: a line break in a permitted skill still binds, a reserved name binds with a
warning (spec 03a, sections 2 and 4)."""

# ruff: noqa: F811  (fixtures imported from test_doctor are used as parameters)
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from strata.fleet_config import FleetConfig
from strata.single_line import RESERVED_SKILLS, reserved_skill_warning

from .test_doctor import _clear_judge_key_env, _run_doctor, registered_project  # noqa: F401
from .test_mcp_server import _load_mcp_module, _make_db


def _fleet_with_skills(tmp_path: Path, skills: list[str]) -> Path:
    fleet = {
        "strata": [{"id": "L0", "name": "executive", "ordinal": 0}],
        "scopes": [
            {"id": "g_a", "name": "A", "stratum_id": "L0", "permitted_skills": skills},
        ],
        "edges": [],
    }
    path = tmp_path / "fleet.yaml"
    path.write_text(yaml.dump(fleet), encoding="utf-8")
    return path


async def _bind(tmp_path: Path, skill: str) -> dict:
    fleet_path = _fleet_with_skills(tmp_path, [skill])
    mod = _load_mcp_module(_make_db(tmp_path), str(tmp_path / "summaries"), str(fleet_path))
    fleet = FleetConfig.load(fleet_path)
    with (
        patch.object(mod, "_AGENT_SCOPE", ""),
        patch.object(mod, "_UNRESOLVED", True),
        patch.object(mod, "_STARTUP_ERRORS_BINDING", ["not bound"]),
        patch.object(mod, "_load_fleet", return_value=fleet),
    ):
        return await mod.strata_bind(scope_id="g_a", skill=skill)


@pytest.mark.parametrize("br", ["\n", "\r\n", "\x85", "\u2028", "\x00"])
async def test_a_permitted_skill_with_a_line_break_still_binds(tmp_path, br):
    skill = f"be{br}dev"
    result = await _bind(tmp_path, skill)
    assert result["scope_id"] == "g_a"
    assert result["skill"] == skill  # the check used the value as given
    assert result["label_note"] == "The skill was put on one line."


async def test_an_ordinary_skill_binds_with_the_result_it_has_today(tmp_path):
    result = await _bind(tmp_path, "be_dev_skill")
    assert "label_note" not in result
    assert "warning" not in result


@pytest.mark.parametrize(
    "name", ["operator", "Operator", "SCOPE-MANAGER", "mechanical-propagation"]
)
async def test_each_reserved_skill_name_binds_with_a_warning(tmp_path, name):
    result = await _bind(tmp_path, name)
    assert result["scope_id"] == "g_a"
    assert "can pass for the engine's" in result["warning"]


def test_the_reserved_names_are_the_three_the_engine_writes_under():
    assert {"operator", "scope-manager", "mechanical-propagation"} == RESERVED_SKILLS
    assert reserved_skill_warning("be_dev_skill") is None
    assert reserved_skill_warning(None) is None


def test_doctor_warns_about_a_reserved_skill_and_does_not_fail(
    registered_project, capsys, monkeypatch
):
    monkeypatch.setenv("STRATA_AGENT_SKILL", "Operator")
    rc, output = _run_doctor(capsys)
    assert rc == 0
    assert "Reserved skill name" in output
    assert "can pass for the engine's" in output


def test_doctor_has_no_reserved_skill_line_for_an_ordinary_skill(registered_project, capsys):
    rc, output = _run_doctor(capsys)
    assert rc == 0
    assert "Reserved skill name" not in output
