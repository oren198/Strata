"""S14 item 2: Escape closes a scope row's 'Change ▾' menu and returns focus to its button."""

from __future__ import annotations

import shutil

import pytest

from tests.test_126_s12b_forms import _run

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def test_escape_closes_the_change_menu_and_returns_focus_to_its_button() -> None:
    out = _run(
        """
        const opener = () => page.one('[data-scope="dock"] button[data-menu]');
        const items = () => page.all('[data-scope="dock"] button[data-form]');

        await page.click(opener());
        const opened = { count: items().length, expanded: opener().getAttribute("aria-expanded") };

        // Escape from an item inside the menu closes it and restores focus to Change ▾.
        const renameBtn = page.one('[data-scope="dock"] button[data-form="rename"]');
        await page.tabTo(renameBtn);
        await page.fire(renameBtn, "keydown", { key: "Escape" });
        const afterFromItem = {
          count: items().length,
          expanded: opener().getAttribute("aria-expanded"),
          focusedOpener: document.activeElement === opener(),
        };

        // Escape directly on the Change ▾ button also closes it and keeps focus on the button.
        await page.click(opener());
        await page.tabTo(opener());
        await page.fire(opener(), "keydown", { key: "Escape" });
        const afterFromOpener = {
          count: items().length,
          expanded: opener().getAttribute("aria-expanded"),
          focusedOpener: document.activeElement === opener(),
        };

        return { opened, afterFromItem, afterFromOpener };
        """
    )

    assert out["opened"] == {"count": 9, "expanded": "true"}
    assert out["afterFromItem"] == {"count": 0, "expanded": "false", "focusedOpener": True}
    assert out["afterFromOpener"] == {"count": 0, "expanded": "false", "focusedOpener": True}
