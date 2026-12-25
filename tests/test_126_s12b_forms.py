"""S12b (#299): the Fleet page's forms. Each is checked (dry-run) before it is applied."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

import pytest

import strata
from strata.fleet_changes import parse_change
from tests.test_console_graph_shell import _node

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def _scope(scope_id: str, name: str, stratum: str, **more: Any) -> dict[str, Any]:
    return {
        "id": scope_id, "name": name, "stratum_id": stratum, "status": "active",
        "description": None, "permitted_skills": None, "default_skill": None,
        "effective_settings": {"summary_max_words": {"value": 500, "source": "default"}},
        **more,
    }  # fmt: skip


WORLD = {
    "strata": [{"id": "top", "name": "Company", "ordinal": 0},
               {"id": "low", "name": "Teams", "ordinal": 1}],
    "scopes": [_scope("hq", "Head office", "top"), _scope("dock", "Dock", "low"),
               _scope("yard", "Yard", "low", permitted_skills=["dev"], default_skill="dev")],
    "edges": [{"from_scope_id": "dock", "to_scope_id": "hq", "kind": "chain"},
              {"from_scope_id": "dock", "to_scope_id": "yard", "kind": "reference"}],
}  # fmt: skip

OPEN = """
const posted = [];
let reloaded = 0;
const answer = async (path, options) => {
  if (path === "/scopes") return { status: 200, body: { ...world, fleet_file_warning: null } };
  if (path === "/skills") {
    return { status: 200, body: { any_skill: [], skills: [
      { name: "dev", description: "", on_disk: true, scopes: ["yard"], default_in: ["yard"] },
      { name: "ops", description: "", on_disk: true, scopes: [], default_in: [] }] } };
  }
  if (path === "/fleet/dry-run") {
    posted.push(["check", JSON.parse(options.body)]);
    const body = { refused: world.refused || null, notices: world.notices || [] };
    return { status: 200, body };
  }
  if (path === "/fleet/apply") {
    posted.push(["apply", JSON.parse(options.body)]);
    return { status: 200, body: { status: "applied", notices: [] } };
  }
  if (path === "/fleet/reload") {
    reloaded += 1;
    return { status: 200, body: { scopes: 4, edges: 2, warning: world.warning || null,
      scope_ids: ["dock", "hq", "new_one", "yard"] } };
  }
  if (path === "/fleet") {
    return { status: 200, body: { yaml: "scopes: []", etag: "e", path: "/p/fleet.yaml" } };
  }
  if (path === "/fleet/acts") return { status: 200, body: { acts: [] } };
  if (path === "/attention") {
    return { status: 200, body: { count: 0, items: [], judge_worded: [] } };
  }
  return { status: 404, body: { detail: "not in this test" } };
};
const page = require(DOM).open(UI, { answer });
const link = () => page.all(".shell-nav button").find((b) => b.textContent === "Fleet");
await page.until(() => link(), "the Fleet link");
await page.click(link());
await page.until(() => page.all("[data-scope]").length > 0, "the scopes");
const open = async (scope, form) => {
  const where = scope ? `[data-scope="${scope}"] ` : "";
  await page.click(page.one(`${where}button[data-form="${form}"]`));
};
const type = async (field, value) => page.set(page.one(`dialog [data-field="${field}"] input`), value);
const pick = async (field, label) => page.click(
  page.all(`dialog [data-field="${field}"] button`).find((b) => b.textContent === label));
const submit = async () => {
  await page.fire(page.one("dialog form"), "submit");
};
const button = () => page.text('dialog button[type="submit"]');
"""  # noqa: E501


def _run(script: str, **more: Any) -> Any:  # noqa: ANN401
    return _node(OPEN + script, world={**WORLD, **more})


@pytest.mark.parametrize(
    ("scope", "form", "steps", "change_type", "payload"),
    [
        (None, "add", 'await type("id", "gate"); await type("name", "Gate");'
         'await pick("stratum_id", "Teams"); await pick("parent_id", "Head office");',
         "add_scope", {"id": "gate", "name": "Gate", "stratum_id": "low", "parent_id": "hq"}),
        ("dock", "rename", 'await type("name", "Quay");', "rename",
         {"scope_id": "dock", "name": "Quay"}),
        ("yard", "describe", 'await type("description", "Trucks.");', "describe",
         {"scope_id": "yard", "description": "Trucks."}),
        ("yard", "move", 'await pick("new_parent_id", "Head office");', "reparent",
         {"scope_id": "yard", "new_parent_id": "hq"}),
        ("yard", "connect", 'await pick("to", "Dock");', "add_edge",
         {"from": "yard", "to": "dock"}),
        ("dock", "disconnect", 'await pick("to", "Yard");', "remove_edge",
         {"from": "dock", "to": "yard"}),
        ("yard", "skills", 'await pick("permitted_skills", "ops");', "set_skills",
         {"scope_id": "yard", "permitted_skills": ["dev", "ops"], "default_skill": "dev"}),
        ("yard", "skills", 'await pick("any", "Any skill");', "set_skills",
         {"scope_id": "yard", "permitted_skills": None, "default_skill": "dev"}),
        ("dock", "layer", 'await pick("stratum_id", "Company");', "set_layer",
         {"scope_id": "dock", "stratum_id": "top"}),
        ("dock", "layer", 'await pick("stratum_id", "A new layer"); await type("new_id", "deep");'
         'await type("stratum_name", "Deep"); await type("stratum_ordinal", "2");', "set_layer",
         {"scope_id": "dock", "stratum_id": "deep", "stratum_name": "Deep", "stratum_ordinal": 2}),
        ("dock", "budget", 'await type("value", "900");', "set_setting",
         {"scope_id": "dock", "key": "summary_max_words", "value": 900}),
        ("dock", "budget", "", "set_setting",
         {"scope_id": "dock", "key": "summary_max_words", "value": None}),
        ("yard", "remove", "", "remove_scope", {"scope_id": "yard"}),
        (None, "automation", 'await pick("level", "supervised");', "set_automation",
         {"level": "supervised"}),
    ],
)  # fmt: skip
def test_a_form_checks_first_and_then_applies(
    scope: str | None, form: str, steps: str, change_type: str, payload: dict
) -> None:
    where = "null" if scope is None else f'"{scope}"'
    out = _run(
        f"""
        await open({where}, "{form}");
        {steps}
        const first = button();
        await submit();
        await page.until(() => posted.length === 1, "the check");
        const second = button();
        await submit();
        await page.until(() => page.all("dialog").length === 0, "the dialog closing");
        return {{ first, second, posted }};
        """
    )

    body = {"change_type": change_type, "payload": payload}
    assert (out["first"], out["second"]) == ("Check", "Apply")
    assert out["posted"] == [["check", body], ["apply", body]]
    parse_change(change_type, payload)  # the engine takes exactly this


def test_a_refused_change_says_why_and_cannot_be_applied() -> None:
    out = _run(
        """
        await open("yard", "remove");
        await submit();
        await page.until(() => posted.length === 1, "the check");
        return { text: page.text("dialog"), button: button() };
        """,
        refused="Scope 'yard' still has members.",
    )

    assert "still has members" in out["text"] and out["button"] == "Check"


def test_notices_are_shown_and_a_changed_field_is_checked_again() -> None:
    out = _run(
        """
        await open("dock", "rename");
        await type("name", "Yard");
        await submit();
        await page.until(() => posted.length === 1, "the check");
        const seen = page.text("dialog"), before = button();
        await type("name", "Yard 2");
        return { seen, before, after: button() };
        """,
        notices=["yard already has that name; the two will look alike."],
    )

    assert "look alike" in out["seen"]
    assert (out["before"], out["after"]) == ("Apply", "Check")


@pytest.mark.parametrize("warning", [None, "The fleet file does not load."])
def test_reload_now_says_what_appeared_or_why_it_failed(warning: str | None) -> None:
    out = _run(
        """
        await page.click(page.button("Reload now"));
        await page.until(() => reloaded === 1 && page.all("[data-reload]").length > 0, "it");
        return page.text("[data-reload]");
        """,
        warning=warning,
    )

    assert (warning or "new_one") in out


def test_the_budget_form_says_where_the_value_comes_from() -> None:
    out = _run('await open("dock", "budget"); return page.text("dialog");')

    assert "500" in out and "default" in out


def test_no_two_page_files_declare_the_same_name() -> None:
    """The Console's files share one global scope: a second function of a name replaces the first."""
    ui = Path(strata.__file__).parent / "_ui"
    declared: dict[str, list[str]] = {}
    for path in [*ui.glob("*.jsx"), *ui.glob("*.js")]:
        for name in re.findall(
            r"^(?:async )?(?:function|const|let|var|class) (\w+)", path.read_text("utf-8"), re.M
        ):
            declared.setdefault(name, []).append(path.name)

    assert {name: files for name, files in declared.items() if len(files) > 1} == {}
