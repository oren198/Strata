"""S14 item 1: after a 409 refused save while dirty, only one red message shows beside Save."""

from __future__ import annotations

import shutil

import pytest

from tests.test_126_s12b_forms import OPEN, WORLD
from tests.test_console_graph_shell import _node

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

OPEN_409 = OPEN.replace(
    'return { status: 422, body: { detail: { detail: "Edge to an unknown scope." } } };',
    'return { status: 409, body: { detail: { error: "fleet_changed", '
    'detail: "the fleet file changed since you loaded it — reload and reapply your edit" } } };',
)


def test_a_409_refused_save_while_dirty_shows_one_red_message_and_reload_button() -> None:
    out = _node(
        OPEN_409
        + """
        await page.until(() => page.all(".fleet-edit-textarea").length === 1, "the box");
        await page.set(box(), "scopes: [mine]");
        await rename();
        await page.until(() => page.text("[data-save]").includes("changed underneath"), "stale");
        await page.click(page.button("Save"));
        await page.until(
          () => page.text("[data-save]").includes("since you loaded it"),
          "the 409 conflict message",
        );
        const save = page.one("[data-save]");
        const red = save.childNodes.filter(
          (n) => n.nodeType === 1 && (
            (n.getAttribute("class") || "").includes("ds-tone-bad")
            || (n.style && n.style.color === "var(--at-bear)")
          ),
        );
        const reloadButtons = save.querySelectorAll("button")
          .filter((b) => b.textContent.trim() === "Reload file");
        return {
          redCount: red.length,
          text: save.textContent,
          hasUnderneath: save.textContent.includes("changed underneath"),
          reloadCount: reloadButtons.length,
        };
        """,
        world=WORLD,
    )

    assert out["redCount"] == 1
    assert out["hasUnderneath"] is False
    assert "since you loaded it" in out["text"]
    assert out["reloadCount"] == 1
