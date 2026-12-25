"""S4: the Console's Settings page, drawn by its own files over tests/console_dom.js."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from tests.test_126_settings_engine import _rows, project  # noqa: F401
from tests.test_console_graph_shell import _harbour, _node

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

OPEN = """
const posted = [];
const answer = async (path, options) => {
  if (path === "/scopes") {
    const { strata, scopes, edges } = world;
    return { status: 200, body: { strata, scopes, edges, fleet_file_warning: null } };
  }
  if (path === "/settings" && options.method === "POST") {
    const body = JSON.parse(options.body);
    posted.push(body);
    if (body.value === "0") return { status: 400, body: { detail: "the engine would not use it" } };
    const row = world.settings.find((r) => r.key === body.key);
    const value = body.value || row.default;
    Object.assign(row, { value, source: "file", changed: true, can_copy: false });
    return { status: 200, body: { setting: row, restart: row.restart } };
  }
  if (path === "/settings") {
    const config_path = "/p/.strata/config.toml";
    return { status: 200, body: { config_path, settings: world.settings } };
  }
  return { status: 404, body: { detail: "not in this test" } };
};
const page = require(DOM).open(UI, { answer });
await page.until(() => page.all(".shell-nav button").length > 0, "the top bar");
await page.click(page.button("Settings"));
await page.until(() => page.all("[data-key]").length > 0, "the settings");
const row = (key) => page.one(`[data-key="${key}"]`);
const save = (group) => page.one(`[data-group="${group}"] .ds-btn-primary`);
"""


def _page(rows: list[dict[str, Any]], script: str) -> Any:
    return _node(OPEN + script, world={**_harbour(), "settings": rows})


@pytest.fixture()
def rows(project: Path, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:  # noqa: F811
    monkeypatch.setenv("STRATA_PUBLICATION_MAX_WORDS", "700")
    return list(_rows().values())


def test_every_setting_is_on_the_page_with_its_default(rows: list[dict[str, Any]]) -> None:
    shown = _page(rows, 'return page.all("[data-key]").map((c) => c.getAttribute("data-key"));')
    text = _page(rows, "return page.root.textContent;")

    assert len(shown) == len(rows)
    for row in rows:
        assert row["title"] in text, row["key"]
        assert row.get("page_default", row["default"]) in text, row["key"]
    assert "Takes effect after restart" in text and "Changed." in text
    assert "/p/.strata/config.toml" in text


def test_read_only_rows_have_no_control(rows: list[dict[str, Any]]) -> None:
    out = _page(
        rows,
        """return {
          url: row("judge.base_url").querySelectorAll("input").length,
          how: row("judge.base_url").textContent,
          model: row("judge.model").querySelectorAll("input").length,
        };""",
    )

    assert out["url"] == 0 and "edit .strata/config.toml" in out["how"]
    assert out["model"] == 1


def test_save_sends_only_what_was_changed_in_the_group(rows: list[dict[str, Any]]) -> None:
    out = _page(
        rows,
        """
        await page.set(row("memory.summary_max_words").querySelector("input"), "900");
        await page.set(row("judge.model").querySelector("input"), "vendor/model");
        await page.click(save("memory-size"));
        await page.until(() => posted.length === 1, "one write");
        return { posted, model: row("judge.model").querySelector("input").value };
        """,
    )

    assert out["posted"] == [{"action": "set", "key": "[memory] summary_max_words", "value": "900"}]
    assert out["model"] == "vendor/model"  # the other group's draft is kept


def test_a_refused_value_shows_the_servers_words(rows: list[dict[str, Any]]) -> None:
    out = _page(
        rows,
        """
        const input = () => row("memory.summary_max_words").querySelector("input");
        await page.set(input(), "0");
        await page.click(save("memory-size"));
        await page.until(() => page.root.textContent.includes("would not use it"), "the refusal");
        return input().value;
        """,
    )

    assert out == "0"


def test_copy_into_file_and_find(rows: list[dict[str, Any]]) -> None:
    out = _page(
        rows,
        """
        await page.click(row("memory.publication_max_words").querySelector("button"));
        await page.until(() => posted.length === 1, "the copy");
        await page.set(page.one('.ds-settings input[type="search"]'), "publishes");
        return { posted, shown: page.all("[data-key]").length };
        """,
    )

    assert out["posted"][0]["action"] == "copy"
    assert out["shown"] == 1


def test_lists_are_shown_and_saved_as_comma_separated(rows: list[dict[str, Any]]) -> None:
    key = "[memory] condense_notice_markers"
    row = next(r for r in rows if r["key"] == key)
    out = _page(
        rows,
        """
        const input = row("memory.condense_notice_markers").querySelector("input");
        const shown = input.value;
        await page.set(input, "alpha, beta");
        await page.click(save("memory-size"));
        await page.until(() => posted.length === 1, "one write");
        return { shown, posted, text: page.root.textContent };
        """,
    )

    assert row["value"].startswith("[")  # `config get` keeps the `config show` form
    assert out["shown"] == row["page_value"] and "[" not in out["shown"] and "'" not in out["shown"]
    assert row["default"] not in out["text"] and row["page_default"] in out["text"]
    assert out["posted"][0]["value"] == "alpha, beta"
