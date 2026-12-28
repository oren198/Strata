"""A scope list opened from its button takes what is typed at once (#334)."""

from __future__ import annotations

import shutil

import pytest

from tests.test_126_s18_searchable_picker import HARNESS
from tests.test_console_graph_shell import _node

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def test_a_list_opened_from_the_keyboard_is_filtered_by_what_is_typed_next() -> None:
    out = _node(
        HARNESS
        + """
        const opts = Array.from({ length: 12 }, (_, i) => ({ id: `s_${i}`, label: `Team ${i}` }));
        const pick = (collapsible) => React.createElement(DS.SearchablePicker, {
          options: opts, selected: "", onChange: () => {}, collapsible,
        });
        const inline = mount(pick(false));
        await page.wait(30);
        const inlineTookFocus = inline.querySelector("input") === document.activeElement;
        const slot = mount(pick(true));
        await page.wait(30);
        const toggle = slot.querySelector(".ds-pick-toggle");

        const open = async () => {
          await page.tabTo(toggle);
          await page.fire(toggle, "click"); // what Enter or Space on a button sends
          return document.activeElement === slot.querySelector('input[type="search"]');
        };
        const focused = await open();
        await page.set(document.activeElement, "11");
        const shown = slot.querySelectorAll(".ds-pick-list button").map((b) => b.textContent);
        await page.fire(document.activeElement, "keydown", { key: "Escape" });
        const back = document.activeElement === toggle;
        const again = await open();
        return { inlineTookFocus, focused, shown, back, again };
        """
    )

    assert out == {
        "inlineTookFocus": False,
        "focused": True,
        "shown": ["Team 11"],
        "back": True,
        "again": True,
    }
