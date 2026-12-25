"""S8: the Console's "Needs you" page, drawn by its own files over tests/console_dom.js."""

from __future__ import annotations

import shutil
from typing import Any

import pytest

from tests.test_console_graph_shell import _harbour, _node

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

OPEN = """
const posted = [];
const answer = async (path, options) => {
  if (path === "/scopes") {
    const { strata, scopes, edges } = world;
    return { status: 200, body: { strata, scopes, edges, fleet_file_warning: null } };
  }
  if (path === "/held/hc_1") return { status: 200, body: world.held };
  if (path === "/attention/act") {
    const body = JSON.parse(options.body);
    posted.push(body);
    if (world.stale) return { status: 409, body: { detail: "This is no longer offered." } };
    world.items = world.items.filter((i) => i.fingerprint !== body.fingerprint);
    return { status: 200, body: { done: true } };
  }
  if (path === "/attention") {
    const items = world.items;
    return { status: 200, body: { count: items.length, items, judge_worded: [] } };
  }
  if (path === "/settings") {
    const value = world.key ? "set" : "not set";
    return { status: 200, body: { settings: [{ key: "judge API key", value }] } };
  }
  return { status: 404, body: { detail: "not in this test" } };
};
const page = require(DOM).open(UI, { answer });
await page.until(() => page.all(".shell-top .ds-needs-you").length > 0, "the top bar");
const open = async () => {
  await page.click(page.one(".shell-top .ds-needs-you"));
  const shown = () => page.all("[data-item]").length + page.all(".ds-empty").length > 0;
  await page.until(shown, "the list");
};
const press = async (label) => page.click(page.one(`[data-item] button[data-run="${label}"]`));
const confirm = async () => page.fire(page.one("dialog form"), "submit");
"""


def _item(kind: str, run: str, *needs: str, **more: Any) -> dict[str, Any]:
    action = {"label": "Do it", "cli": "strata x", "run": run, "needs": list(needs)}
    action |= {"spends": more.pop("spends", False), "args": {}}
    return {
        "kind": kind,
        "group": more.pop("group", "waiting"),
        "scope_id": "dock",
        "ids": ["c_1"],
        "what": f"Something about {kind}.",
        "why": "Because.",
        "actions": [action],
        "fingerprint": kind,
        **more,
    }


def _page(script: str, items: list[dict[str, Any]], **more: Any) -> Any:
    world = {**_harbour(), "items": items, "key": True, **more}
    return _node(OPEN + script, world=world)


def test_the_top_bar_counts_and_an_empty_list_says_nothing_needs_you() -> None:
    out = _page(
        """
        const count = () => page.text(".shell-top .ds-needs-you");
        await page.until(() => count() === "Nothing needs you", "the count");
        await open();
        return page.text(".ds-empty");
        """,
        [],
    )

    assert "Nothing needs you" in out


def test_faults_and_waiting_entries_are_listed_with_their_words() -> None:
    items = [
        _item("text_differs", "use_sent_text", group="fault", sent_text="A b.", stored_text="A c."),
        _item("held", "held_approve"),
    ]
    items[1]["actions"].append({"label": "Read it", "cli": "strata read-it"})
    out = _page(
        """
        const count = () => page.text(".shell-top .ds-needs-you");
        await page.until(() => count() === "2 need you", "the count");
        await open();
        const order = page.all("[data-item]").map((n) => n.getAttribute("data-item"));
        return { text: page.root.textContent, order, diff: page.all(".ds-diff").length };
        """,
        items,
    )

    assert out["order"] == ["text_differs", "held"] and out["diff"] == 1
    # a command is shown only for what the page cannot do itself
    assert "strata x" not in out["text"]
    for words in ("Something about held.", "Because.", "strata read-it"):
        assert words in out["text"]


def test_an_action_is_confirmed_before_it_is_sent() -> None:
    out = _page(
        """
        await open();
        await press("dismiss_note");
        const before = posted.length;
        await page.set(page.one("dialog input[type=\\"text\\"]"), "Out of date.");
        await confirm();
        await page.until(() => page.all("[data-item]").length === 0, "the entry gone");
        return { before, posted };
        """,
        [_item("judge_failed", "dismiss_note", "reason", group="fault")],
    )

    assert out["before"] == 0
    assert out["posted"] == [
        {"fingerprint": "judge_failed", "action": "dismiss_note", "reason": "Out of date."}
    ]


def test_a_judge_action_says_it_spends_and_is_off_without_a_key() -> None:
    item = _item("undelivered_notice", "refresh", spends=True)
    with_key = _page('await open(); await press("refresh"); return page.text("dialog");', [item])
    without = _page(
        """
        await open();
        const button = page.one('[data-item] button[data-run="refresh"]');
        return { off: button.hasAttribute("disabled"), text: page.text("[data-item]") };
        """,
        [item],
        key=False,
    )

    assert "spends tokens" in with_key
    assert without["off"] and "no judge API key" in without["text"]


def test_a_refused_action_shows_the_servers_words() -> None:
    out = _page(
        """
        await open();
        await press("held_approve");
        await confirm();
        await page.until(() => page.root.textContent.includes("no longer offered"), "the refusal");
        return posted.length;
        """,
        [_item("held", "held_approve")],
        stale=True,
    )

    assert out == 1


def test_days_are_asked_for_and_sent_as_a_number() -> None:
    out = _page(
        """
        await open();
        await press("snooze_candidate");
        await page.set(page.one("dialog input[type=\\"text\\"]"), "Keep.");
        await page.set(page.one("dialog input[type=\\"number\\"]"), "30");
        await confirm();
        await page.until(() => posted.length === 1, "the write");
        return posted[0];
        """,
        [_item("operator_candidate", "snooze_candidate", "reason", "days")],
    )

    assert out["days"] == 30


def test_the_graph_counts_what_needs_you_per_scope() -> None:
    out = _page(
        """
        await page.until(() => page.all(".graph-needs").length > 0, "a mark on the graph");
        return page.all(".graph-node").map((n) => [
          n.getAttribute("data-scope"),
          n.querySelectorAll(".graph-needs").length,
          n.getAttribute("aria-label"),
        ]);
        """,
        [_item("held", "held_approve"), _item("alert", "ack_alert", "reason")],
    )

    marks = {scope: (count, label) for scope, count, label in out}
    assert marks["dock"][0] == 1 and "2 need you" in marks["dock"][1]
    assert marks["office"][0] == 0


def test_the_graph_reads_the_list_once_however_many_scopes_there_are() -> None:
    out = _page(
        """
        await page.until(() => page.all(".graph-needs").length > 0, "a mark on the graph");
        await page.wait(200);
        return page.asked.filter((u) => u.endsWith("/attention")).length;
        """,
        [_item("held", "held_approve")],
    )

    assert out == 1


def test_scopes_are_named_as_on_the_graph_and_quoted_words_are_left_alone() -> None:
    items = [_item("held", "held_approve", what='A note in dock: "keep dock dry".')]
    out = _page(
        """
        await open();
        const shown = page.text("[data-item]");
        await press("held_approve");
        const name = world.scopes.find((s) => s.id === "dock").name;
        return { shown, dialog: page.text("dialog"), name };
        """,
        items,
    )

    said = f'A note in {out["name"]}: "keep dock dry".'
    assert said in out["shown"] and said in out["dialog"]


def test_a_held_condensation_is_read_on_the_page_and_decided_from_there() -> None:
    item = _item("held", "held_approve")
    item["ids"] = ["hc_1"]
    item["actions"].insert(0, {"label": "Read it", "cli": "strata operator review show hc_1"})
    held = {
        "id": "hc_1", "reason": "900 -> 20 words (rule A)", "old_words": 900, "new_words": 20,
        "current_context": "The old long text.", "proposed_context": "The short text.",
        "dropped_note_ids": ["c_9"], "dropped_notes": [{"id": "c_9", "text": "The host moved."}],
    }  # fmt: skip
    out = _page(
        """
        await open();
        const commands = page.all("[data-item] code").length;
        await page.click(page.one("[data-item] button[data-read]"));
        await page.until(() => page.all(".ds-held-view").length > 0, "the held text");
        const view = page.text(".ds-held-view");
        await page.click(page.one('.ds-held-view button[data-run="held_approve"]'));
        const left = page.all(".ds-held-view").length;
        await confirm();
        return { commands, view, left, posted };
        """,
        [item],
        held=held,
    )

    for words in (
        "The new version is much shorter: 20 words instead of 900.",
        "The host moved.",
        "The old long text.",
        "The short text.",
        "c_9",
    ):
        assert words in out["view"]
    assert (out["commands"], out["left"]) == (0, 0)
    assert out["posted"] == [{"fingerprint": "held", "action": "held_approve"}]
    assert "rule A" not in out["view"]


def test_an_action_that_was_not_recorded_is_still_done_and_says_so() -> None:
    out = _node(
        OPEN.replace("body: { done: true }", "body: { done: true, recorded: false }")
        + """
        await open();
        await press("ack_alert");
        await confirm();
        const said = "Done; it could not be added to the history.";
        await page.until(() => page.root.textContent.includes(said), "the word");
        return page.all("[data-item]").length;
        """,
        world={**_harbour(), "items": [_item("alert", "ack_alert")], "key": True},
    )

    assert out == 0
