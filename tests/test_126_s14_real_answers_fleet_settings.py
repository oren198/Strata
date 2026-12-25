"""S14 real-engine check: Settings and Fleet pages fed the engine's real answers from a served
``protect_console(create_app())``."""

from __future__ import annotations

import os
import shutil
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn

from strata.__main__ import _build_parser, cmd_register
from strata.app import create_app
from strata.console_guard import protect_console
from strata.settings import get_settings
from tests.test_126_real_answers_pages import OPEN, _clean
from tests.test_console_graph_shell import _node

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

NOTICE = "No effect in 1.26: every note is judged on its own."


@pytest.fixture
def served_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    for name in list(os.environ):
        if name.startswith(("STRATA_", "JUDGE_", "ANTHROPIC_")):
            monkeypatch.delenv(name)
    (tmp_path / ".git").mkdir()
    args = _build_parser().parse_args(["register", str(tmp_path), "--harness", "claude-code"])
    assert cmd_register(args) == 0
    config_file = tmp_path / ".strata" / "config.toml"
    with config_file.open("a", encoding="utf-8") as handle:
        handle.write("\n[judge]\nbatch_cap = 4\n")
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(protect_console(create_app()), port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(500):
        if server.started:
            break
        time.sleep(0.01)
    assert server.started
    yield SimpleNamespace(base=f"http://127.0.0.1:{port}", root=tmp_path)
    server.should_exit = True
    thread.join(timeout=10)
    get_settings.cache_clear()


def test_settings_and_fleet_pages_with_real_engine_answers(served_project: SimpleNamespace) -> None:
    out = _node(
        OPEN
        + """
        // 1. Settings page: real GET /settings shows [judge] batch_cap = 4 read-only.
        await page.click(page.button("Settings"));
        await page.until(() => page.all('[data-key="judge.batch_cap"]').length === 1, "settings");
        const batchCell = page.one('[data-key="judge.batch_cap"]');
        const settingsOut = {
          inputs: batchCell.querySelectorAll("input").length,
          text: batchCell.textContent,
          pageText: page.root.textContent,
        };

        // 2. Fleet page: Escape closes Change menu and restores focus.
        await page.click(page.all(".shell-nav button").find((b) => b.textContent === "Fleet"));
        await page.until(
          () => page.all("[data-scope]").length > 0
            && page.all(".fleet-edit-textarea").length === 1,
          "fleet page",
        );
        const scopeId = page.one("[data-scope]").getAttribute("data-scope");
        const opener = () => page.one(`[data-scope="${scopeId}"] button[data-menu]`);
        await page.click(opener());
        const renameBtn = page.one(`[data-scope="${scopeId}"] button[data-form="rename"]`);
        await page.tabTo(renameBtn);
        await page.fire(renameBtn, "keydown", { key: "Escape" });
        const menuOut = {
          openItems: page.all(`[data-scope="${scopeId}"] button[data-form]`).length,
          focusedOpener: document.activeElement === opener(),
        };

        // 3. Fleet page: Who decides shows Auto/Supervised/Manual and applies lowercase via API.
        await page.click(page.one('button[data-form="automation"]'));
        const chipLabels = page.all('dialog [data-field="level"] button')
          .map((b) => b.textContent);
        const dialogText = page.text("dialog");
        const supBtn = page.all('dialog [data-field="level"] button')
          .find((b) => b.textContent === "Supervised");
        await page.click(supBtn);
        await page.fire(page.one("dialog form"), "submit");
        await page.until(() => page.text('dialog button[type="submit"]') === "Apply", "checked");

        // Edit the fleet file before applying the form change so the file changes underneath.
        const box = page.one(".fleet-edit-textarea");
        await page.set(box, box.value + "\\n# unsaved edit\\n");
        await page.fire(page.one("dialog form"), "submit");
        await page.until(() => page.all("dialog").length === 0, "applied");
        await page.until(
          () => page.text("[data-save]").includes("changed underneath"),
          "underneath notice",
        );

        // 4. Click Save -> real 409 conflict -> only one red message and Reload file button.
        await page.click(page.button("Save"));
        await page.until(
          () => page.text("[data-save]").includes("since you loaded it"),
          "409 conflict",
        );
        const save = page.one("[data-save]");
        const red = save.childNodes.filter(
          (n) => n.nodeType === 1 && (
            (n.getAttribute("class") || "").includes("ds-tone-bad")
            || (n.style && n.style.color === "var(--at-bear)")
          ),
        );
        const fleetText = page.root.textContent.replace(box.value, "");
        return {
          settingsOut,
          menuOut,
          chipLabels,
          dialogText,
          redCount: red.length,
          saveText: save.textContent,
          reloadCount: save.querySelectorAll("button")
            .filter((b) => b.textContent.trim() === "Reload file").length,
          fleetText,
          asked,
        };
        """,
        base=served_project.base,
    )

    assert out["settingsOut"]["inputs"] == 0
    assert "4" in out["settingsOut"]["text"]
    assert NOTICE in out["settingsOut"]["text"]
    _clean(out["settingsOut"]["pageText"])

    assert out["menuOut"] == {"openItems": 0, "focusedOpener": True}
    assert out["chipLabels"] == ["Auto", "Supervised", "Manual"]
    assert "Supervised: A retire or a supersede is held for you" in out["dialogText"]
    assert out["redCount"] == 1
    assert "changed underneath" not in out["saveText"]
    assert "since you loaded it" in out["saveText"]
    assert out["reloadCount"] == 1
    _clean(out["fleetText"])

    # Every request succeeded except the expected PUT /fleet 409 conflict.
    non_200 = [pair for pair in out["asked"] if pair[1] != 200]
    assert non_200 == [["/fleet", 409]]
    # Verify the real fleet.yaml now stores lowercase `automation: supervised`.
    fleet_yaml = (served_project.root / ".strata" / "fleet.yaml").read_text("utf-8")
    assert "automation: supervised" in fleet_yaml
