"""The Console's graph page, its top bar and its panel (issue #288).

The page's own files run in Node: tests/console_dom.js gives React a DOM to draw into, and each test
clicks, focuses, drags and reads what is there. No browser and no network, so what depends on a
browser's layout (the top bar at 390 px, colours on screen) is checked by eye instead. The fleet of
40 scopes is invented: tests/fixtures/console_40_scopes.yaml.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

import strata
from strata.app import create_app
from strata.settings import Settings
from strata.summary_store import Directive, ScopeSummary, SummaryStore

UI = Path(strata.__file__).resolve().parent / "_ui"
TESTS = Path(__file__).resolve().parent
FORTY = TESTS / "fixtures" / "console_40_scopes.yaml"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def _node(script: str, **data: Any) -> Any:
    """Runs `script`, the body of an async function with `data` as its variables."""
    names = ", ".join(data)
    harness = f"""
const {{ {names} }} = JSON.parse(require("fs").readFileSync(0, "utf8"));
const UI = {json.dumps(str(UI) + "/")};
const DOM = {json.dumps(str(TESTS / "console_dom.js"))};
(async () => {{ {script} }})().then(
  (out) => {{ process.stdout.write(JSON.stringify(out), () => process.exit(0)); }},
  (err) => {{ process.stderr.write(String(err.stack), () => process.exit(1)); }},
);
"""
    out = subprocess.run(  # noqa: S603
        ["node", "-e", harness],  # noqa: S607
        input=json.dumps(data),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _ago(days: float) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).isoformat()


def _directive(n: int, subject: str | None = None) -> dict[str, Any]:
    return {"id": f"c_{n}", "subject": subject, "content": f"Rule number {n}."}


def _harbour() -> dict[str, Any]:
    """Four scopes in two lanes: a parent, two children, and one child that reads the other."""
    names = {
        "company": ("Harbour Freight", "top"),
        "dock": ("Dock", "teams"),
        "night": ("Night shift", "teams"),
        "office": ("Office", "teams"),
    }
    return {
        "strata": [{"id": "top", "name": "Company"}, {"id": "teams", "name": "Teams"}],
        "scopes": [
            {"id": i, "name": name, "stratum_id": lane, "description": f"What {name} is for."}
            for i, (name, lane) in names.items()
        ],
        "edges": [
            {"from_scope_id": "dock", "to_scope_id": "company", "kind": "chain"},
            {"from_scope_id": "office", "to_scope_id": "company", "kind": "chain"},
            {"from_scope_id": "night", "to_scope_id": "dock", "kind": "chain"},
            {"from_scope_id": "office", "to_scope_id": "dock", "kind": "reference"},
        ],
        "summaries": {
            "company": {
                "version": 7,
                "directives": [_directive(1, "Speed"), _directive(2), _directive(3), _directive(4)],
                "context": "One note.\n\nAnother note.",
            },
            "dock": {"version": 2, "directives": [_directive(5, "Gate 3")], "context": ""},
            "night": {"version": 1, "directives": [], "context": "Only a note."},
            "office": {"version": 0, "directives": [], "context": ""},
        },
        "learned": {"company": _ago(0.1), "dock": _ago(12), "night": _ago(70), "office": None},
    }


# Opens the Console on `world`. `world.refuse` and `world.down` can be changed while it is open.
OPEN = """
const answer = async (path, options) => {
  if (world.down) throw new Error("Failed to fetch");
  if (world.refuse) {
    return { status: 403, body: { detail: { error: "refused", detail: world.refuse } } };
  }
  if (world.hold) await new Promise(() => {});
  if (path === "/scopes") {
    const { strata, scopes, edges } = world;
    return { status: 200, body: { strata, scopes, edges, fleet_file_warning: null } };
  }
  if (path === "/staleness") {
    if (world.stale_fails) return { status: 500, body: {} };
    return { status: 200, body: { window_days: 30, scopes: world.scopes.map((s) => ({
      scope_id: s.id, summary_version: (world.summaries[s.id] || { version: 0 }).version,
      last_accepted_contribution_at: (world.learned || {})[s.id] || null,
    })) } };
  }
  const scope = /^\\/scopes\\/(\\w+)\\/summary$/.exec(path);
  if (scope && (world.unreadable || []).includes(scope[1])) return { status: 500, body: {} };
  if (scope) {
    const none = { version: 0, directives: [], context: "", exists: false };
    const held = world.summaries[scope[1]] || none;
    return { status: 200, body: { scope_id: scope[1], exists: true, ...held } };
  }
  return { status: 404, body: { detail: "not in this test" } };
};
const page = require(DOM).open(UI, { answer, ...options });
const node = (id) => page.one(`.graph-node[data-scope="${id}"]`);
const counted = () => !page.all(".graph-under").some((t) => t.textContent === "…");
const drawn = (n) => page.all(".graph-node").length === n;
const settled = (n) => page.until(() => drawn(n) && counted(), "the graph with its counts");
"""


def _console(world: dict[str, Any], script: str, **options: Any) -> Any:
    return _node(OPEN + script, world=world, options=options)


@pytest.fixture
def harbour() -> dict[str, Any]:
    return _harbour()


@pytest.fixture
def forty() -> dict[str, Any]:
    fleet = yaml.safe_load(FORTY.read_text("utf-8"))
    assert len(fleet["scopes"]) == 40
    return {
        "strata": fleet["strata"],
        "scopes": fleet["scopes"],
        "edges": [
            {
                "from_scope_id": e["from"],
                "to_scope_id": e["to"],
                "kind": e.get("kind", "chain"),
            }
            for e in fleet["edges"]
        ],
        "summaries": {
            s["id"]: {
                "version": 1,
                "directives": [_directive(n) for n in range(i % 23)],
                "context": "x",
            }
            for i, s in enumerate(fleet["scopes"])
        },
        "learned": {s["id"]: _ago(i * 3) for i, s in enumerate(fleet["scopes"])},
    }


# -- the drawing -----------------------------------------------------------------------------------


def test_the_graph_has_a_lane_per_layer_and_counts_above_it(harbour: dict[str, Any]) -> None:
    out = _console(
        harbour,
        """await settled(4);
        return {
          lanes: page.all(".graph-lane title").map((t) => t.textContent),
          counts: page.text(".graph-counts"),
          colours: page.all(".graph-circle").map((c) => c.getAttribute("fill")),
          errors: page.errors,
        };""",
    )
    assert out["lanes"] == ["Company", "Teams"]
    assert out["counts"] == "2 layers · 4 scopes · 4 connections"
    assert len(set(out["colours"])) == 4
    assert out["errors"] == []


def test_arrows_point_the_way_knowledge_flows_and_the_key_says_so(harbour: dict[str, Any]) -> None:
    out = _console(
        harbour,
        """await settled(4);
        return {
          arrows: page.all(".graph-edge").map((e) => [
            e.getAttribute("data-from"), e.getAttribute("data-to"),
            e.matches(".graph-edge-reference"), e.getAttribute("marker-end"),
          ]),
          key: page.text(".graph-key"),
        };""",
    )
    arrow = "url(#graph-arrow)"
    assert out["arrows"] == [
        ["company", "dock", False, arrow],
        ["company", "office", False, arrow],
        ["dock", "night", False, arrow],
        ["dock", "office", True, arrow],  # the dock publishes and the office reads it
    ]
    assert "Arrow: directives flow down." in out["key"]
    assert "Dotted arrow: a publication and who reads it." in out["key"]


def test_a_dragged_scope_follows_the_pointer_then_settles_without_opening(
    harbour: dict[str, Any],
) -> None:
    out = _console(
        harbour,
        """await settled(4);
        const at = () => node("dock").getAttribute("transform");
        const before = at();
        const mouse = { pointerType: "mouse" };
        await page.fire(node("dock"), "pointerdown", { ...mouse, clientX: 400, clientY: 400 });
        await page.fire(node("dock"), "pointermove", { ...mouse, clientX: 300, clientY: 420 });
        await page.fire(node("dock"), "pointermove", { ...mouse, clientX: 200, clientY: 430 });
        const held = at();
        await page.fire(node("dock"), "pointerup", mouse);
        await page.fire(node("dock"), "click");
        await page.wait(50);
        return { before, held, after: at(), panel: page.all(".ds-panel").length };""",
    )
    assert out["held"] != out["before"]
    assert out["held"].startswith("translate(200,")
    assert out["after"] != out["before"], "the scope went back to where it was"
    assert out["panel"] == 0, "the end of a drag opened the panel"


def test_the_layout_button_opens_the_sliders_and_they_move_the_scopes(
    harbour: dict[str, Any],
) -> None:
    out = _console(
        harbour,
        """await settled(4);
        const places = () => page.all(".graph-node").map((n) => n.getAttribute("transform")).join();
        const closed = page.all("input").filter((i) => i.getAttribute("type") === "range").length;
        await page.click(page.button("Layout"));
        const [repulsion, length] = page.all(".graph-layout input");
        const first = places();
        await page.set(repulsion, "1800");
        await page.wait(50);
        const second = places();
        await page.set(length, "240");
        await page.wait(50);
        return {
          closed, labels: page.all(".graph-layout label").map((l) => l.textContent),
          moved: [first !== second, second !== places()],
          saved: JSON.parse(page.stored["strata.ui.prefs"]),
        };""",
    )
    assert out["closed"] == 0
    assert out["labels"] == ["Repulsion", "Edge length"]
    assert out["moved"] == [True, True]
    assert (out["saved"]["graph_charge"], out["saved"]["graph_link_distance"]) == (1800, 240)


# -- the lenses ------------------------------------------------------------------------------------

LENS = """
const look = () => page.all(".graph-node").map((n) => ({
  id: n.getAttribute("data-scope"),
  under: n.querySelectorAll(".graph-under").map((t) => t.textContent).join(" · "),
  fill: Number(n.querySelector(".graph-circle").getAttribute("fill-opacity")),
  dashed: n.querySelector(".graph-circle").matches(".graph-bare"),
}));
"""


def test_the_knowledge_lens_counts_what_each_scope_holds(harbour: dict[str, Any]) -> None:
    out = _console(harbour, LENS + "await settled(4); return look();")
    under = {row["id"]: row["under"] for row in out}
    assert under == {
        "company": "4 directives · 2 notes",
        "dock": "1 directive · 0 notes",
        "night": "0 directives · 1 note",
        "office": "nothing yet",
    }
    assert [row["id"] for row in out if row["dashed"]] == ["office"]


def test_the_activity_lens_fades_with_time_since_the_scope_last_learned(
    harbour: dict[str, Any],
) -> None:
    out = _console(
        harbour,
        LENS
        + """await settled(4);
        const knowledge = look(), key = page.text(".graph-key");
        await page.click(page.button("Activity"));
        return { knowledge, activity: look(), keys: [key, page.text(".graph-key")] };""",
    )
    knowledge = {row["id"]: row for row in out["knowledge"]}
    activity = {row["id"]: row for row in out["activity"]}
    assert activity["company"]["under"].startswith("learned ")
    assert activity["office"]["under"] == "never learned"
    fills = [activity[i]["fill"] for i in ("company", "dock", "night", "office")]
    assert fills == sorted(fills, reverse=True) and len(set(fills)) == 4
    # The lenses don't only change a label: every circle is filled differently.
    assert all(abs(activity[i]["fill"] - knowledge[i]["fill"]) > 0.03 for i in activity)
    assert out["keys"][0] != out["keys"][1]


def test_a_count_that_cannot_be_read_shows_no_number(harbour: dict[str, Any]) -> None:
    harbour["unreadable"] = ["dock"]
    out = _console(
        harbour,
        LENS
        + """await settled(4);
        const graph = look();
        await page.click(page.button("List"));
        const cells = (r) => r.querySelectorAll("td").map((d) => d.textContent);
        return { graph, row: page.all("tbody tr").map(cells) };""",
    )
    assert {r["id"]: r["under"] for r in out["graph"]}["dock"] == "could not be read"
    dock = next(row for row in out["row"] if row[0].strip() == "Dock")
    assert dock[2:4] == ["could not be read", "could not be read"]


def test_each_summary_is_read_once_until_it_changes(harbour: dict[str, Any]) -> None:
    out = _console(
        harbour,
        """await settled(4);
        const read = (id) => page.asked.filter((u) => u.endsWith(`/${id}/summary`)).length;
        const reads = () => Object.fromEntries(world.scopes.map((s) => [s.id, read(s.id)]));
        for (const id of ["company", "dock"]) await page.tabTo(node(id));
        await page.wait(100);
        const first = reads();
        world.summaries.dock = { version: 3, directives: [], context: "Changed." };
        await page.until(() => node("dock").textContent.includes("0 directives"), "the new count");
        await page.wait(100);
        const route = (u) => u.replace(/^.*:8000/, "").replace(/scopes\\/\\w+/, "scopes/ID");
        return { first, second: reads(), routes: [...new Set(page.asked.map(route))] };""",
        pollMs=20,
    )
    assert out["first"] == {"company": 1, "dock": 1, "night": 1, "office": 1}
    assert out["second"] == {"company": 1, "dock": 2, "night": 1, "office": 1}
    assert set(out["routes"]) == {"/scopes", "/staleness", "/scopes/ID/summary", "/attention"}


# -- the preview -----------------------------------------------------------------------------------


def test_the_preview_opens_on_hover_on_keyboard_focus_and_on_a_long_press(
    harbour: dict[str, Any],
) -> None:
    out = _console(
        harbour,
        """await settled(4);
        const shown = () => page.all(".graph-preview").map((p) => p.textContent)[0] || null;
        const out = {};
        await page.hover(page.one(".graph-frame"), node("company"));
        out.hover = shown();
        const preview = page.one(".graph-preview").getAttribute("id");
        out.described = node("company").getAttribute("aria-describedby") === preview;
        await page.hover(node("company"), page.one(".graph-frame"));
        out.left = shown();
        await page.tabTo(node("dock"));
        out.focus = shown();
        await page.fire(node("dock"), "keydown", { key: "Escape" });
        out.escaped = shown();
        const finger = { pointerType: "touch", clientX: 10, clientY: 10 };
        await page.fire(node("night"), "pointerdown", finger);
        out.early = shown();
        await page.wait(600);
        await page.fire(node("night"), "pointerup", finger);
        await page.fire(node("night"), "click");
        out.pressed = shown();
        out.panel = page.all(".ds-panel").length;
        await page.fire(page.one(".graph-counts"), "pointerdown", finger);
        out.elsewhere = shown();
        return out;""",
    )
    assert out["hover"].strip().startswith("Harbour Freight")
    assert "What Harbour Freight is for." in out["hover"]
    assert "4 directives · 2 notes" in out["hover"]
    assert "Speed: Rule number 1." in out["hover"]
    assert "Rule number 3." in out["hover"] and "Rule number 4." not in out["hover"]
    assert "and 1 more" in out["hover"]
    assert out["described"]
    assert out["focus"].strip().startswith("Dock") and "Gate 3: Rule number 5." in out["focus"]
    assert out["pressed"].strip().startswith("Night shift")
    assert out["panel"] == 0, "a long press opened the panel too"
    assert [out[k] for k in ("left", "escaped", "early", "elsewhere")] == [None] * 4


# -- the panel -------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["click", "Enter", " "])
def test_a_scope_opens_in_the_panel_and_clear_closes_it(harbour: dict[str, Any], how: str) -> None:
    out = _console(
        harbour,
        f"""await settled(4);
        const how = {json.dumps(how)};
        if (how === "click") await page.click(node("dock"));
        else await page.fire(node("dock"), "keydown", {{ key: how }});
        const out = {{
          title: page.text(".ds-panel .ds-title"), row: page.all(".ds-panel .ds-tabs").length,
          tabs: page.all('[role="tab"]').length, chosen: node("dock").matches(".graph-chosen"),
          lit: page.all(".graph-lit").length,
        }};
        await page.click(page.button("Clear"));
        out.after = page.all(".ds-panel").length;
        out.clear = page.all("button").some((b) => b.textContent === "Clear");
        return out;""",
    )
    assert out == {
        "title": "Dock",
        "row": 1,
        "tabs": 0,
        "chosen": True,
        "lit": 3,
        "after": 0,
        "clear": False,
    }


def test_the_panel_leads_to_todays_scope_page_and_summary(harbour: dict[str, Any]) -> None:
    out = _console(
        harbour,
        """await settled(4);
        await page.click(node("dock"));
        await page.click(page.button("Show summary"));
        await page.wait(50);
        const summary = page.root.textContent.includes("Rule number 5.");
        await page.click(page.all("button").filter((b) => b.textContent === "Close").pop());
        await page.click(page.button("Open scope page"));
        await page.wait(50);
        const scope = page.text(".shell-main");
        await page.click(page.button("Back to graph"));
        await page.wait(50);
        const count = (selector) => page.all(selector).length;
        return { summary, scope, graph: count(".graph-node"), panel: count(".ds-panel") };""",
    )
    assert out["summary"]
    assert "Scope page" in out["scope"] and "Rule number 5." in out["scope"]
    assert out["graph"] == 4
    assert out["panel"] == 0


def test_a_link_never_inherits_what_was_picked_before(harbour: dict[str, Any]) -> None:
    out = _console(
        harbour,
        """await settled(4);
        const plain = () => ({
          panel: page.all(".ds-panel").length, sliders: page.all(".graph-layout").length,
          pressed: page.all('[aria-pressed="true"]').map((b) => b.textContent),
        });
        const first = plain();
        const pick = async () => {
          await page.click(page.button("Activity"));
          await page.click(page.button("Layout"));
          await page.click(node("dock"));
        };
        await pick();
        const picked = plain();
        await page.click(page.button("Settings"));
        await page.click(page.button("Graph"));
        const back = plain();
        await pick();
        await page.click(page.button("Graph"));
        return { first, picked, back, again: plain() };""",
    )
    assert out["picked"] == {"panel": 1, "sliders": 1, "pressed": ["Graph", "Activity"]}
    assert out["first"] == {"panel": 0, "sliders": 0, "pressed": ["Graph", "Knowledge"]}
    assert out["back"] == out["again"] == out["first"]


# -- the list --------------------------------------------------------------------------------------


def test_the_list_is_nested_under_the_parent(harbour: dict[str, Any]) -> None:
    out = _console(
        harbour,
        """await settled(4);
        await page.click(page.button("List"));
        const out = {
          head: page.all("th").map((h) => h.textContent),
          rows: page.all("tbody tr").map(
            (r) => r.querySelectorAll("td").map((d) => d.textContent.trim())),
          depth: page.all(".graph-depth").map(
            (d) => /graph-depth-(\\d)/.exec(d.getAttribute("class"))[1]).join(""),
        };
        await page.click(page.button("Night shift"));
        out.panel = page.text(".ds-panel .ds-title");
        return out;""",
    )
    assert out["head"] == ["Scope", "Layer", "Directives", "Notes", "Last learned"]
    assert [row[:4] for row in out["rows"]] == [
        ["Harbour Freight", "Company", "4", "2"],
        ["Dock", "Teams", "1", "0"],
        ["Night shift", "Teams", "0", "1"],
        ["Office", "Teams", "0", "0"],
    ]
    assert out["depth"] == "0121"
    assert out["rows"][3][4] == "never"
    assert out["panel"] == "Night shift"


# -- the top bar -----------------------------------------------------------------------------------

EARLIER = [
    "Turned down",
    "Freshness",
    "Record",
    "View as",
    "Publications",
    "Fleet changes",
    "Judge usage",
    "Held",
    "Edit fleet",
]


def test_the_top_bar_links_only_pages_that_exist(harbour: dict[str, Any]) -> None:
    out = _console(
        harbour,
        """await settled(4);
        const search = page.one(".shell-search");
        const menu = page.one("#earlier-pages"), opener = page.all(".shell-menu button")[0];
        const closed = menu.hasAttribute("hidden");
        await page.click(opener);
        const opened = !menu.hasAttribute("hidden");
        await page.fire(opener, "keydown", { key: "Escape" });
        return {
          links: page.all(".shell-nav button").map((b) => b.textContent), closed, opened,
          escaped: menu.hasAttribute("hidden"),
          search: [search.hasAttribute("disabled"), search.getAttribute("title")],
          operator: page.text(".shell-operator"),
        };""",
    )
    assert out["links"] == ["Graph", "Fleet", "Settings", "Earlier pages ▾", *EARLIER]
    assert (out["closed"], out["opened"], out["escaped"]) == (True, True, True)
    assert out["search"] == [True, "Search arrives with the scope panel"]
    assert out["operator"] == "operator"


def test_every_earlier_page_still_opens(harbour: dict[str, Any]) -> None:
    out = _console(
        harbour,
        """await settled(4);
        const seen = {};
        for (const label of [...earlier, "Settings"]) {
          await page.click(page.button(label));
          await page.wait(20);
          seen[label] = {
            text: page.text(".shell-main").length,
            here: page.button(label).getAttribute("aria-current"),
            graph: page.all(".graph-page").length,
            crashed: page.root.textContent.includes("unexpected error"),
          };
        }
        return seen;""".replace("...earlier", "..." + json.dumps(EARLIER)),
    )
    assert set(out) == {*EARLIER, "Settings"}
    for label, page in out.items():
        assert page["text"] > 0, f"{label} is empty"
        assert (page["here"], page["graph"], page["crashed"]) == ("page", 0, False), label


def test_dark_mode_is_kept_for_the_next_visit(harbour: dict[str, Any]) -> None:
    script = """await settled(4);
        const dark = () => document.documentElement.matches(".dark");
        const before = dark();
        await page.click(page.all(".shell-top button").pop());
        return [before, dark(), JSON.parse(page.stored["strata.ui.prefs"]).dark_mode];"""
    assert _console(harbour, script) == [False, True, True]
    assert _console(harbour, script, prefs={"dark_mode": True}) == [True, False, False]


# -- loading, empty, broken ------------------------------------------------------------------------


def test_loading_shows_while_the_first_answer_is_on_its_way(harbour: dict[str, Any]) -> None:
    harbour["hold"] = True
    out = _console(harbour, "await page.wait(50); return page.text('main');")
    assert out == "Loading…"


def test_an_empty_fleet_says_so(harbour: dict[str, Any]) -> None:
    harbour.update(scopes=[], edges=[])
    out = _console(
        harbour,
        """await page.until(() => page.all(".ds-empty").length === 1);
        return page.text(".ds-empty");""",
    )
    assert out.startswith("No scopes yet")


def test_an_unreachable_server_shows_the_bar_with_reload_and_keeps_the_page(
    harbour: dict[str, Any],
) -> None:
    out = _console(
        harbour,
        """world.down = true;
        await page.until(() => page.all('[role="alert"]').length === 1);
        const first = page.text('[role="alert"]');
        await page.click(page.button("Reload"));
        world.down = false;
        await settled(4);
        const cleared = page.all('[role="alert"]').length;
        world.down = true;
        await page.until(() => page.root.textContent.includes("Can't reach"));
        return {
          first, reloads: page.reloads, cleared,
          later: page.text('[role="alert"]'), nodes: page.all(".graph-node").length,
        };""",
        pollMs=20,
    )
    assert out["first"].startswith("Can't reach the Strata backend at http://127.0.0.1:8000.")
    assert "Failed to fetch" in out["first"]
    assert "out of date" not in out["first"], "nothing is on the page yet"
    assert "what you see may be out of date" in out["later"]
    assert (out["reloads"], out["cleared"], out["nodes"]) == (1, 0, 4)


def test_a_refused_request_shows_the_servers_reason_and_never_cant_reach(
    harbour: dict[str, Any],
) -> None:
    harbour["refuse"] = "The Console token is missing or wrong. Open the link strata start printed."
    out = _console(
        harbour,
        """await page.until(() => page.all('[role="alert"]').length === 1);
        return { bar: page.text('[role="alert"]'), page: page.root.textContent };""",
    )
    assert out["bar"] == f"The Strata backend refused this request. {harbour['refuse']}"
    assert "Can't reach" not in out["page"]


def test_a_failed_staleness_read_is_named_and_invents_no_time(harbour: dict[str, Any]) -> None:
    harbour["stale_fails"] = True
    out = _console(
        harbour,
        """await settled(4);
        await page.click(page.button("List"));
        const last = (r) => r.querySelectorAll("td").pop().textContent;
        return { bar: page.text('[role="alert"]'), learned: page.all("tbody tr").map(last) };""",
    )
    assert out["bar"].startswith("Could not read when each scope last learned.")
    assert out["learned"] == ["not known yet"] * 4


# -- confirming ------------------------------------------------------------------------------------


def test_a_refused_action_keeps_the_dialog_the_reason_and_shows_the_servers_words(
    harbour: dict[str, Any],
) -> None:
    out = _console(
        harbour,
        """await settled(4);
        const place = document.createElement("div");
        document.body.appendChild(place);
        let done = 0;
        ReactDOM.createRoot(place).render(React.createElement(DS.ConfirmDialog, {
          title: "Retire this directive", needsReason: true, confirmLabel: "Retire directive",
          onConfirm: (reason) =>
            STRATA_STORE.retireDirective("dock", "c_5", { reason }).then(() => { done += 1; }),
        }));
        await page.wait(50);
        const find = (s) => place.querySelector(s);
        await page.set(find("input"), "It is not needed.");
        world.refuse = "Only the operator can do this.";
        await page.fire(find("form"), "submit");
        await page.wait(20);
        const refused = {
          open: find("dialog").open, reason: find("input").value,
          said: find('[role="alert"]').textContent,
          again: !find('[type="submit"]').hasAttribute("disabled"), done,
        };
        world.refuse = null;
        await page.fire(find("form"), "submit");
        await page.wait(20);
        return { refused, second: find('[role="alert"]').textContent };""",
    )
    assert out["refused"] == {
        "open": True,
        "reason": "It is not needed.",
        "said": "Not done. Only the operator can do this.",
        "again": True,
        "done": 0,
    }
    # The next answer replaces the first one's words.
    assert out["second"] == "Not done. not in this test"


# -- forty scopes ----------------------------------------------------------------------------------

# Frame widths: a 1440 px window, the same with the panel open, and a 390 px phone.
WIDTHS = [1398, 912, 350]


@pytest.mark.parametrize("width", WIDTHS)
def test_forty_scopes_keep_their_names_apart_and_inside(forty: dict[str, Any], width: int) -> None:
    out = _console(
        forty,
        """await settled(40);
        const pen = document.createElement("canvas").getContext("2d");
        const wide = (t) => {
          pen.font = `${t.getAttribute("font-size")}px`;
          return pen.measureText(t.textContent).width;
        };
        const svg = page.one(".graph");
        const nodes = page.all(".graph-node").map((n) => {
          const at = /translate\\(([-\\d.]+),([-\\d.]+)\\)/.exec(n.getAttribute("transform"));
          const x = Number(at[1]), y = Number(at[2]);
          const r = Number(n.querySelector(".graph-behind").getAttribute("r"));
          const texts = n.querySelectorAll("text");
          const half = Math.max(r, ...texts.map((t) => wide(t) / 2));
          const low = Math.max(r, ...texts.map((t) => Number(t.getAttribute("y")) + 3));
          return {
            id: n.getAttribute("data-scope"),
            left: x - half, right: x + half, top: y - r, bottom: y + low,
            tab: n.getAttribute("tabindex"), aria: n.getAttribute("aria-label"),
            label: n.querySelectorAll(".graph-name").map((t) => t.textContent).join(" "),
          };
        });
        const number = (el, name) => Number(el.getAttribute(name));
        const lanes = page.all(".graph-lane text").map(
          (t) => [t.textContent, number(t, "x") + wide(t)]);
        return { nodes, lanes, width: number(svg, "width"), height: number(svg, "height") };""",
        size={"width": width, "height": 640},
    )
    nodes = out["nodes"]
    names = {s["id"]: s["name"] for s in forty["scopes"]}
    for n in nodes:
        head, *tail = n["label"].replace(" ", "").split("…")
        fits = [
            name
            for name in (full.replace(" ", "") for full in names.values())
            if (name.startswith(head) and name.endswith(tail[0]) if tail else name == head)
        ]
        assert len(fits) == 1, f"{n['label']!r} could stand for {fits}"
    for n in nodes:
        assert n["left"] >= 0 and n["right"] <= out["width"], f"{n['label']} leaves the drawing"
        assert n["top"] >= 0 and n["bottom"] <= out["height"], f"{n['label']} leaves the drawing"
        assert n["aria"].startswith(names[n["id"]]), "the whole name is not spoken"
    for i, a in enumerate(nodes):
        for b in nodes[i + 1 :]:
            apart = (
                a["right"] <= b["left"]
                or b["right"] <= a["left"]
                or a["bottom"] <= b["top"]
                or b["bottom"] <= a["top"]
            )
            assert apart, f"{a['label']!r} and {b['label']!r} overlap"
    assert [name for name, _ in out["lanes"]] == [s["name"] for s in forty["strata"]]
    assert all(end <= out["width"] for _, end in out["lanes"]), out["lanes"]
    # Tab visits the scopes lane by lane.
    lane = {s["id"]: s["stratum_id"] for s in forty["scopes"]}
    order = [lane[n["id"]] for n in nodes]
    assert order == sorted(order)
    assert {n["tab"] for n in nodes} == {"0"}


def test_a_dragged_scope_never_ends_on_another(forty: dict[str, Any]) -> None:
    out = _node(
        """global.window = {};
        require(UI + "graph-layout.js");
        const { makePlan, arrange, dragTo } = window.STRATA_GRAPH;
        const scopes = world.scopes, strata = world.strata;
        const edges = world.edges.map(
          (e) => ({ from: e.from_scope_id, to: e.to_scope_id, kind: e.kind }));
        const holds = Object.fromEntries(scopes.map((s, i) => [s.id, i % 23]));
        const measure = (t, size) => t.length * size * 0.7;
        let seed = 7, overlaps = 0, moves = 0;
        const random = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
        for (const width of widths) {
          const plan = makePlan({ strata, scopes, edges, width, minHeight: 640, holds, measure });
          let places = arrange(plan, null, { charge: 800, length: 120 });
          for (let i = 0; i < 40; i += 1) {
            const id = scopes[Math.floor(random() * 40)].id;
            places = dragTo(plan, places, id, { x: random() * width, y: random() * plan.height });
            places = arrange(plan, places, { charge: 800, length: 120, forces: false });
            moves += 1;
            plan.nodes.forEach((a, n) => plan.nodes.slice(n + 1).forEach((b) => {
              const p = places[a.id], q = places[b.id];
              const [up, upper, down, lower] = p.y < q.y ? [p, a, q, b] : [q, b, p, a];
              const across = Math.abs(p.x - q.x) < a.half + b.half - 0.05;
              if (across && up.y + upper.below > down.y - lower.above + 0.05) overlaps += 1;
            }));
          }
        }
        return { overlaps, moves };""",
        world=forty,
        widths=WIDTHS,
    )
    assert out == {"overlaps": 0, "moves": 120}


def test_no_two_names_are_cut_to_the_same_label() -> None:
    """Even with too little room to tell every name apart: few words, 14 to 72 characters."""
    out = _node(
        """global.window = {};
        require(UI + "graph-layout.js");
        const { cutNames } = window.STRATA_GRAPH;
        let seed = 11;
        const pick = (list) => {
          seed = (seed * 16807) % 2147483647;
          return list[seed % list.length];
        };
        const failures = [];
        for (let round = 0; round < 60; round += 1) {
          const names = new Set();
          while (names.size < 40) {
            names.add([
              pick(["Dock 14–22 for", "Dock 14–23 for", "Harbour Freight"]),
              pick(["cold chain", "night drivers", "forklift operators and trainees"]),
              pick(["on days", "on nights", "during the summer season"]),
              pick(["", "north", "south"]), pick(["1", "2", "3", "12"]),
            ].filter(Boolean).join(" "));
          }
          const all = [...names], most = pick([1, 2, 3]), room = pick([14, 17, 24]);
          const labels = cutNames(all, (t) => t.length <= room, most).map((l) => l.join(" "));
          if (new Set(labels).size !== 40) failures.push(labels);
        }
        return failures;"""
    )
    assert out == []


# -- the real routes -------------------------------------------------------------------------------


def test_the_page_draws_what_the_real_routes_answer(tmp_path: Path) -> None:
    """The three routes as the server gives them, for the 40 scopes of the fixture."""
    (tmp_path / "fleet.yaml").write_text(FORTY.read_text("utf-8"), encoding="utf-8")
    store = SummaryStore(str(tmp_path / "summaries"))
    now = _ago(0)
    store.write(
        "g_dispatch",
        ScopeSummary(
            scope_id="g_dispatch",
            directives=[
                Directive(
                    id="c_1",
                    subject="Gate 3",
                    content="Lorries leave by gate 3.",
                    source_scope_id="g_dispatch",
                    created_at=now,
                )
            ],
            context="Gate 2 was repaired.\nGate 4 is new.",
            updated_at=now,
        ),
    )
    settings = Settings(
        db_path=str(tmp_path / "strata.db"),
        summaries_dir=str(tmp_path / "summaries"),
        fleet_yaml_path=str(tmp_path / "fleet.yaml"),
        manager_model="claude-haiku-4-5",
        anthropic_api_key="k",
    )
    with TestClient(create_app(settings=settings)) as client:
        answers = {path: client.get(path).json() for path in ("/scopes", "/staleness")}
        for scope in answers["/scopes"]["scopes"]:
            path = f"/scopes/{scope['id']}/summary"
            answers[path] = client.get(path).json()
    out = _node(
        """const answer = async (path) => ({ status: 200, body: answers[path] });
        const page = require(DOM).open(UI, { answer });
        await page.until(() => page.all(".graph-node").length === 40);
        const node = (id) => page.one(`.graph-node[data-scope="${id}"]`);
        await page.until(() => node("g_dispatch").textContent.includes("1 directive"), "the count");
        await page.wait(100);
        await page.tabTo(node("g_dispatch"));
        return {
          counts: page.text(".graph-counts"), dotted: page.all(".graph-edge-reference").length,
          aria: node("g_dispatch").getAttribute("aria-label"), bare: page.all(".graph-bare").length,
          preview: page.text(".graph-preview"), alerts: page.all('[role="alert"]').length,
        };""",
        answers=answers,
    )
    assert out["counts"] == "3 layers · 40 scopes · 41 connections"
    assert out["dotted"] == 2
    assert out["aria"].endswith("1 directive, 2 notes")
    assert out["bare"] == 39
    assert "Gate 3: Lorries leave by gate 3." in out["preview"]
    assert out["alerts"] == 0
