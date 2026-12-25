"""The Console's scope panel and its search (issues #288 and #304, S7).

A scope opens beside the graph with five tabs: Holds, Agents see, Publishes, Record and About. The
page runs as in tests/test_console_graph_shell.py, on the answers of
tests/fixtures/console_scope_panel.yaml: four invented scopes, of which Dock has something of
everything and Office has nothing. Two tests use the real server instead: one for the shape of those
answers, one for the text of Agents see. What a browser's layout decides is checked by eye.
"""

from __future__ import annotations

import copy
import json
import shutil
from dataclasses import fields
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from strata import record_store as record
from strata.app import create_app
from strata.publication import PublishedItem
from strata.settings import get_settings
from tests.test_126_s6b_reads import _agent_answer, world  # noqa: F401
from tests.test_console_graph_shell import _node

ANSWERS = Path(__file__).resolve().parent / "fixtures" / "console_scope_panel.yaml"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

# `answers` can be changed while the page is open. `sent` is every write, in order; a route in
# `refuse` turns a write down with those words.
OPEN = """
const sent = [];
const refuse = {};
const answer = async (path, options) => {
  if (options.method && options.method !== "GET") {
    sent.push([path, JSON.parse(options.body)]);
    if (refuse[path]) return { status: 409, body: { detail: refuse[path] } };
    return { status: 200, body: { decision: "accept" } };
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
    assert "Two rules about gate 3 may disagree." in out["asked"]
    assert "An agent is shown 1 at a time; 2 are waiting." in out["asked"]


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
    assert len(out["acts"]) == 3
    assert out["acts"][0].startswith("Published Send cold goods to gate 3.")
    assert "What the judge said: It rests on a standing directive." in out["acts"][0]
    assert "Gate 2 takes cold goods." in out["acts"][1] and "withdraws act_1" in out["acts"][1]
    assert "pub_speed" in out["unsure"] and "gave no answer that could be read" in out["unsure"]


@pytest.mark.parametrize(
    ("press", "route", "body", "words"),
    [
        ("Restore…", "restore", {"reason": None}, "Restored: the item is back"),
        ("Keep withdrawn", "acknowledge", {}, "Kept withdrawn."),
    ],
)
def test_what_a_correction_withdrew_can_be_restored_or_kept(
    answers: Any, press: str, route: str, body: dict[str, Any], words: str
) -> None:
    confirm = 'await page.fire(page.one("dialog form"), "submit"); await idle();'
    out = _console(
        answers,
        f"""await open("dock", "Publishes");
        const row = section("Withdrawn by a correction").textContent;
        await press("{press}");
        const asked = sent.length, dialog = page.all("dialog").map((d) => d.textContent).join("");
        {confirm if route == "restore" else ""}
        return {{ row, asked, dialog, sent, dialogs: count("dialog"),
          flash: page.root.textContent }};""",
    )
    assert "Refuted claim: Dry goods can wait outside." in out["row"]
    assert "Corrected by: Rain ruined dry goods left outside." in out["row"]
    assert "the judge found the same claim in it · 2 readers told · pub_dry" in out["row"]
    if route == "restore":
        assert out["asked"] == 0
        assert "Dry goods can wait outside." in out["dialog"]
    assert out["sent"] == [[f"/scopes/dock/correction-withdrawals/pub_dry/{route}", body]]
    assert out["dialogs"] == 0
    assert words in out["flash"]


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
    assert len(out["first"]) == 8
    assert out["first"][0] == "Held for your review"
    assert out["first"][3] == "Refresh pending"
    assert "9 entries in all, newest first." in out["text"]
    assert "The newest 8 are shown." in out["text"]
    assert (
        "Separately: 3 sessions read this scope in the last 30 days and recorded nothing."
        in out["text"]
    )
    # A chip counts only once the whole record is read; what left memory is always read whole.
    assert out["chips"] == ["All", "Accepted", "Declined", "Waiting", "Removed 3", "Replacements",
                            "Refresh pending", "Engine notes"]  # fmt: skip
    assert out["after"] == ["All 9", "Accepted 4", "Declined 1", "Waiting 3", "Removed 3",
                            "Replacements 1", "Refresh pending 1", "Engine notes 1"]  # fmt: skip
    assert len(out["all"]) == 9
    assert out["more"] == 0
    assert out["last"].startswith("The crane is serviced")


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
    assert found["Refresh pending"] == ["Something this scope reads changed."]
    assert found["Engine notes"] == ["The word budget was reached."]
    assert [text.split()[0] for text in found["Waiting"]] == ["Close", "The", "Something"]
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
