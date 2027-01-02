"""E1 (#321): Console Needs-you card for a weaker note held in manual.

Each real-engine test builds a store with ``WeakerWorld`` (real ``ScopeManager``
on a scripted client), serves ``protect_console(create_app())`` as ``strata
start`` does, and drives the real ``src/strata/_ui/`` files through Node
``tests/console_dom.js``.
"""

from __future__ import annotations

import shutil
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import uvicorn

from strata.app import create_app
from strata.console_guard import protect_console
from strata.settings import get_settings
from tests.test_126_s8_actions import _env
from tests.test_console_graph_shell import _harbour, _node
from tests.weaker_rule_world import OWN, QUOTE, RULE, WEAKER, WeakerWorld, strength

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

SERVED_OPEN = """
const asked = [];
const served = globalThis.fetch;
const answer = async (path, options) => {
  const sent = options && { method: options.method, headers: options.headers, body: options.body };
  const res = await served(base + path, sent);
  asked.push([path, res.status]);
  return { status: res.status, body: await res.json().catch(() => ({})) };
};
const page = require(DOM).open(UI, { answer });
await page.until(() => page.all(".shell-top .ds-needs-you").length > 0, "the top bar");
await page.click(page.one(".shell-top .ds-needs-you"));
await page.until(() => page.all("[data-item]").length > 0, "the list");
"""


def _clean(text: str) -> None:
    for broken in ("undefined", "[object Object]", "NaN", "could not be read", "Invalid Date"):
        assert broken not in text


@contextmanager
def _serve_weaker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    strength_answer: list | None = None,
    note: str = WEAKER,
) -> Iterator[SimpleNamespace]:
    world = WeakerWorld(tmp_path, "manual")
    if strength_answer is not None:
        world.strength = list(strength_answer)
    outcome = world.contribute(note)
    _env(
        monkeypatch,
        tmp_path,
        world.fleet_path,
        str(tmp_path / "strata.db"),
        str(world.summaries.summaries_dir),
    )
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
    try:
        yield SimpleNamespace(
            base=f"http://127.0.0.1:{port}",
            world=world,
            item_id=outcome.contribution_id,
        )
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        world.records.close()
        get_settings.cache_clear()


def test_weaker_card_renders_from_real_engine_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _serve_weaker(tmp_path, monkeypatch) as ctx:
        held = httpx.get(f"{ctx.base}/review/held").json()["items"]
        assert len(held) == 1 and held[0]["weaker_than"]["quote_verified"] is True

        out = _node(
            SERVED_OPEN
            + """
            await page.until(() => page.all("[data-weaker]").length === 1, "the weaker card");
            const cols = page.all("[data-weaker] .ds-held-columns section");
            const buttons = page.all("[data-item] button[data-run]").map((b) => [
              b.getAttribute("data-run"),
              b.textContent.trim(),
            ]);
            return {
              text: page.root.textContent,
              left: cols[0] ? cols[0].textContent : "",
              right: cols[1] ? cols[1].textContent : "",
              quote: page.text('[data-weaker-quote="verified"]'),
              unverifiedCount: page.all('[data-weaker-quote="unverified"]').length,
              buttons,
              asked,
            };
            """,
            base=ctx.base,
        )

    _clean(out["text"])
    assert [a for a in out["asked"] if a[1] != 200] == []
    assert RULE in out["left"]
    assert "Org" in out["left"]
    assert "c_backup" in out["left"]
    assert WEAKER in out["right"]
    assert QUOTE in out["quote"]
    assert out["unverifiedCount"] == 0
    assert out["buttons"] == [
        ["held_approve", "Store as a rule"],
        ["held_keep_context", "Store as context"],
        ["held_reject", "Decline"],
    ]


def test_store_as_a_rule_button_approves_and_clears_needs_you(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _serve_weaker(tmp_path, monkeypatch) as ctx:
        out = _node(
            SERVED_OPEN
            + """
            await page.until(() => page.all("[data-weaker]").length === 1, "the weaker card");
            await page.click(page.one('[data-item] button[data-run="held_approve"]'));
            const dialogTitle = page.text("dialog h2");
            await page.fire(page.one("dialog form"), "submit");
            await page.until(() => page.all("[data-item]").length === 0, "cleared");
            return { dialogTitle, remaining: page.all("[data-item]").length, asked };
            """,
            base=ctx.base,
        )
        acts = ctx.world.records.list_review_acts()
        rules = ctx.world.rules()

    assert out["dialogTitle"] == "Store as a rule"
    assert out["remaining"] == 0
    assert [a for a in out["asked"] if a[1] != 200] == []
    assert len(acts) == 1 and acts[0].action == "approve" and acts[0].item_id == ctx.item_id
    assert rules[ctx.item_id] == WEAKER


def test_store_as_context_button_keeps_context_and_clears_needs_you(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _serve_weaker(tmp_path, monkeypatch) as ctx:
        out = _node(
            SERVED_OPEN
            + """
            await page.until(() => page.all("[data-weaker]").length === 1, "the weaker card");
            await page.click(page.one('[data-item] button[data-run="held_keep_context"]'));
            const dialogTitle = page.text("dialog h2");
            await page.fire(page.one("dialog form"), "submit");
            await page.until(() => page.all("[data-item]").length === 0, "cleared");
            return { dialogTitle, remaining: page.all("[data-item]").length, asked };
            """,
            base=ctx.base,
        )
        acts = ctx.world.records.list_review_acts()
        rules = ctx.world.rules()
        context = ctx.world.context()

    assert out["dialogTitle"] == "Store as context"
    assert out["remaining"] == 0
    assert [a for a in out["asked"] if a[1] != 200] == []
    assert len(acts) == 1 and acts[0].action == "keep_context" and acts[0].item_id == ctx.item_id
    assert rules == {ctx.world.own: OWN}
    assert WEAKER in context
    assert "(weaker than inherited c_backup; not a rule)" in context


def test_decline_button_requires_reason_rejects_and_clears_needs_you(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _serve_weaker(tmp_path, monkeypatch) as ctx:
        out = _node(
            SERVED_OPEN
            + """
            await page.until(() => page.all("[data-weaker]").length === 1, "the weaker card");
            await page.click(page.one('[data-item] button[data-run="held_reject"]'));
            const dialogTitle = page.text("dialog h2");
            const reasonInput = page.one('dialog input[type="text"]');
            const submitBtn = page.one('dialog button[type="submit"]');
            const disabledBefore = submitBtn.hasAttribute("disabled");
            await page.set(reasonInput, "Too weak to stand.");
            await page.fire(page.one("dialog form"), "submit");
            await page.until(() => page.all("[data-item]").length === 0, "cleared");
            return {
              dialogTitle,
              disabledBefore,
              remaining: page.all("[data-item]").length,
              asked,
            };
            """,
            base=ctx.base,
        )
        acts = ctx.world.records.list_review_acts()
        rules = ctx.world.rules()
        context = ctx.world.context()

    assert out["dialogTitle"] == "Decline"
    assert out["disabledBefore"] is True
    assert out["remaining"] == 0
    assert [a for a in out["asked"] if a[1] != 200] == []
    assert len(acts) == 1 and acts[0].action == "reject" and acts[0].reason == "Too weak to stand."
    assert rules == {ctx.world.own: OWN}
    assert WEAKER not in context


def test_unverified_quote_from_real_engine_says_not_verified_and_shows_no_quote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _serve_weaker(tmp_path, monkeypatch, strength_answer=[strength("not there")]) as ctx:
        held = httpx.get(f"{ctx.base}/review/held").json()["items"]
        assert len(held) == 1 and held[0]["weaker_than"]["quote_verified"] is False

        out = _node(
            SERVED_OPEN
            + """
            await page.until(() => page.all("[data-weaker]").length === 1, "the weaker card");
            const cols = page.all("[data-weaker] .ds-held-columns section");
            return {
              text: page.root.textContent,
              left: cols[0] ? cols[0].textContent : "",
              right: cols[1] ? cols[1].textContent : "",
              verifiedCount: page.all('[data-weaker-quote="verified"]').length,
              unverifiedText: page.text('[data-weaker-quote="unverified"]'),
              runs: page.all("[data-item] button[data-run]").map((b) => b.getAttribute("data-run")),
              asked,
            };
            """,
            base=ctx.base,
        )

    _clean(out["text"])
    assert [a for a in out["asked"] if a[1] != 200] == []
    assert RULE in out["left"] and WEAKER in out["right"]
    assert out["verifiedCount"] == 0
    assert "could not be verified" in out["unverifiedText"].lower()
    assert out["runs"] == ["held_approve", "held_keep_context", "held_reject"]


def test_unverified_quote_never_displays_quote_even_when_string_present() -> None:
    item = {
        "kind": "held",
        "group": "waiting",
        "scope_id": "dock",
        "ids": ["c_9"],
        "what": 'A change to dock is held for review: "Soft note."',
        "why": "It takes effect only when you approve it.",
        "actions": [
            {
                "label": "Approve it",
                "cli": "strata a",
                "run": "held_approve",
                "needs": [],
                "spends": False,
                "args": {},
            },
            {
                "label": "Store it as context",
                "cli": "strata k",
                "run": "held_keep_context",
                "needs": [],
                "spends": False,
                "args": {},
            },
            {
                "label": "Reject it",
                "cli": "strata r",
                "run": "held_reject",
                "needs": ["reason"],
                "spends": False,
                "args": {},
            },
        ],
        "fingerprint": "fp_unv",
        "weaker_than": {
            "rule_id": "c_parent",
            "origin": "operator, office",
            "rule_text": "Always log every call.",
            "note_text": "Prefer logging calls.",
            "quote": "UNCHECKED_QUOTE_TEXT",
            "quote_verified": False,
            "replaces": [],
        },
    }
    out = _node(
        """
        const answer = async (path) => {
          if (path === "/scopes") {
            return { status: 200, body: { ...world, fleet_file_warning: null } };
          }
          if (path === "/attention") {
            return { status: 200, body: { count: 1, items: [world.item], judge_worded: [] } };
          }
          if (path === "/settings") {
            return { status: 200, body: { settings: [{ key: "judge API key", value: "set" }] } };
          }
          return { status: 404, body: { detail: "unexpected" } };
        };
        const page = require(DOM).open(UI, { answer });
        await page.until(() => page.all(".shell-top .ds-needs-you").length > 0, "top");
        await page.click(page.one(".shell-top .ds-needs-you"));
        await page.until(() => page.all("[data-weaker]").length === 1, "card");
        return {
          text: page.root.textContent,
          verifiedCount: page.all('[data-weaker-quote="verified"]').length,
          unverifiedText: page.text('[data-weaker-quote="unverified"]'),
        };
        """,
        world={**_harbour(), "item": item},
    )

    assert "UNCHECKED_QUOTE_TEXT" not in out["text"]
    assert out["verifiedCount"] == 0
    assert "could not be verified" in out["unverifiedText"].lower()


def test_held_item_without_weaker_than_renders_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    note = "Also copy the database off the machine before larger migrations."
    with _serve_weaker(
        tmp_path,
        monkeypatch,
        strength_answer=[strength(None, weaker=False)],
        note=note,
    ) as ctx:
        held = httpx.get(f"{ctx.base}/review/held").json()["items"]
        assert len(held) == 1 and "weaker_than" not in held[0]

        out = _node(
            SERVED_OPEN
            + """
            await page.wait(100);
            const buttons = page.all("[data-item] button[data-run]").map((b) => [
              b.getAttribute("data-run"),
              b.textContent.trim(),
            ]);
            return {
              text: page.root.textContent,
              weakerCount: page.all("[data-weaker]").length,
              columnsCount: page.all(".ds-held-columns").length,
              buttons,
              asked,
            };
            """,
            base=ctx.base,
        )

    _clean(out["text"])
    assert out["weakerCount"] == 0
    assert out["columnsCount"] == 0
    assert out["buttons"] == [["held_approve", "Approve it"], ["held_reject", "Reject it"]]
    assert all(path != "/review/held" for path, _ in out["asked"])
