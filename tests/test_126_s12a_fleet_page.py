"""S12a (#299): the Fleet page's read side, and the one skill list read from the skill folders."""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from strata.__main__ import main
from strata.app import create_app
from strata.console_guard import protect_console
from strata.fleet_config import FleetConfig
from strata.settings import get_settings
from strata.skill_folders import skill_list
from tests.test_console_graph_shell import _harbour, _node
from tests.test_fleet_changes import _FLEET

FLEET = _FLEET.replace(
    "  - id: g_a\n    name: A\n    stratum_id: s1\n",
    "  - id: g_a\n    name: A\n    stratum_id: s1\n"
    "    permitted_skills: [dev, gone]\n    default_skill: dev\n",
)


def _skill(root: Path, folder: str, file: str, description: str) -> None:
    where = root / ".claude" / "skills" / folder
    where.mkdir(parents=True)
    (where / file).write_text(
        f"---\nname: {folder}\ndescription: {description}\n---\nbody\n", encoding="utf-8"
    )


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    (tmp_path / "fleet.yaml").write_text(FLEET, encoding="utf-8")
    _skill(tmp_path, "dev", "SKILL.md", "Writes code.")
    _skill(tmp_path, "ops", "Skill.md", "Runs things.")
    (tmp_path / ".claude" / "skills" / "empty").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(tmp_path / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", str(tmp_path / "strata.db"))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(tmp_path / "summaries"))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def _expected() -> list[dict[str, Any]]:
    return [
        {"name": "dev", "description": "Writes code.", "on_disk": True,
         "scopes": ["g_a"], "default_in": ["g_a"]},
        {"name": "gone", "description": "", "on_disk": False,
         "scopes": ["g_a"], "default_in": []},
        {"name": "ops", "description": "Runs things.", "on_disk": True,
         "scopes": [], "default_in": []},
    ]  # fmt: skip


def test_the_route_lists_every_skill_once_with_its_defaults(project: Path) -> None:
    app = protect_console(create_app())
    with TestClient(app, base_url="http://127.0.0.1:8000") as http:
        answer = http.get("/skills").json()

    assert answer["skills"] == _expected()
    assert "g_root" in answer["any_skill"] and "g_a" not in answer["any_skill"]


def test_the_command_prints_the_same(project: Path, capsys: pytest.CaptureFixture) -> None:
    where = ["fleet", "--db", str(project / "strata.db"), "--fleet", str(project / "fleet.yaml")]

    assert main([*where, "skills", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["skills"] == _expected()
    assert main([*where, "skills"]) == 0
    out = capsys.readouterr().out
    assert "dev" in out and "not on disk" in out


OPEN = """
const answer = async (path) => {
  if (path === "/scopes") {
    const { strata, scopes, edges } = world;
    return { status: 200, body: { strata, scopes, edges, fleet_file_warning: null } };
  }
  if (path === "/skills") return { status: 200, body: { skills: world.skills, any_skill: [] } };
  if (path === "/fleet") {
    return { status: 200, body: { yaml: "scopes: []", etag: "e", path: "/p/fleet.yaml" } };
  }
  if (path === "/fleet/acts") return { status: 200, body: { acts: world.acts } };
  if (path === "/fleet/changes") return { status: 200, body: { changes: world.pending } };
  if (path === "/attention") {
    return { status: 200, body: { count: 0, items: [], judge_worded: [] } };
  }
  return { status: 404, body: { detail: "not in this test" } };
};
const page = require(DOM).open(UI, { answer });
let asked = 0;
globalThis.confirm = () => { asked += 1; return false; };
const link = () => page.all(".shell-nav button").find((b) => b.textContent === "Fleet");
await page.until(() => link(), "the Fleet link");
await page.click(link());
await page.until(() => page.all("textarea").length > 0 && page.all("[data-skill]").length > 0,
  "the page");
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_page_shows_skills_applied_changes_and_the_file_and_warns_before_losing_an_edit() -> (
    None
):
    skills = [{**row, "scopes": ["dock"], "default_in": ["dock"]} for row in _expected()[:2]]
    acts = [
        {"id": "a_1", "change_type": "rename", "approver_position": "operator", "events": [],
         "conflict_lines": ["Own directive X governs Y."]},
    ]  # fmt: skip
    pending = [{"id": "p_1", "change_type": "add_edge", "payload": {}, "flags": []}]

    out = _node(
        OPEN
        + """
        const text = page.root.textContent;
        const rows = page.all("[data-skill]").map((n) => n.textContent);
        await page.fire(page.one("textarea"), "input", { target: { value: "x" } });
        await page.fire(page.one("textarea"), "change", { target: { value: "x" } });
        await page.click(page.all(".shell-nav button")[0]);
        return { text, rows, asked, still: page.all("textarea").length };
        """,
        world={**_harbour(), "skills": skills, "acts": acts, "pending": pending},
    )

    dock = next(s["name"] for s in _harbour()["scopes"] if s["id"] == "dock")
    assert f"default in {dock}" in out["rows"][0] and "not on disk" in out["rows"][1]
    assert "Own directive X governs Y." in out["text"]
    assert "p_1" not in out["text"]  # an agent's request is in Needs you only
    assert (out["asked"], out["still"]) == (1, 1)


@pytest.mark.parametrize(
    ("front", "said"),
    [
        ("description: >-\n  Writes code\n  and tests.", "Writes code and tests."),
        ('description: "Quoted."', "Quoted."),
        ("description: [unclosed", ""),
        ("name: dev", ""),
    ],
)
def test_a_description_is_read_from_the_frontmatter(project: Path, front: str, said: str) -> None:
    path = project / ".claude" / "skills" / "dev" / "SKILL.md"
    path.write_text(f"---\n{front}\n---\nbody\n", encoding="utf-8")

    rows = skill_list(FleetConfig.load(project / "fleet.yaml"))["skills"]

    assert next(r["description"] for r in rows if r["name"] == "dev") == said


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_scopes_that_allow_any_skill_are_one_line_and_the_headings_are_sections() -> None:
    out = _node(
        OPEN.replace("any_skill: []", 'any_skill: ["company", "dock"]')
        + """
        const heads = page.all(".ds-section-head span").map((n) => n.textContent);
        return { text: page.root.textContent, heads, h1: page.all("h1").map((n) => n.textContent) };
        """,
        world={**_harbour(), "skills": _expected()[:1], "acts": [], "pending": []},
    )

    names = {s["id"]: s["name"] for s in _harbour()["scopes"]}
    assert f"{names['company']} and {names['dock']} allow any skill" in out["text"]
    for head in ("Scopes", "Skills", "Applied changes", "Fleet file"):
        assert head in out["heads"]
    assert "Edit fleet" not in out["h1"]
