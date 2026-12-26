"""Shared DS.SearchablePicker component (S18 item 3 / 15c): chips <=8, searchable list >8."""

from __future__ import annotations

import shutil

import pytest

from tests.test_console_graph_shell import _node

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

HARNESS = """
const answer = async (path) => {
  if (path === "/scopes") return { status: 200, body: { strata: [], scopes: [], edges: [] } };
  if (path === "/attention") {
    return { status: 200, body: { count: 0, items: [], judge_worded: [] } };
  }
  return { status: 404, body: {} };
};
const page = require(DOM).open(UI, { answer });
const mount = (el) => {
  const slot = document.createElement("div");
  document.body.appendChild(slot);
  ReactDOM.createRoot(slot).render(el);
  return slot;
};
"""


def test_eight_or_fewer_choices_render_chips_for_single_and_multi() -> None:
    out = _node(
        HARNESS
        + """
        const opts = Array.from({ length: 8 }, (_, i) => ({
          id: `s_${i}`, label: `Scope ${i}`, count: i === 0 ? 1200 : i,
        }));
        function SingleDemo() {
          const [sel, setSel] = React.useState("s_0");
          return React.createElement(DS.SearchablePicker, {
            options: opts, selected: sel, onChange: setSel,
          });
        }
        function MultiDemo() {
          const [sel, setSel] = React.useState(["s_1"]);
          return React.createElement(DS.SearchablePicker, {
            options: opts, selected: sel, onChange: setSel, multiple: true,
          });
        }
        const sSlot = mount(React.createElement(SingleDemo));
        const mSlot = mount(React.createElement(MultiDemo));
        await page.wait(30);

        const sChips = sSlot.querySelectorAll(".ds-chips button").length;
        const sToggle = sSlot.querySelectorAll(".ds-pick-toggle").length;
        const firstLabel = sSlot.querySelector(".ds-chips button").textContent;
        await page.click(sSlot.querySelectorAll(".ds-chips button")[2]);
        const sPressed = sSlot.querySelectorAll('.ds-chips button[aria-pressed="true"]')
          .map((b) => b.textContent);

        await page.click(mSlot.querySelectorAll(".ds-chips button")[3]);
        const mPressed = mSlot.querySelectorAll('.ds-chips button[aria-pressed="true"]')
          .map((b) => b.textContent);
        await page.click(mSlot.querySelectorAll(".ds-chips button")[1]);
        const mAfterToggleOff = mSlot.querySelectorAll('.ds-chips button[aria-pressed="true"]')
          .map((b) => b.textContent);
        return { sChips, sToggle, firstLabel, sPressed, mPressed, mAfterToggleOff };
        """
    )

    assert out["sChips"] == 8
    assert out["sToggle"] == 0
    assert "1,200" in out["firstLabel"]
    assert out["sPressed"] == ["Scope 2 2"]
    assert out["mPressed"] == ["Scope 1 1", "Scope 3 3"]
    assert out["mAfterToggleOff"] == ["Scope 3 3"]


def test_more_than_eight_choices_use_filter_button_and_searchable_list() -> None:
    out = _node(
        HARNESS
        + """
        const opts = Array.from({ length: 12 }, (_, i) => ({
          id: `g_dept_${i}`, label: `Department ${String(i).padStart(2, "0")}`, count: i + 1,
        }));
        function MultiPageFilter() {
          const [sel, setSel] = React.useState([]);
          return React.createElement(DS.SearchablePicker, {
            options: opts, selected: sel, onChange: setSel, multiple: true,
          });
        }
        const slot = mount(React.createElement(MultiPageFilter));
        await page.wait(30);

        const toggleText = slot.querySelector(".ds-pick-toggle").textContent;
        const closedList = slot.querySelectorAll(".ds-pick-list").length;
        await page.click(slot.querySelector(".ds-pick-toggle"));
        const openCount = slot.querySelectorAll(".ds-pick-list button").length;

        // Filter by text, pick two scopes, clear filter, verify both stay selected.
        await page.set(slot.querySelector('input[type="search"]'), "07");
        const filtered = slot.querySelectorAll(".ds-pick-list button").map((b) => b.textContent);
        await page.click(slot.querySelector(".ds-pick-list button"));
        await page.set(slot.querySelector('input[type="search"]'), "09");
        await page.click(slot.querySelector(".ds-pick-list button"));
        await page.set(slot.querySelector('input[type="search"]'), "");
        const chosen = slot.querySelectorAll('.ds-pick-list button[aria-pressed="true"]')
          .map((b) => b.textContent);
        const summary = slot.querySelector(".ds-pick-bar").textContent;

        // Escape closes the list.
        await page.fire(slot.querySelector(".ds-pick-panel"), "keydown", { key: "Escape" });
        const afterEscape = slot.querySelectorAll(".ds-pick-list").length;
        return { toggleText, closedList, openCount, filtered, chosen, summary, afterEscape };
        """
    )

    assert out["toggleText"] == "Filter by scope (12)"
    assert out["closedList"] == 0
    assert out["openCount"] == 12
    assert out["filtered"] == ["Department 078"]
    assert out["chosen"] == ["Department 078", "Department 0910"]
    assert "2 chosen" in out["summary"]
    assert out["afterEscape"] == 0


def test_single_choice_inline_mode_for_dialogs_and_collapsible_mode() -> None:
    out = _node(
        HARNESS
        + """
        const opts = Array.from({ length: 10 }, (_, i) => ({
          id: `s_${i}`, label: `Team ${i}`,
        }));
        function InlineDialogPicker() {
          const [sel, setSel] = React.useState("");
          return React.createElement(DS.SearchablePicker, {
            options: opts, selected: sel, onChange: setSel, collapsible: false, label: "Sits below",
          });
        }
        function CollapsibleSingle() {
          const [sel, setSel] = React.useState("");
          return React.createElement(DS.SearchablePicker, {
            options: opts, selected: sel, onChange: setSel,
          });
        }
        const inlineSlot = mount(React.createElement(InlineDialogPicker));
        const colSlot = mount(React.createElement(CollapsibleSingle));
        await page.wait(30);

        const inlineHasToggle = inlineSlot.querySelectorAll(".ds-pick-toggle").length;
        const inlineItems = inlineSlot.querySelectorAll(".ds-pick-list button").length;
        await page.set(inlineSlot.querySelector('input[type="search"]'), "Team 6");
        await page.click(inlineSlot.querySelector(".ds-pick-list button"));
        const inlinePicked = inlineSlot.querySelector('.ds-pick-list button[aria-pressed="true"]')
          .textContent;

        await page.click(colSlot.querySelector(".ds-pick-toggle"));
        await page.click(colSlot.querySelectorAll(".ds-pick-list button")[4]);
        const colOpenAfterPick = colSlot.querySelectorAll(".ds-pick-list").length;
        const colBarText = colSlot.querySelector(".ds-pick-bar").textContent;
        return { inlineHasToggle, inlineItems, inlinePicked, colOpenAfterPick, colBarText };
        """
    )

    assert out["inlineHasToggle"] == 0
    assert out["inlineItems"] == 10
    assert out["inlinePicked"] == "Team 6"
    assert out["colOpenAfterPick"] == 0
    assert "Team 4" in out["colBarText"]
