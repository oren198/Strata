"""The Console's scope panel and its search (issues #288 and #304, S7).

A scope opens beside the graph with five tabs: Holds, Agents see, Publishes, Record and About. The
page runs as in tests/test_console_graph_shell.py, on the answers of
tests/fixtures/console_scope_panel.yaml: four invented scopes, of which Dock has something of
everything and Office has nothing. A few tests use the real server instead: for the shape of those
answers, the text of Agents see, one of everything that can wait on a scope, and the search. What a
browser's layout decides is checked by eye.
"""

from __future__ import annotations

import copy
import json
import shutil
from dataclasses import fields
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from strata import app, change_events, publication, review
from strata import record_store as record
from strata.app import create_app
from strata.pending import HOW_TO_HANDLE
from strata.publication import PublishedItem
from strata.scope_manager import DirectiveOp, ScopeManagerJudgment
from strata.settings import get_settings
from tests.test_126_s6b_reads import _agent_answer, world  # noqa: F401
from tests.test_console_graph_shell import _node

ANSWERS = Path(__file__).resolve().parent / "fixtures" / "console_scope_panel.yaml"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

# `answers` can be changed while the page is open. `sent` is every write, in order; a route in
# `refuse` turns a write down with those words, and one in `lost`
# answers that the reason was not kept.
OPEN = """
const sent = [];
const refuse = {};
const lost = [];
const answer = async (path, options) => {
  if (options.method && options.method !== "GET") {
    sent.push([path, JSON.parse(options.body)]);
    if (refuse[path]) return { status: 409, body: { detail: refuse[path] } };
    const kept = lost.includes(path) ? { reason_kept: false } : {};
    return { status: 200, body: { decision: "accept", ...kept } };
  }
  if (answers[path] === undefined) return { status: 404,
    body: { detail: `no answer for ${path}` } };
  if (answers[path].broken) return { status: 500, body: { detail: answers[path].broken } };
  return { status: 200, body: answers[path] };
};
const page = require(DOM).open(UI, { answer });
const idle = async () => {
  for (let was = -1; was !== page.asked.length;) { was = page.asked.length; await page.wait(30); }
};
const node = (id) => page.one(`.graph-node[data-scope="${id}"]`);
const count = (selector) => page.all(selector).length;
const panel = () => page.text(".ds-panel");
const tab = async (name) => {
  await page.click(page.all('[role="tab"]').find((t) => t.textContent === name));
  await idle();
};
const open = async (id, name) => { await page.click(node(id)); await idle();
  if (name) await tab(name); };
const head = (s) => s.querySelector(".ds-section-head");
const section = (title) => {
  const found = page.all(".ds-section").find((s) => head(s).textContent.startsWith(title));
  if (!found) throw new Error(`no section ${title} in: ${panel()}`);
  return found;
};
const titles = () => page.all(".ds-section-head").map((h) => h.textContent);
const press = async (label, within = page.root) => {
  const found = within.querySelectorAll("button").find((b) => b.textContent.trim() === label);
  if (!found) throw new Error(`no button ${label}`);
  await page.click(found);
  await idle();
};
const row = async (words) => {
  const found = page.all(".scope-open").find((b) => b.textContent.includes(words));
  if (!found) throw new Error(`no row with ${words} in: ${panel()}`);
  await page.click(found);
  await idle();
};
const scopes = (selector) =>
  page.all(selector).map((n) => n.getAttribute("data-scope")).filter(Boolean).sort();
const lit = () => scopes(".graph-here");
const near = () => scopes(".graph-near");
const dim = () => scopes(".graph-dim");
const search = async (words) => {
  await page.set(page.one('input[type="search"]'), words);
  await page.wait(300);
  await idle();
};
const escape = async (el) => { await page.fire(el, "keydown", { key: "Escape" }); await idle(); };
await page.until(() => count(".graph-node") === 4, "the graph");
await idle();
"""


@cache
def _answers() -> dict[str, Any]:
    return yaml.safe_load(ANSWERS.read_text("utf-8"))


@pytest.fixture
def answers() -> dict[str, Any]:
    return copy.deepcopy(_answers())


def _console(answers: dict[str, Any], script: str) -> Any:
    out = _node(
        OPEN + f"const run = async () => {{ {script} }};"
        "const out = await run(); return { out, errors: page.errors };",
        answers=answers,
    )
    assert out["errors"] == []
    return out["out"]


def test_a_time_without_a_zone_is_utc_wherever_the_reader_is(
    answers: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SQLite writes its times in UTC and does not say so."""
    monkeypatch.setenv("TZ", "Asia/Jerusalem")
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    five_ago = datetime.now(UTC) - timedelta(minutes=5)
    rows = answers["/scopes/dock/record?limit=50"]["contributions"]
    rows[0]["created_at"] = five_ago.strftime("%Y-%m-%d %H:%M:%S")
    rows[1]["created_at"] = five_ago.isoformat()
    out = _console(
        answers,
        """await open("dock", "Record");
        const same = ["2026-12-25 16:12:59", "2026-12-25T16:12:59", "2026-12-25T16:12:59Z",
          "2026-12-25T18:12:59+02:00", "2026-12-25 16:12:59.250"];
        return { hours: new Date(2026, 11, 25).getTimezoneOffset() / -60,
          rows: page.all(".scope-panel .scope-rows li").slice(0, 2).map((li) => li.textContent),
          shown: [...new Set(same.map(absoluteTime))], exact: exactTime(same[0]),
          none: [humanAgo(null), humanAgo("soon"), absoluteTime("soon")] };""",
    )
    assert out["hours"] == 2
    assert all("5 minutes ago" in row for row in out["rows"])
    # The browser puts a narrow space before "PM".
    assert [" ".join(shown.split()) for shown in out["shown"]] == ["Dec 25, 2026, 6:12 PM"]
    assert " ".join(out["exact"].split()) == "Dec 25, 2026, 6:12:59 PM"
    assert out["none"] == ["never", "unknown", "soon"]


# -- Holds -----------------------------------------------------------------------------------------


def test_a_click_opens_the_scope_at_holds_with_the_kind_in_each_heading(answers: Any) -> None:
    out = _console(
        answers,
        """await open("dock");
        return {
          tabs: page.all('[role="tab"]').map((t) => [t.textContent,
            t.getAttribute("aria-selected")]),
          titles: titles(), directives: section("Directives").textContent,
            context: section("Context").textContent,
          tags: count(".scope-panel .ds-kind"), lede: page.text(".scope-lede"), text: panel(),
        };""",
    )
    assert out["tabs"] == [
        ["Holds", "true"],
        ["Agents see", "false"],
        ["Publishes", "false"],
        ["Record", "false"],
        ["About", "false"],
    ]
    # Context is by subject; the last group is what has none.
    assert [t.rstrip("–+") for t in out["titles"]] == [
        "Directives2",
        "Context3",
        "Gate 31",
        "No subject given2",
        "May no longer be needed1",
        "Retired2",
    ]
    assert "Gate 3 Unload cold goods at gate 3 only." in out["directives"]
    assert "Ends on 2027-03-31" in out["directives"]
    assert out["tags"] == 0  # the kind is in the heading, never on a row
    assert "Gate 3 has the only cold store with a working door." in out["context"]
    assert "Also about: Cold store" in out["context"]
    assert out["lede"].startswith("Teams · Loading, unloading")
    assert "2 directives from above bind it too." in out["text"]


def test_the_context_without_a_subject_says_why(answers: Any) -> None:
    answers["/scopes/dock/knowledge"]["context"][1]["items"].append(
        {"line_id": "cl_9", "text": "Written by hand.", "rests_on": ["op_1"], "also_about": [],
         "since_version": 4, "reason": "note_not_found",
           "reason_text": "The note is not on record"}
    )  # fmt: skip
    said = _console(
        answers, """await open("dock"); return section("No subject given").textContent;"""
    )
    assert "The note had no subject. The crane is serviced" in said
    assert (
        "Source not recorded. Context written before 1.25 shows as “source not recorded” "
        "until it is rewritten." in said
    )
    assert "The note is not on record. Written by hand." in said


def test_what_left_and_what_may_no_longer_be_needed_are_listed_with_their_reasons(
    answers: Any,
) -> None:
    out = _console(
        answers,
        """await open("dock");
        const closed = head(section("Retired")).getAttribute("aria-expanded");
        return { closed, retired: section("Retired").textContent,
          old: section("May no longer").textContent };""",
    )
    assert out["closed"] == "false"
    assert "Wear a helmet next to the crane." in out["old"]
    assert "The crane was sold." in out["old"]
    # How, who, when and why, newest first; and what was replaced, not only what was retired.
    assert out["retired"].index("Leave the yard lamp on.") < out["retired"].index("gate 2.")
    assert "Replaced" in out["retired"]
    assert "Retracted" in out["retired"] or "Retired by an agent of this scope" in out["retired"]
    assert "Gate 2 is closed for good." in out["retired"]
    assert "What changed: The gate was bricked up." in out["retired"]


def test_the_summary_is_shown_and_read_once_and_an_empty_scope_says_so(answers: Any) -> None:
    out = _console(
        answers,
        """await open("dock");
        const dock = panel();
        for (const name of ["Agents see", "Publishes", "Record", "About", "Holds"]) await tab(name);
        const asked = page.asked.filter((url) => url.endsWith("/scopes/dock/summary")).length;
        await open("office");
        return { dock, asked, office: page.text(".scope-panel"),
          sections: count(".ds-section") };""",
    )
    for words in (
        "Unload cold goods at gate 3 only.",
        "Wear a helmet next to the crane.",
        "Drivers from the north arrive before seven.",
    ):
        assert words in out["dock"]
    assert out["asked"] == 1
    assert "Holds nothing of its own yet." in out["office"]
    assert out["sections"] == 0


def test_a_long_list_says_how_many_there_are_and_shows_them_all(answers: Any) -> None:
    group = answers["/scopes/dock/knowledge"]["directives"][0]
    group["items"] = [
        {**group["items"][0], "id": f"c_{n}", "text": f"Rule {n}."} for n in range(120)
    ]
    out = _console(
        answers,
        """await open("dock");
        const rows = () => section("Directives").querySelectorAll(".scope-open").length;
        const heading = titles()[0], first = rows();
        await press("Show all 121", section("Directives"));
        return { heading, first, all: rows() };""",
    )
    assert out["heading"].startswith("Directives121")
    assert (out["first"], out["all"]) == (50, 121)


def test_what_could_not_be_read_says_so_and_the_rest_is_shown(answers: Any) -> None:
    answers["/removals?scope=dock"] = {"broken": "the record is locked"}
    text = _console(answers, """await open("dock"); return panel();""")
    assert "Could not read what left this scope." in text
    assert "the record is locked" in text
    assert "Unload cold goods at gate 3 only." in text


# -- one directive ---------------------------------------------------------------------------------


def test_a_directive_opens_with_its_texts_its_note_and_the_scopes_it_binds(answers: Any) -> None:
    out = _console(
        answers,
        """await open("dock");
        await row("Unload cold goods");
        const gate = { text: panel(), lit: lit(), dim: dim(), key: page.text(".graph-key"),
          diff: count(".ds-diff") };
        await press("← Back");
        const after = { lit: lit(), tab: page.text('[aria-selected="true"]') };
        await row("Wear a helmet");
        return { gate, after, same: count(".ds-diff") };""",
    )
    gate = out["gate"]
    assert "This directive binds Dock and Night shift." in gate["text"]
    assert gate["lit"] == ["dock", "night"]
    assert gate["dim"] == ["company", "office"]
    assert "Lit: the scopes this directive binds." in gate["key"]
    assert gate["diff"] == 1  # what was sent, beside what was stored
    assert "Unload cold goods at gate 3 only, please." in gate["text"]
    assert "The engine's note: May disagree with Speed, from Harbour Freight." in gate["text"]
    assert out["after"] == {"lit": [], "tab": "Holds"}
    assert out["same"] == 0  # nothing to compare when both texts are the same


def test_a_directive_is_replaced_only_with_a_reason_and_after_a_look_at_both_texts(
    answers: Any,
) -> None:
    out = _console(
        answers,
        """await open("dock");
        await row("Unload cold goods");
        await press("Replace…");
        const same = page.button("Review the change").hasAttribute("disabled");
        await page.set(page.one(".scope-form textarea"), "Unload cold goods at gate 4 only.");
        await page.fire(page.one(".scope-form"), "submit");
        await idle();
        const dialog = page.text("dialog"),
          without = page.button("Replace directive").hasAttribute("disabled");
        await page.fire(page.one("dialog form"), "submit");
        const nothing = sent.length;
        await page.set(page.one("dialog input"), "Gate 3 is being repaired.");
        await page.fire(page.one("dialog form"), "submit");
        await idle();
        return { same, dialog, without, nothing, sent, dialogs: count("dialog"), titles: titles(),
          flash: page.root.textContent };""",
    )
    assert out["same"] and out["without"]
    assert out["nothing"] == 0
    assert "NowGate 3: Unload cold goods at gate 3 only." in out["dialog"]
    assert "AfterGate 3: Unload cold goods at gate 4 only." in out["dialog"]
    assert out["sent"] == [
        [
            "/scopes/dock/directives/c_gate/supersede",
            {
                "content": "Unload cold goods at gate 4 only.",
                "subject": "Gate 3",
                "reason": "Gate 3 is being repaired.",
            },
        ]
    ]
    assert out["dialogs"] == 0
    assert out["titles"][0].startswith("Directives")
    assert "Directive replaced." in out["flash"]


def test_a_refused_retirement_keeps_the_dialog_and_says_why(answers: Any) -> None:
    route = "/scopes/dock/directives/c_helmet/retire"
    out = _console(
        answers,
        f"""refuse["{route}"] = "The scope is being written to. Try again.";
        await open("dock");
        await row("Wear a helmet");
        await press("Retire…");
        await page.set(page.one("dialog input"), "The crane was sold.");
        await page.fire(page.one("dialog form"), "submit");
        await idle();
        const refused = page.text("dialog");
        delete refuse["{route}"];
        const before = page.asked.length;
        await page.fire(page.one("dialog form"), "submit");
        await idle();
        return {{ refused, sent, dialogs: count("dialog"), again: page.asked.slice(before) }};""",
    )
    assert "Not done. The scope is being written to. Try again." in out["refused"]
    assert "the record keeps it" in out["refused"]
    assert out["sent"] == [[route, {"reason": "The crane was sold."}]] * 2
    assert out["dialogs"] == 0
    # The scope is read again, so what the panel and the graph show is what stands now.
    assert any(url.endswith("/scopes/dock/knowledge") for url in out["again"])
    assert any(url.endswith("/scopes/dock/summary") for url in out["again"])


def test_a_replacement_whose_reason_was_lost_says_so_and_is_not_offered_again(answers: Any) -> None:
    out = _console(
        answers,
        """lost.push("/scopes/dock/directives/c_gate/supersede");
        await open("dock");
        await row("Unload cold goods");
        await press("Replace…");
        await page.set(page.one(".scope-form textarea"), "Unload cold goods at gate 4 only.");
        await page.fire(page.one(".scope-form"), "submit");
        await page.set(page.one("dialog input"), "Gate 3 is being repaired.");
        await page.fire(page.one("dialog form"), "submit");
        await idle();
        return { flash: page.root.textContent, dialogs: count("dialog"), sent: sent.length };""",
    )
    assert "Replaced. The reason could not be kept." in out["flash"]
    assert "Directive replaced." not in out["flash"]
    assert (out["dialogs"], out["sent"]) == (0, 1)


@pytest.mark.parametrize("act", ["Replace", "Retire"])
def test_a_directive_that_was_changed_elsewhere_is_refused_and_the_scope_read_again(
    answers: Any, act: str
) -> None:
    route = f"/scopes/dock/directives/c_gate/{'supersede' if act == 'Replace' else 'retire'}"
    out = _node(
        OPEN
        + """await open("dock");
        await row("Unload cold goods");
        await press(`${act}…`);
        if (act === "Replace") {
          await page.set(page.one(".scope-form textarea"), "Unload cold goods at gate 4 only.");
          await page.fire(page.one(".scope-form"), "submit");
        }
        // Someone else replaces it while this page is open.
        refuse[route] = "Directive 'c_gate' not found in scope 'dock's current summary.";
        answers["/directives/c_gate/binds"].standing = false;
        const held = answers["/scopes/dock/summary"].directives;
        const at = held.findIndex((d) => d.id === "c_gate");
        held[at] = { ...held[at], id: "c_new_gate", content: "Unload cold goods at gate 5." };
        const known = answers["/scopes/dock/knowledge"].directives;
        for (const group of known) for (const item of group.items) if (item.id === "c_gate") {
          item.id = "c_new_gate"; item.text = item.content = "Unload cold goods at gate 5.";
        }
        const before = page.asked.length;
        await page.set(page.one("dialog input"), "Gate 3 is being repaired.");
        await page.fire(page.one("dialog form"), "submit");
        await idle();
        const refused = page.text("dialog"), read = page.asked.slice(before);
        await press("Cancel", page.one("dialog"));
        const behind = panel();
        await press("← Back");
        return { refused, read, behind, now: section("Directives").textContent, sent,
          errors: page.errors };""",
        answers=answers,
        act=act,
        route=route,
    )
    assert "Not done. Directive 'c_gate' not found" in out["refused"]
    for path in ("/directives/c_gate/binds", "/scopes/dock/summary"):
        assert any(url.endswith(path) for url in out["read"])
    assert "It does not stand now" in out["behind"]
    assert "Unload cold goods at gate 5." in out["now"]
    assert "Unload cold goods at gate 3 only." not in out["now"]
    assert len(out["sent"]) == 1 and out["errors"] == []


def test_a_directive_that_no_longer_stands_is_not_a_candidate(answers: Any) -> None:
    """The engine leaves the question open when a directive is replaced, and only names its id."""
    answers["/scopes/dock/retirement-candidates"]["candidates"] += [
        {"id": "cand_2", "directive_id": "c_old_gate", "ground": "judge_proposal",
         "note": "", "display": "prompts the question only"},
    ]  # fmt: skip
    out = _console(answers, """await open("dock"); return section("May no longer").textContent;""")
    assert "Wear a helmet next to the crane." in out
    assert "c_old_gate" not in out and "prompts the question only" not in out


def test_the_operators_directive_and_a_retired_one_offer_no_button(answers: Any) -> None:
    out = _console(
        answers,
        """await open("company", "Agents see");
        await page.click(head(section("You, the operator")));
        await row("Hand the keys in");
        const theirs = { text: panel(), acts: count(".scope-directive .ds-actions"), lit: lit() };
        await open("dock");
        await row("Unload everything at gate 2.");
        return { theirs, old: { text: panel(),
          acts: count(".scope-directive .ds-actions") } };""",
    )
    assert out["theirs"]["acts"] == out["old"]["acts"] == 0
    assert "strata operator supersede company op_keys" in out["theirs"]["text"]
    assert out["theirs"]["lit"] == ["company", "dock", "night", "office"]
    assert "It does not stand now, so it binds no scope." in out["old"]["text"]


# -- Agents see ------------------------------------------------------------------------------------


def test_agents_see_has_every_layer_in_order_with_its_mark_and_size(answers: Any) -> None:
    out = _console(
        answers,
        """await open("dock", "Agents see");
        return {
          layers: page.all("[data-layer]").map((l) => head(l).textContent),
          texts: page.all("[data-layer]").map((l) => l.textContent),
            sizes: section("Size of each part").textContent,
          rests: page.all(".scope-share rect").length, text: panel(),
        };""",
    )
    assert [t.rstrip("–+") for t in out["layers"]] == [
        "You, the operator, at Harbour Freight binds · about 24 tokens (12%)",
        "Harbour Freight binds · about 22 tokens (11%)",
        "Dock, this scope binds · about 96 tokens (48%)",
        "Published by Office does not bind · about 58 tokens (29%)",
    ]
    assert "Hand the keys in at the gate house." in out["texts"][0]
    assert "The engine's note: May disagree with Speed, from Harbour Freight." in out["texts"][2]
    assert "2 accepted notes are no longer here word for word" in out["texts"][2]
    assert "Windows Customers are told a two-hour window." in out["texts"][3]
    assert "According to Harbour Freight." in out["texts"][3]
    assert out["rests"] == 4
    assert "About 200 tokens in total" in out["text"]
    for part in ("Own directives", "Inherited directives", "Set by the operator", "Context",
                 "Published by other scopes", "Notices of changes", "Total81453112"):  # fmt: skip
        assert part in out["sizes"]


def test_agents_see_lists_the_changes_the_judge_has_not_looked_at(answers: Any) -> None:
    out = _console(
        answers,
        """await open("dock", "Agents see");
        return { waiting: section("Changes its judge has not looked at yet").textContent,
          asked: section("Asked of").textContent };""",
    )
    assert "2 changes are waiting for Dock's judge." in out["waiting"]
    assert "Directive replaced by Harbour Freight" in out["waiting"]
    assert "Before: Drive slowly inside." in out["waiting"]
    assert "After: Drive at walking speed inside every building." in out["waiting"]
    assert "Before: Trucks are washed on Friday." in out["waiting"]
    assert "Nothing takes its place." in out["waiting"]
    assert "An agent is shown 7 at a time; 9 are waiting." in out["asked"]


# What each kind of request says: its label, the engine's reason, the text it is about, its id.
ASKED = {
    "memory_health": ("Its memory has trouble taking notes in", "the last 3 attempts failed"),
    "declined": ("The judge declined a note", "nothing to do with loading", "summer party",
                 "c_party", "passed on to you"),
    "not_stored": ("Accepted, and not stored", "An older note says the same.", "cold store",
                   "c_door"),
    "retire_proposal": ("A directive may no longer be needed", "crane was sold", "helmet",
                        "c_helmet"),
    "suggested_wording": ("The judge suggests this wording", "Keep the crane free", "serviced",
                          "c_crane"),
    "held_review": ("Held for your review", "waiting for the operator"),
}  # fmt: skip


def test_each_thing_asked_of_the_next_session_is_said_with_its_text_and_id(answers: Any) -> None:
    out = _console(
        answers,
        """await open("dock", "Agents see");
        return section("Asked of").querySelectorAll("li").map((li) => li.textContent);""",
    )
    items = answers["/scopes/dock/perspective"]["pending"]["items"]
    assert {item["kind"] for item in items} == set(ASKED)
    for shown, item in zip(out, items, strict=True):
        for words in (*ASKED[item["kind"]], item["how_to_handle"]):
            assert words in shown
    # A held change shows its text, a held restore what it would bring back and why.
    assert "Close gate 1 during storms." in out[-2] and "c_held" in out[-2]
    assert "restore c_lamp: The yard is dark again." in out[-1]


def test_what_cannot_be_drawn_fails_alone(answers: Any) -> None:
    """React refuses an object where it expects words, and would take the whole page away."""
    pending = answers["/scopes/dock/perspective"]["pending"]["items"]
    pending[1]["reason"] = {"unforeseen": True}
    out = _console(
        answers,
        """console.error = () => {};
        await open("dock", "Agents see");
        const asked = section("Asked of").querySelectorAll("li").map((li) => li.textContent);
        return { asked, layers: count("[data-layer]"), nodes: count(".graph-node") };""",
    )
    assert out["asked"][1] == "This could not be shown. The rest of the page still works."
    assert "Accepted, and not stored" in out["asked"][2]
    assert out["layers"] > 0 and out["nodes"] == 4


def test_reports_about_the_operators_directive_are_read_and_marked_seen(answers: Any) -> None:
    out = _console(
        answers,
        """await open("company", "Agents see");
        const before = section("Reports about it").textContent,
          unread = page.all("button").filter((b) => b.textContent === "Mark seen").length;
        const [report] = answers["/scopes/company/operator-evidence?all=true"].evidence;
        report.seen_at = "2026-12-25T08:00:00Z";
        await press("Mark seen");
        return { before, unread, sent, after: section("Reports about it").textContent,
          left: page.all("button").filter((b) => b.textContent === "Mark seen").length };""",
    )
    assert out["before"].startswith("Reports about it, 1 unread2")
    assert "The gate house is locked at night" in out["before"]
    assert "Night shift, patrol · session s_40" in out["before"]
    assert out["unread"] == 1
    assert out["sent"] == [["/operator-evidence/ev_1/seen", {}]]
    assert out["after"].startswith("Reports about it2")
    assert out["left"] == 0


# -- Publishes -------------------------------------------------------------------------------------


def test_publishes_shows_the_items_their_readers_and_the_earlier_acts(answers: Any) -> None:
    out = _console(
        answers,
        """await open("dock", "Publishes");
        const acts = section("Earlier acts");
        return {
          text: panel(), now: section("Publishes now").textContent,
            acts: acts.querySelectorAll("li details").map((d) => d.textContent),
          unsure: section("Published, and the judge").textContent,
        };""",
    )
    assert "Read by Night shift and Office." in out["text"]
    assert "Gate 3 Send cold goods to gate 3." in out["now"]
    # What it rests on: the directive's own text where this scope still holds it, and the id.
    assert "Rests onGate 3: Unload cold goods at gate 3 only. · c_gate" in out["now"]
    assert "What it knows about “Gate 3”" in out["now"]
    assert "According to Harbour Freight." in out["now"]
    assert "pub_cold" in out["now"] and "pub_speed" in out["now"]
    assert len(out["acts"]) == 5
    assert out["acts"][1].startswith("Published Send cold goods to gate 3.")
    assert "What the judge said: It rests on a standing directive." in out["acts"][1]
    assert "Gate 2 takes cold goods." in out["acts"][2] and "withdraws act_1" in out["acts"][2]
    assert "pub_speed" in out["unsure"] and "gave no answer that could be read" in out["unsure"]


def test_what_a_correction_withdrew_is_restored_only_with_a_reason(answers: Any) -> None:
    out = _console(
        answers,
        """await open("dock", "Publishes");
        const row = section("Withdrawn by a correction").textContent;
        await press("Restore…");
        const dialog = page.text("dialog"),
          without = page.button("Restore").hasAttribute("disabled");
        await page.fire(page.one("dialog form"), "submit");
        const nothing = sent.length;
        await page.set(page.one("dialog input"), "The goods stayed dry after all.");
        await page.fire(page.one("dialog form"), "submit");
        await idle();
        return { row, dialog, without, nothing, sent, dialogs: count("dialog"),
          flash: page.root.textContent };""",
    )
    assert "Leave dry goods in the yard." in out["row"]
    assert "Refuted claim: Dry goods can wait outside." in out["row"]
    assert "Corrected by: Rain ruined dry goods left outside." in out["row"]
    assert "the judge found the same claim in it · 2 readers told · pub_dry" in out["row"]
    assert "Withdrawn: “Leave dry goods in the yard.”" in out["dialog"]
    assert "Dry goods can wait outside." in out["dialog"]
    assert out["without"] and out["nothing"] == 0
    assert out["sent"] == [
        [
            "/scopes/dock/correction-withdrawals/pub_dry/restore",
            {"reason": "The goods stayed dry after all."},
        ]
    ]
    assert out["dialogs"] == 0
    assert "Restored: the item is back" in out["flash"]


def test_keeping_an_item_withdrawn_is_final_so_it_is_asked_first(answers: Any) -> None:
    out = _console(
        answers,
        """await open("dock", "Publishes");
        await press("Keep withdrawn…");
        const asked = sent.length, dialog = page.text("dialog"),
          fields = count("dialog input") + count("dialog textarea");
        await press("Cancel", page.one("dialog"));
        const cancelled = [sent.length, count("dialog")];
        await press("Keep withdrawn…");
        await page.fire(page.one("dialog form"), "submit");
        await idle();
        return { asked, dialog, fields, cancelled, sent, dialogs: count("dialog"),
          flash: page.root.textContent };""",
    )
    assert out["asked"] == 0 and out["cancelled"] == [0, 0]
    assert "Withdrawn: “Leave dry goods in the yard.”" in out["dialog"]
    assert "Dry goods can wait outside." in out["dialog"]
    assert "It stays withdrawn" in out["dialog"] and "can't be restored" in out["dialog"]
    assert out["fields"] == 0  # the route keeps no reason, so none is asked for
    assert out["sent"] == [["/scopes/dock/correction-withdrawals/pub_dry/acknowledge", {}]]
    assert out["dialogs"] == 0
    assert "Kept withdrawn." in out["flash"]


# -- Record ----------------------------------------------------------------------------------------


def test_the_record_shows_every_entry_with_its_state_and_loads_the_older_ones(answers: Any) -> None:
    out = _console(
        answers,
        """await open("dock", "Record");
        const rows = () => page.all(".scope-panel .scope-rows .ds-state").map((s) => s.textContent);
        const first = rows(), text = panel(),
          chips = page.all(".ds-chips button").map((b) => b.textContent);
        await press("Load older entries");
        return { first, text, chips, all: rows(),
          after: page.all(".ds-chips button").map((b) => b.textContent),
          more: page.all("button").filter((b) => b.textContent === "Load older entries").length,
            last: page.all(".scope-brief").pop().textContent };""",
    )
    assert len(out["first"]) == 9
    assert out["first"][0] == "Held for your review"
    # The judge has not looked at the first change yet; the second notice only tells.
    assert out["first"][3:5] == ["Refresh pending", "Notice of a change"]
    assert "10 entries in all, newest first." in out["text"]
    assert "The newest 9 are shown." in out["text"]
    assert (
        "Separately: 3 sessions read this scope in the last 30 days and recorded nothing."
        in out["text"]
    )
    # A chip counts only once the whole record is read; what left memory is always read whole.
    assert out["chips"] == ["All", "Accepted", "Declined", "Waiting", "Removed 3", "Replacements",
                            "Refresh pending", "Engine notes"]  # fmt: skip
    assert out["after"] == ["All 10", "Accepted 4", "Declined 1", "Waiting 3", "Removed 3",
                            "Replacements 1", "Refresh pending 1", "Engine notes 2"]  # fmt: skip
    assert len(out["all"]) == 10
    assert out["more"] == 0
    assert out["last"].startswith("The crane is serviced")


def _written_by_the_engine() -> dict[str, tuple[str, str, str]]:
    """What the engine itself writes, by the code that writes it: id -> (subject, text, words)."""
    sent: list[str] = []
    store: Any = SimpleNamespace(append_contribution=lambda **row: sent.append(row["content"]))

    def change(kind: str, item: str, source: str, before: str | None, after: str | None) -> str:
        return change_events._render_notice(
            change_id="ch_x", item=item, kind=kind, source_scope_id=source, before=before,
            after=after, note="No refresh follows: this scope has refreshed for this change.",
        )  # fmt: skip

    chain = json.dumps({"conflict_lines": ["Two rules now say when to open."], "act_id": "a_1"})
    told = {
        "n_added": (change("directive_appended", "c_fri", "company", None, "No\ndeliveries."),
                    "Harbour Freight's directive was added: No\ndeliveries."),
        "n_ids": (change("directive_superseded", "c_old_gate", "dock", "c_old_gate", "c_gate"),
                  "This scope's directive was replaced."),
        "n_replaced": (change("directive_superseded", "c_a", "company", "Open at 8.",
                              "c_b: Open at 9."),
                       "Harbour Freight's directive was replaced: Open at 9."),
        "n_retired": (change("directive_retired", "c_a", "company", "Open at 8.", None),
                      "Harbour Freight's directive was retired: Open at 8."),
        "n_back": (change("directive_restored", "c_a", "company", None, "Open at 8."),
                   "Harbour Freight's directive was restored: Open at 8."),
        "n_yours": (change("operator_directive_changed", "op_a", "company", None, "Keys at six."),
                    "Your directive for Harbour Freight was added: Keys at six."),
        "n_yours_new": (change("operator_directive_changed", "op_a", "company", "Five.", "At six."),
                        "Your directive for Harbour Freight was replaced: At six."),
        "n_yours_ended": (change("operator_directive_changed", "op_a", "dock", "At five.", None),
                          "Your directive for this scope was retired: At five."),
        "n_published": (change("published", "pub_a", "office", None, "Trucks at ten."),
                        "Office published something: Trucks at ten."),
        "n_amended": (change("amended", "pub_a", "office", "Trucks at ten.", "Trucks at noon."),
                      "Office changed what it publishes: Trucks at noon."),
        "n_withdrawn": (change("withdrawn", "pub_a", "office", "Trucks at ten.", None),
                        "Office withdrew what it had published: Trucks at ten."),
        "n_corrected": (change("claim_corrected", "pub_a", "office", "Ten.", "Noon."),
                        "Office found this wrong: Ten."),
        "n_restored": (publication._render_restore_notice("pub_a", "ch_1", "Dry goods can wait."),
                       "Restored, because the correction of it was wrong: Dry goods can wait."),
        "n_channel": (change("channel_removed", "office", "office", None, "{}"),
                      "This scope no longer reads what Office publishes."),
        "n_chain": (change("chain_changed", "dock", "dock", None, chain),
                    "The scopes above this scope changed."),
        "n_other": ("[Something new happened.]", "Something new happened."),
    }  # fmt: skip
    change_events._record_emission_failure(
        record_store=store, change_id="ch_x", item="pub_cold", kind="amended",
        source_scope_id="dock", affected_scope_id="night",
    )  # fmt: skip
    app._record_condense_note(
        store, scope_id="dock", old_words=1900, new_words=380, dropped=[], judged=["c_door"],
        call_id="call_7",
    )  # fmt: skip
    app._record_suspect_intent_note(store, scope_id="dock", intent_id="ai_1", expected=3, found=5)
    words = [
        "Night shift was not told that pub_cold changed, so it still goes by what it knew.",
        "The context was shortened from 1,900 to 380 words, to fit its budget. "
        "No note was dropped.",
        "A change that was interrupted could not be finished, so part of it may be missing. "
        "The command strata doctor says more.",
    ]
    out = {key: (record.MANAGER_REFRESH_SUBJECT, *said) for key, said in told.items()}
    for n, (text, said) in enumerate(zip(sent, words, strict=True)):
        out[f"e_{n}"] = (record.ENGINE_NOTE_SUBJECT, text, said)
    return out


def test_what_the_engine_wrote_is_said_in_plain_words(answers: Any) -> None:
    written = _written_by_the_engine()
    body = answers["/scopes/dock/record?limit=50"]
    [row] = [c for c in body["contributions"] if c["id"] == "c_told"]
    body["contributions"] = [
        {**row, "id": key, "subject": subject, "content": text}
        for key, (subject, text, _) in written.items()
    ]
    body["contribution_states"] = [
        {"contribution_id": key, "state": "note" if key.startswith("e_") else "pending",
         "decision": None, "error_class": None}
        for key in written
    ]  # fmt: skip
    body["page"] = {"limit": 50, "total": len(written), "next_before_id": None}
    out = _console(
        answers,
        """await open("dock", "Record");
        const briefs = page.all(".scope-brief").map((b) => b.textContent), entries = [];
        const states = page.all(".scope-panel .scope-rows .ds-state").map((s) => s.textContent);
        for (let i = 0; i < briefs.length; i += 1) {
          await page.click(page.all(".scope-open")[i]);
          await idle();
          entries.push(page.text(".scope-entry"));
          await page.click(page.all(".scope-open")[i]);
        }
        return { briefs, states, entries, text: panel() };""",
    )
    assert out["briefs"] == [words for _, _, words in written.values()]
    assert set(out["states"]) == {"Notice of a change", "Engine note"}
    # The engine's subjects and its form stay out of the list, and its own text is one click away.
    for word in ("manager-refresh", "change-emission-failed", "source scope:", "[Input change"):
        assert word not in out["text"]
    entries = dict(zip(written, out["entries"], strict=True))
    for key, (_, _, words) in written.items():
        assert words in entries[key] and "As the engine wrote it" in entries[key]
    assert "Before: Trucks at ten." in entries["n_amended"]
    assert "Corrected by: Noon." in entries["n_corrected"]
    assert "Two rules now say when to open." in entries["n_chain"]
    # A change that names only ids is told with the directive's own text, from its history.
    assert "Unload everything at gate 2." in entries["n_ids"]


def test_the_records_filters_find_each_kind_of_entry(answers: Any) -> None:
    out = _console(
        answers,
        """await open("dock", "Record");
        const found = {};
        const names = ["Accepted", "Declined", "Waiting", "Replacements", "Refresh pending"];
        for (const name of [...names, "Engine notes"]) {
          await press(name, page.one(".ds-chips"));
          found[name] = page.all(".scope-brief").map((b) => b.textContent);
        }
        await press("Removed 3");
        return { found, removed: page.text(".scope-panel .scope-rows"), told: panel() };""",
    )
    found = out["found"]
    assert found["Declined"] == ["The summer party was fun."]
    assert found["Replacements"] == ["Unload cold goods at gate 3 only, please."]
    assert found["Refresh pending"] == [
        "Harbour Freight's directive was replaced: Drive at walking speed inside every building."
    ]
    assert found["Engine notes"] == [
        "Harbour Freight's directive was added: No deliveries on Fridays.",
        "The context was shortened from 900 to 380 words, to fit its budget. "
        "1 note dropped: c_crane.",
    ]
    assert [text.split()[0] for text in found["Waiting"]] == ["Close", "The", "Harbour"]
    assert len(found["Accepted"]) == 3
    removed = out["removed"]
    assert removed.index("Shortened to fit the word budget") < removed.index(
        "Leave the yard lamp on."
    )
    assert "Before" in removed and "Closest now" in removed
    assert "Gate 3 has the only cold store with a working door." in removed
    assert "Nothing close to it." in removed


def test_an_entry_opens_with_everything_known_about_it(answers: Any) -> None:
    out = _console(
        answers,
        """await open("dock", "Record");
        const said = {};
        const notes = ["Close gate 1", "Unloading at gate 3", "The scale shows"];
        for (const words of [...notes, "The cold store at gate 3", "Unload cold goods"]) {
          await row(words);
          said[words] = page.text(".scope-entry");
        }
        return { said, open: count(".scope-entry") };""",
    )
    said = out["said"]
    assert out["open"] == 1
    held = said["Close gate 1"]
    assert "What the judge said: A rule for everyone at the dock." in held
    assert "Sent by Dock, loading · session s_31" in held and "c_held" in held
    assert "HTTP" in held
    assert (
        "Outcome for c_gateUnload cold goods at gate 3 only, please." in said["Unloading at gate 3"]
    )
    stuck = said["The scale shows"]
    assert "JudgeTimeout after 2 attempts" in stuck
    assert stuck.count("No answer in 120 seconds.") == 2
    assert "Closest now" in said["The cold store at gate 3"]
    assert "Replaces c_lamp" in said["Unload cold goods"]
    assert "Ends on 2027-03-31" in said["Unload cold goods"]


def test_an_id_in_another_tab_opens_that_entry_alone(answers: Any) -> None:
    out = _console(
        answers,
        """await open("dock");
        await press("c_door");
        const one = { tab: page.text('[aria-selected="true"]'), entries: count("[data-entry]"),
          text: page.text("[data-entry]"), chips: count(".ds-chips") };
        await press("← The whole record");
        return { one, chips: count(".ds-chips"),
          pressed: page.text('.ds-chips [aria-pressed="true"]') };""",
    )
    assert out["one"]["tab"] == "Record"
    assert (out["one"]["entries"], out["one"]["chips"]) == (1, 0)
    assert "The ones at gates 1 and 2 do not." in out["one"]["text"]
    assert out["chips"] == 1
    assert out["pressed"].startswith("All")


# -- About -----------------------------------------------------------------------------------------


def test_about_says_what_the_scope_is_and_what_it_is_connected_to(answers: Any) -> None:
    out = _console(
        answers,
        """const facts = () => Object.fromEntries(page.all(".scope-facts dt").map((dt,
          i) => [dt.textContent, page.all(".scope-facts dd")[i].textContent]));
        await open("dock", "About");
        const dock = facts();
        await press("Night shift", page.one(".scope-facts"));
        const next = { title: page.text(".ds-panel .ds-title"),
          tab: page.text('[aria-selected="true"]') };
        const budgets = {};
        for (const id of ["company", "office"]) { await open(id, "About"); budgets[id] = facts(); }
        return { dock, next, budgets };""",
    )
    dock = out["dock"]
    assert (dock["Above"], dock["Below"]) == ("Harbour Freight", "Night shift")
    assert (dock["Reads"], dock["Read by"]) == ("Office", "Office")
    assert (dock["Name"], dock["ID"], dock["Layer"]) == ("Dock", "dock", "Teams")
    assert "#16a34a" in dock["Colour"]
    assert dock["Read"] == "in 14 sessions of the last 30 days"
    assert dock["Summary version"] == "12"
    assert dock["Word budget"] == "400 words of context, set for this scope · 41 used"
    assert "set for the whole fleet" in out["budgets"]["company"]["Word budget"]
    assert "the default" in out["budgets"]["office"]["Word budget"]
    assert out["budgets"]["office"]["Last learned"] == "Never"
    assert out["next"] == {"title": "Night shift", "tab": "Holds"}


def test_a_scope_without_a_description_is_marked_with_the_way_to_fix_it(answers: Any) -> None:
    out = _console(
        answers,
        """await open("night");
        const lede = page.text(".scope-lede");
        await press("Why it matters, and how to add one");
        const about = section("Description").textContent;
        await press("Edit fleet", section("Description"));
        return { lede, about, page: page.text(".shell-main") };""",
    )
    assert "No description" in out["lede"]
    assert "no note is declined as irrelevant" in out["about"]
    assert "“Work at the dock between 22:00 and 06:00.”" in out["about"]
    assert "strata fleet describe night" in out["about"]
    assert "fleet.yaml" in out["page"]


# -- the frame -------------------------------------------------------------------------------------


def test_escape_closes_the_panel_and_gives_the_focus_back_to_the_graph(answers: Any) -> None:
    out = _console(
        answers,
        """await page.tabTo(node("dock"));
        await page.fire(node("dock"), "keydown", { key: "Enter" });
        await idle();
        await row("Wear a helmet");
        await press("Retire…");
        await escape(page.one("dialog input"));
        const inside = count(".ds-panel");
        await press("Cancel", page.one("dialog"));
        await press("Replace…");
        await escape(page.one(".scope-form textarea"));
        const typing = count(".ds-panel");
        await escape(page.button("← Back"));
        return { inside, typing, after: count(".ds-panel"), lit: lit(),
          focus: document.activeElement.getAttribute("data-scope") };""",
    )
    assert (out["inside"], out["typing"], out["after"]) == (1, 1, 0)
    assert out["lit"] == []
    assert out["focus"] == "dock"


def test_every_control_of_the_panel_is_a_button_or_a_field(answers: Any) -> None:
    """So each is reached and pressed from the keyboard;
    the tabs also move with the arrow keys."""
    out = _console(
        answers,
        """await open("dock");
        const first = page.all('[role="tab"]')[0];
        await page.tabTo(first);
        await page.fire(first, "keydown", { key: "ArrowRight" });
        await idle();
        const moved = page.text('[aria-selected="true"]');
        const odd = [];
        for (const name of ["Holds", "Agents see", "Publishes", "Record", "About"]) {
          await tab(name);
          for (const el of page.all(".ds-panel [tabindex], .ds-panel [role]")) {
            if (!["BUTTON", "SVG", "svg"].includes(el.nodeName) && !["tabpanel", "tablist",
              "group"].includes(el.getAttribute("role"))) odd.push(el.nodeName);
          }
        }
        return { moved, odd };""",
    )
    assert out == {"moved": "Agents see", "odd": []}


def test_a_link_to_a_scope_inherits_nothing_from_the_one_before(answers: Any) -> None:
    out = _console(
        answers,
        """await open("dock", "Record");
        await press("Declined");
        await open("company");
        const next = page.text('[aria-selected="true"]');
        await open("dock", "Record");
        const chip = page.text('.ds-chips [aria-pressed="true"]');
        await tab("Holds");
        await row("Unload cold goods");
        await open("office");
        const other = { lit: lit(), details: count(".scope-directive") };
        await search("gate");
        await press("Settings");
        await press("Graph");
        return { next, chip, other, panel: count(".ds-panel"),
          query: page.one('input[type="search"]').value };""",
    )
    assert out["next"] == "Holds"
    assert out["chip"].startswith("All")
    assert out["other"] == {"lit": [], "details": 0}
    assert out["panel"] == 0
    assert out["query"] == ""


# -- search ----------------------------------------------------------------------------------------


def test_the_search_covers_every_scope_and_shows_the_scopes_on_the_graph(answers: Any) -> None:
    out = _console(
        answers,
        """await search("gate");
        return {
          titles: titles(), rows: page.all(".graph-side .scope-rows").map((r) => r.textContent),
            marks: page.all("mark").map((m) => m.textContent),
          here: lit(), near: near(), dim: dim(),
            asked: page.asked.filter((u) => u.includes("/search")).length,
        };""",
    )
    assert [t.rstrip("–+") for t in out["titles"]] == [
        "Scopes1",
        "Directives2",
        "Context1",
        "Published1",
        "Only in the record: agents do not see these1",
    ]
    # One row for a directive, however many scopes it reaches.
    assert "Set in Dock · also binds 1 scope" in out["rows"][1]
    assert "Set by you, the operator, at Harbour Freight · also binds 1 scope" in out["rows"][1]
    assert "Published by Dock · read by 1 scope" in out["rows"][3]
    assert "Held for your review · Dock" in out["rows"][4]
    assert set(out["marks"]) == {"Gate", "gate"}
    assert out["here"] == ["dock"]
    assert out["near"] == ["company", "night"]
    assert out["dim"] == ["office"]
    assert out["asked"] == 1


def test_a_search_that_finds_too_much_says_what_it_shows(answers: Any) -> None:
    answers["/search?q=gate"]["counts"] = {"held": 2, "received": 9000, "record": 620}
    out = _console(answers, """await search("gate"); return { text: panel(), titles: titles() };""")
    assert (
        "these are the newest: 4 of 9,000 in what they read from others, 1 of 620 only in the "
        "record. Add a word to find fewer."
    ) in out["text"]
    # a number beside a group would be taken for all that there is
    assert [t.rstrip("–+") for t in out["titles"]] == [
        "Scopes1",
        "Directives",
        "Context1",
        "Published",
        "Only in the record: agents do not see these",
    ]
    assert "also binds at least 1 scope" in out["text"]


def test_a_result_opens_the_part_of_the_scope_where_it_is(answers: Any) -> None:
    out = _console(
        answers,
        """const where = () => ({ title: page.text(".ds-panel .ds-title"),
          tab: page.text('[aria-selected="true"]'), details: count(".scope-directive"),
            entry: page.all("[data-entry]").map((e) => e.getAttribute("data-entry")) });
        const seen = {};
        for (const words of ["Hand the keys in", "Send cold goods", "Close gate 1"]) {
          await search("");
          await search("gate");
          await row(words);
          seen[words] = where();
        }
        return seen;""",
    )
    assert out["Hand the keys in"] == {
        "title": "Harbour Freight", "tab": "Holds", "details": 1, "entry": [],
    }  # fmt: skip
    assert out["Send cold goods"]["tab"] == "Publishes"
    assert out["Close gate 1"]["entry"] == ["c_held"]


def test_a_search_with_no_results_or_no_answer_says_so(answers: Any) -> None:
    answers["/search?q=broken"] = {"broken": "the database is locked"}
    out = _console(
        answers,
        """await search("g");
        const short = [count(".ds-panel"),
          page.asked.filter((u) => u.includes("/search")).length];
        await search("zebra");
        const none = panel();
        await search("broken");
        const failed = panel();
        await escape(page.button("Close"));
        return { short, none, failed, after: count(".ds-panel"),
          query: page.one('input[type="search"]').value };""",
    )
    assert out["short"] == [0, 0]
    assert "No scope holds, publishes or has a record of anything about this." in out["none"]
    assert "Could not search." in out["failed"] and "the database is locked" in out["failed"]
    assert (out["after"], out["query"]) == (0, "")


def test_needs_you_leads_to_the_record_of_a_scope(answers: Any) -> None:
    answers["/settings"] = {"settings": []}
    answers["/attention"] = {"count": 1, "judge_worded": [], "items": [{
        "kind": "waiting", "group": "waiting", "scope_id": "dock", "ids": ["c_door"],
        "what": "A note in dock waits.", "why": "Nothing judged it.", "actions": [],
        "created_at": "2026-12-24T10:00:00Z", "fingerprint": "f1",
    }]}  # fmt: skip
    out = _console(
        answers,
        """await press("1 needs you");
        await press("Open the record");
        return { title: page.text(".ds-panel .ds-title"),
          tab: page.text('[role="tab"][aria-selected="true"]') };""",
    )
    assert out == {"title": "Dock", "tab": "Record"}


# -- against the real server -----------------------------------------------------------------------


def _texts(layer: dict[str, Any]) -> tuple[list[str], list[str]]:
    """The subjects and the texts of one layer of a perspective, in its order."""
    memory = layer.get("operator_memory") or layer.get("summary") or layer
    items = layer["publication"]["items"] if "publication" in layer else memory["directives"]
    context = (layer.get("summary") or {}).get("context")
    subjects = [item["subject"] for item in items if item["subject"]]
    return subjects, [item["content"] for item in items] + ([context] if context else [])


@pytest.mark.parametrize("scope", ["g_shop", "g_till", "g_site"])
async def test_agents_see_is_word_for_word_what_the_mcp_server_gives_an_agent(
    world: Any,  # noqa: F811
    scope: str,
) -> None:
    """One store, read twice: by an agent through the MCP server, and by the Console's page."""
    given, _ = await _agent_answer(world, scope)
    layers = json.loads(given)["layers"]
    with TestClient(create_app(settings=get_settings())) as http:
        listed = http.get("/scopes").json()["scopes"]
        parts = ["summary", "knowledge", "perspective", "retirement-candidates"]
        paths = ["/scopes", "/staleness", "/attention", f"/removals?scope={scope}"]
        paths += [f"/scopes/{s['id']}/{part}" for s in listed for part in parts]
        paths += [f"/scopes/{s['id']}/operator-evidence?all=true" for s in listed]
        real = {path: http.get(path).json() for path in paths}
    out = _node(
        OPEN.replace("=== 4", f"=== {len(listed)}")
        + """await open(scope, "Agents see");
        const all = (layer, name) => layer.querySelectorAll(name).map((el) => el.textContent);
        return page.all("[data-layer]").map((layer) => ({
          head: head(layer).textContent,
          texts: [all(layer, ".scope-subject"), all(layer, ".scope-text")],
        }));""",
        answers=real,
        scope=scope,
    )
    assert [layer["texts"] for layer in out] == [list(_texts(layer)) for layer in layers]
    for shown, layer in zip(out, layers, strict=True):
        assert ("does not bind" in shown["head"]) is not layer["binding"]


def _ask_everything(w: Any) -> None:
    """Leaves one thing of each kind that a scope can be asked for, in the way the engine does."""

    def send(text: str) -> str:
        sent = w.store.append_contribution(
            scope_id="g_till", content=text, proposed_classification="directive", subject="asked",
            supersedes=None, contributor=record.ContributorRef("g_till", "desk", "s_1", "t"),
        )  # fmt: skip
        return sent.id

    def judge(text: str, decision: Any, **more: Any) -> None:
        w.store.record_judgment(
            contribution_id=send(text), decision=decision, judged_by="judge", **more
        )

    note = record.PendingNoticeInput
    judge("Paint the till.", "decline", pending_notices=[note("declined", "Not about sales.")])
    judge("Count coins twice.", "accept_as_context",
          pending_notices=[note("not_stored", "It is already known.")])  # fmt: skip
    judge("Close at six.", "accept_as_context", directive_proposals=[
        record.DirectiveProposalInput("wording", "Close the till at six."),
    ])  # fmt: skip
    w.store.open_retirement_candidate(
        directive_id="c_float", scope_id="g_till", ground="judge_proposal", note="Cards only now."
    )
    held = send("Never open on Sundays.")
    summary = w.summaries.read("g_till")
    verdict = ScopeManagerJudgment(
        decision="accept_as_directive",
        reasoning="A rule for the till.",
        directive_ops=[DirectiveOp(op="append", contribution_id=held)],
        new_summary=summary,
    )  # fmt: skip
    w.store.record_judgment(
        contribution_id=held, decision="accept_as_directive", judged_by="judge",
        held_payload=review.encode_held(verdict.model_dump_json(), summary.version),
    )  # fmt: skip
    w.store.append_restore_request(
        scope_id="g_till", directive_id="c_old", reason="It is cold again.", actor_session_id="s_1"
    )
    stuck = send("Buy more paper.")
    for _ in range(3):
        w.store.record_judgment_attempt(contribution_id=stuck, error_class="JudgeTimeout")


def test_every_tab_draws_what_the_server_really_sends(world: Any) -> None:  # noqa: F811
    """A store with one of everything that can wait on a scope, and what the engine writes itself.

    The page's answers are the server's: what it asks for and does not have yet is fetched, and the
    page is opened again."""
    _ask_everything(world)
    change_events.emit(
        fleet=world.fleet, record_store=world.store, item="c_friday", kind="directive_appended",
        source_scope_id="g_shop", after="No deliveries on Fridays.",
    )  # fmt: skip
    script = (
        OPEN.replace("=== 4", "=== 5")
        + """
        await open("g_till", "Agents see");
        const asked = section("Asked of").querySelectorAll("li").map((li) => li.textContent);
        const drawn = {};
        for (const name of ["Holds", "Agents see", "Publishes", "Record", "About"]) {
          await tab(name);
          drawn[name] = panel();
        }
        return { asked, drawn, errors: page.errors, urls: page.asked };"""
    )
    with TestClient(create_app(settings=get_settings())) as http:
        pending = http.get("/scopes/g_till/perspective").json()["pending"]
        real = {path: http.get(path).json() for path in ("/scopes", "/scopes/g_till/perspective")}
        for _ in range(6):
            out = _node(script, answers=real)
            urls = {url.replace("http://127.0.0.1:8000", "") for url in out["urls"]}
            missing = {url for url in urls if url.startswith("/")} - set(real)
            if not missing:
                break
            for path in missing:
                answer = http.get(path)
                assert answer.status_code == 200, (path, answer.text)
                real[path] = answer.json()
    assert not missing and out["errors"] == []
    kinds = [item["kind"] for item in pending["items"]]
    assert set(kinds) == set(HOW_TO_HANDLE) and kinds.count("held_review") == 2
    for shown, item in zip(out["asked"], pending["items"], strict=True):
        about = item["about"]
        assert ASKED[item["kind"]][0] in shown and item["reason"] in shown
        for key in ("contribution_id", "directive_id", "text", "content"):
            assert about.get(key, "") in shown
    assert all("could not be shown" not in text for text in out["drawn"].values())
    assert "Shop's directive was added: No deliveries on Fridays." in out["drawn"]["Record"]
    assert "Input change" not in out["drawn"]["Record"]


def test_the_search_leaves_out_what_the_engine_wrote(world: Any) -> None:  # noqa: F811
    """A change of one directive leaves a notice with its text in every scope below."""
    change_events.emit(
        fleet=world.fleet, record_store=world.store, item="c_friday", kind="directive_appended",
        source_scope_id="g_org", after="No deliveries on Fridays.",
    )  # fmt: skip
    below = ("g_shop", "g_farm", "g_till", "g_site")
    notes = [c for scope in below for c in world.store.list_contributions(scope_id=scope)]
    told = [c for c in notes if "Fridays" in c.content]
    assert len(told) >= 2 and all(record.is_refresh_notice(c.subject) for c in told)
    sent = world.store.append_contribution(
        scope_id="g_till", content="Buy flour on Fridays.", proposed_classification="context",
        subject=None, supersedes=None,
        contributor=record.ContributorRef("g_till", "desk", "s_1", "t"),
    )  # fmt: skip
    with TestClient(create_app(settings=get_settings())) as http:
        found = http.get("/search", params={"q": "friday"}).json()
    assert found["counts"] == {"held": 0, "received": 0, "record": 1}
    assert [row["id"] for row in found["record"]] == [sent.id]


def _names(kind: type, **nested: Any) -> dict[str, Any]:
    return {field.name: nested.get(field.name) for field in fields(kind)}


def _unknown(ours: Any, real: Any, at: str) -> list[str]:
    """The keys of *ours* that *real* does not have. A real list stands for all of its rows."""
    if isinstance(ours, list) and isinstance(real, list) and real:
        rows = [row for row in real if isinstance(row, dict)]
        merged = {k: v for row in rows for k, v in row.items() if v not in (None, [], {})}
        merged = {**{k: None for row in rows for k in row}, **merged}
        return [key for item in ours for key in _unknown(item, merged, f"{at}[]")]
    if isinstance(ours, dict) and isinstance(real, dict):
        new = [f"{at}.{key}" for key in ours if key not in real]
        return new + [k for key in ours if key in real
                      for k in _unknown(ours[key], real[key], f"{at}.{key}")]  # fmt: skip
    return []


# What the server adds only when there is something to say, and the store of this test has none of.
SOMETIMES = {"pending", "annotation", "review", "ends", "origin_scope_id", "description_suggestion"}


def test_the_invented_answers_have_the_shape_of_the_real_ones(
    world: Any,  # noqa: F811
    answers: Any,
) -> None:
    """Each key that the fixture invents is one that the real route, or the row it sends, has."""
    asked = {
        "/scopes": "/scopes",
        "/staleness": "/staleness",
        "/attention": "/attention",
        "/scopes/dock/summary": "/scopes/g_till/summary",
        "/scopes/dock/knowledge": "/scopes/g_till/knowledge",
        "/scopes/dock/perspective": "/scopes/g_site/perspective",
        "/removals?scope=dock": "/removals?scope=g_till",
        "/directives/c_gate/binds": "/directives/c_hours/binds",
        "/history/c_old_gate": "/history/c_float",
        "/scopes/dock/record?limit=50": "/scopes/g_till/record?limit=50",
        "/scopes/dock/record/c_door": "/scopes/g_till/record/c_plain",
        "/scopes/dock/declines?limit=1": "/scopes/g_till/declines?limit=1",
        "/search?q=gate": "/search?q=the",
    }
    with TestClient(create_app(settings=get_settings())) as http:
        gone = http.post("/scopes/g_till/directives/c_float/retire", json={"reason": "No coins."})
        assert gone.status_code == 200, gone.text
        real = {ours: http.get(path).json() for ours, path in asked.items()}
    act = _names(record.PublicationAct, proposer=_names(record.ContributorRef))
    correction = _names(record.ClaimCorrection)
    real["/scopes/dock/record?limit=50"].update(
        judgment_attempts=[_names(record.JudgmentAttempt)],
        condensation_drops=[_names(record.CondensationDrop)],
    )
    real |= {
        "/scopes/company/operator-evidence?all=true": {
            "evidence": [_names(record.OperatorEvidence)]
        },
        "/scopes/dock/retirement-candidates": {
            "candidates": [{**_names(record.RetirementCandidate), "display": None}]
        },
        "/scopes/dock/publication": {"items": [_names(PublishedItem)]},
        "/scopes/dock/publication/record": {
            "acts": [act],
            "judgments": [_names(record.PublicationJudgment)],
            "judgment_attempts": [_names(record.PublicationJudgmentAttempt)],
            "act_states": [_names(record.PublicationActState)],
        },
        "/scopes/dock/correction-withdrawals": {
            "withdrawals": [{"act": act, "correction": correction, "carrier_check": None,
                             "reader_count": 0, "method": "verbatim"}],
            "unresolved": [_names(record.ClaimCarrierCheck)],
        },
    }  # fmt: skip
    unknown = [key for path, body in real.items() for key in _unknown(answers[path], body, path)]
    # What this store has no example of. A line of context leaves memory only with a judge; the
    # tests of S6c pin its two extra keys. Each directive here has a subject; without one it says
    # why, in the two keys that a line of context has.
    lines = {
        "/scopes/dock/knowledge.directives[].items[].reason",
        "/scopes/dock/knowledge.directives[].items[].reason_text",
        "/removals?scope=dock.removals[].sentences",
        "/removals?scope=dock.removals[].before_125",
    }
    left = {key for key in unknown if key.rsplit(".", 1)[-1] not in SOMETIMES} - lines
    assert left == set()
