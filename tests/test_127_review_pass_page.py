"""#319: the Review pass section on the Console Health page, drawn over tests/console_dom.js.

Every test runs against the real served routes (``protect_console(create_app())``); there is no
hand-written JSON.
"""

from __future__ import annotations

import os
import shutil
import socket
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import uvicorn

from strata import review_pass as rp
from strata.app import create_app
from strata.console_guard import protect_console
from strata.operator import operator_publish, operator_retire
from strata.scope_manager import ScopeManager
from strata.settings import get_settings
from tests.test_126_s6a_attention import _note
from tests.test_126_s8_actions import _env
from tests.test_1241_review_pass import _judgments
from tests.test_console_graph_shell import _node
from tests.v121_126_support import World

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

SRC = str(Path(__file__).resolve().parents[1] / "src")
CONFIG = 'db = "strata.db"\nfleet_yaml = "fleet.yaml"\nsummaries_dir = "summaries"\n'

OPEN = """
const asked = [];
const served = globalThis.fetch;
const answer = async (path, options) => {
  const sent = options && { method: options.method, headers: options.headers, body: options.body };
  const res = await served(base + path, sent);
  asked.push([options && options.method ? options.method : "GET", path, res.status]);
  return { status: res.status, body: await res.json().catch(() => ({})) };
};
const page = require(DOM).open(UI, { answer });
await page.until(() => page.all(".shell-nav button").length > 0, "the top bar");
await page.click(page.button("Health"));
"""


@pytest.fixture
def env_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[World, Path]]:
    (tmp_path / ".strata").mkdir()
    cfg = tmp_path / ".strata" / "config.toml"
    cfg.write_text(CONFIG, encoding="utf-8")
    world = World(tmp_path)
    _env(
        monkeypatch,
        tmp_path,
        tmp_path / "fleet.yaml",
        str(tmp_path / "strata.db"),
        str(world.summaries.summaries_dir),
    )
    monkeypatch.setenv("PYTHONPATH", SRC + os.pathsep + os.environ.get("PYTHONPATH", ""))
    yield world, cfg
    world.close()
    get_settings.cache_clear()


def _serve() -> tuple[str, uvicorn.Server, threading.Thread]:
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
    return f"http://127.0.0.1:{port}", server, thread


def _response(findings: list[dict], tokens: tuple[int, int] = (200, 30)) -> SimpleNamespace:
    block = SimpleNamespace(
        type="tool_use", name="submit_review_findings", input={"findings": findings}
    )
    usage = SimpleNamespace(input_tokens=tokens[0], output_tokens=tokens[1])
    return SimpleNamespace(content=[block], stop_reason="tool_use", model="scripted", usage=usage)


def _judge(
    found: dict[str, list[str | list[str]]] | None = None,
    *,
    fail: tuple[str, ...] = (),
) -> ScopeManager:
    def create(**request: Any) -> SimpleNamespace:
        message = request["messages"][0]["content"]
        scope = next(s for s in ("g_org", "g_web", "g_api") if f"(id={s})" in message)
        if scope in fail:
            raise RuntimeError("judge service unavailable")
        return _response(
            [
                {"kind": "stale_directive", "item_ids": [i], "reason": f"{i} is outdated."}
                if isinstance(i, str)
                else {"kind": "contradiction", "item_ids": i, "reason": "They clash."}
                for i in (found or {}).get(scope, [])
            ]
        )

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    return ScopeManager(client=client, model="scripted")


def _seed_activity(world: World) -> None:
    """Ensure Health is past its empty store so the two top cards and full grid render."""
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
    _note(
        world,
        "c_seed_health",
        "Keep staging migrations idempotent.",
        scope="g_web",
        session="s_seed",
        decision="accept_as_context",
        at=now,
    )


def _clean_text(text: str) -> None:
    for broken in ("undefined", "[object Object]", "NaN", "Invalid Date"):
        assert broken not in text, text


# ---------------------------------------------------------------------------
# 1. Off and never run
# ---------------------------------------------------------------------------


def test_review_pass_off_and_never_run(env_world: tuple[World, Path]) -> None:
    world, _cfg = env_world
    _seed_activity(world)
    base, server, thread = _serve()
    try:
        out = _node(
            OPEN
            + """
            await page.until(
              () => page.all('[data-section="review-pass"]').length === 1
                && page.text('[data-section="review-pass"]').includes("No pass has run yet"),
              "review pass off and never run"
            );
            const gridOrder = page.one(".ds-health-grid").childNodes
              .filter((s) => s.nodeType === 1 && s.localName === "section")
              .map((s) => s.getAttribute("data-section"));
            const rp = page.one('[data-section="review-pass"]');
            const controlBtn = rp.querySelector('[data-part="control"] .ds-section-head');
            const expandedBefore = controlBtn.getAttribute("aria-expanded");
            const firstChildPart = rp.childNodes
              .filter((el) => el.nodeType === 1)
              .map((el) => el.getAttribute("data-part") || el.localName);
            await page.click(controlBtn);
            const expandedAfter = controlBtn.getAttribute("aria-expanded");
            const text = rp.textContent;
            return {
              gridOrder,
              expandedBefore,
              expandedAfter,
              firstChildPart,
              text,
              errors: page.errors,
              asked,
            };
            """,
            base=base,
        )
        assert out["errors"] == []
        _clean_text(out["text"])
        # Full-width section right after the two top cards.
        assert out["gridOrder"][:3] == ["sessions", "judge-usage", "review-pass"]
        # Control sits folded directly under the title/intro block.
        assert out["expandedBefore"] == "false"
        assert out["expandedAfter"] == "true"
        assert out["firstChildPart"].index("control") < out["firstChildPart"].index("passes")
        assert "Off" in out["text"]
        assert "The review pass is off." in out["text"]
        assert "only reports and never deletes" in out["text"]
        assert "No pass has run yet." in out["text"]
        assert "judge decisions" in out["text"]
        assert "not" in out["text"] and "time" in out["text"]
        assert [a for a in out["asked"] if a[2] >= 400] == []
    finally:
        server.should_exit = True
        thread.join(timeout=10)


# ---------------------------------------------------------------------------
# 2. On, with passes (5 + Load more), real coverage/skip/tokens/not-recorded
# ---------------------------------------------------------------------------


def test_review_pass_on_passes_paging_and_not_recorded_fields(
    env_world: tuple[World, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    world, cfg = env_world
    _seed_activity(world)
    cfg.write_text(
        CONFIG + "[review_pass]\nenabled = true\nevery = 10\nmax_judge_calls = 2\n",
        encoding="utf-8",
    )
    started: list[str] = []
    monkeypatch.setattr(rp, "spawn_detached", lambda pass_id, **_kw: started.append(pass_id))
    _judgments(world.store, 23, "datetime('now')")
    rp.maybe_trigger(world.store, config_path=cfg)
    assert len(started) == 1

    # 7 passes: counter, capped, failed, no-judge, manual with finding, manual, stale-lock
    rp.run(
        world.store,
        world.fleet,
        world.summaries,
        judge=_judge(),
        trigger="counter",
        pass_id=started[0],
        max_judge_calls=0,
    )
    rp.run(world.store, world.fleet, world.summaries, judge=_judge(), max_judge_calls=2)
    rp.run(
        world.store,
        world.fleet,
        world.summaries,
        judge=_judge(fail=("g_web",)),
        max_judge_calls=0,
    )
    rp.run(world.store, world.fleet, world.summaries, judge=None)
    rp.run(world.store, world.fleet, world.summaries, judge=_judge({"g_org": ["c_suite"]}))
    rp.run(world.store, world.fleet, world.summaries, judge=_judge())
    # Dead PID -> stale lock recovered -> stopped_early with None counts and tokens_note
    rp.claim_pass(world.store, trigger="manual", pid=2**22 + 1)

    base, server, thread = _serve()
    try:
        real_passes = httpx.get(f"{base}/review-pass/passes", params={"limit": 10}).json()["passes"]
        assert len(real_passes) == 7

        out = _node(
            OPEN
            + """
            await page.until(
              () => page.all('[data-part="passes"] tbody tr').length === 5,
              "first 5 passes"
            );
            const beforeCount = page.all('[data-part="passes"] tbody tr').length;
            const loadMoreBtn = page.one(
              '[data-part="passes"] button[data-action="passes-more"]'
            );
            await page.click(loadMoreBtn);
            await page.until(
              () => page.all('[data-part="passes"] tbody tr').length === 7,
              "all 7 passes"
            );
            const rows = page.all('[data-part="passes"] tbody tr').map(
              (tr) => tr.querySelectorAll("td").map((td) => td.textContent.trim())
            );
            const moreSel = '[data-part="passes"] button[data-action="passes-more"]';
            const hasMoreAfter = page.all(moreSel).length;
            const controlBtn = page.one(
              '[data-section="review-pass"] [data-part="control"] .ds-section-head'
            );
            await page.click(controlBtn);
            const controlText = page.text('[data-section="review-pass"] [data-part="control"]');
            const headerText = page.text('[data-section="review-pass"] [data-part="head"]');
            const passesFoot = page.text('[data-part="passes"]');
            const allChip = page.all('[data-filter="rp-state"] button')[0].textContent.trim();
            return {
              beforeCount, rows, hasMoreAfter, controlText, headerText, passesFoot, allChip,
              errors: page.errors,
            };
            """,
            base=base,
        )
        assert out["errors"] == []
        assert out["beforeCount"] == 5
        assert len(out["rows"]) == 7
        assert out["hasMoreAfter"] == 0
        assert "Findings: new ones this pass raised." in out["passesFoot"]
        # Sum of numeric Findings cells across all 7 real rp.run() passes equals All states count.
        col_sum = sum(int(r[3]) for r in out["rows"] if r[3].isdigit())
        assert out["allChip"] == f"All states {col_sum}"
        assert "On" in out["headerText"]
        assert "1 finding open" in out["headerText"]
        assert "judge decisions, not at a set time" in out["controlText"]
        assert "next pass starts at 30" in out["controlText"]

        # Row 0: stopped_early (dead PID) -> not recorded / dashes, never guessed zeros.
        gone = out["rows"][0]
        assert "Not recorded" in gone[2]
        assert gone[3] == "—"
        assert gone[4] == "—"
        assert "not recorded" in gone[5].lower()
        assert "It stopped before it finished." in gone[6]

        # Row 3: no-judge pass.
        no_judge = out["rows"][3]
        assert "By hand, without the judge" in no_judge[1]
        assert "Checks without the judge only" in no_judge[2]
        assert no_judge[4] == "0"
        assert "0 / 0" in no_judge[5]

        # Row 4: failed judge call on Web.
        failed = out["rows"][4]
        assert "2 of 3 covered" in failed[2]
        assert "Web" in failed[2]
        assert "judge service unavailable" in failed[6]

        # Row 5: capped pass (2 of 3 covered, cap reached).
        capped = out["rows"][5]
        assert "2 of 3 covered" in capped[2]
        assert "cap" in capped[2].lower()

        # Row 6: counter pass at decision 20.
        counter = out["rows"][6]
        assert "Counter, at decision 20" in counter[1]
        assert "3 of 3 covered" in counter[2]
    finally:
        server.should_exit = True
        thread.join(timeout=10)


# ---------------------------------------------------------------------------
# 3. Findings: opens on Open, 10 + Load more, Acted on never guesses, Dismiss settles Needs you
# ---------------------------------------------------------------------------


def test_findings_open_default_load_more_acted_on_and_dismiss(
    env_world: tuple[World, Path],
) -> None:
    world, _cfg = env_world
    _seed_activity(world)

    # Operator directive so Needs you and Review pass share the exact same report.
    my_rule = operator_publish(
        "g_org",
        "All deployments use signed artifacts.",
        None,
        record_store=world.store,
        summaries_dir=world.summaries.summaries_dir,
        fleet=world.fleet,
    ).id
    p1 = rp.run(world.store, world.fleet, world.summaries, judge=_judge())["pass_id"]

    # 13 open findings: my_rule + c_tokens (unrecorded edit test) + 11 stuck items, plus c_suite
    # which we retire below so its recorded act marks it "acted".
    rp.add_operator_report(world.store, p1, "stale_directive", [my_rule], "g_org", "Old rule.")
    rp.add_operator_report(world.store, p1, "stale_directive", ["c_tokens"], "g_org", "Check it.")
    rp.add_operator_report(
        world.store, p1, "stale_directive", ["c_suite"], "g_org", "Suite rule retired."
    )
    for n in range(11):
        rp.add_operator_report(
            world.store, p1, "stuck_item", [f"c_stuck_{n}"], "g_web", f"Stuck #{n}."
        )

    # Retire c_suite -> recorded act ("acted").
    operator_retire(
        "g_org",
        "c_suite",
        "No longer needed.",
        fleet=world.fleet,
        record_store=world.store,
        summary_store=world.summaries,
    )
    # Remove c_tokens directly from summary WITHOUT a recorded act -> engine leaves it open
    # with acted_on=None, acted_on_note="not recorded". The page must never guess.
    summary = world.summaries.read("g_org")
    summary.directives = [d for d in summary.directives if d.id != "c_tokens"]
    world.summaries.write("g_org", summary)

    base, server, thread = _serve()
    try:
        before_att = httpx.get(f"{base}/attention").json()["items"]
        assert any(
            i["kind"] == "review_report" and my_rule in (i.get("ids") or []) for i in before_att
        )

        out = _node(
            OPEN
            + f"""
            const MY_RULE = {my_rule!r};
            const stateBtns = () => page.all('[data-filter="rp-state"] button');
            const findCards = () => page.all('[data-part="findings"] [data-finding]');
            await page.until(() => findCards().length === 10, "first 10 open findings");
            const openChipPressed = page.one(
              '[data-filter="rp-state"] button[aria-pressed="true"]'
            ).textContent.trim();
            const initialCount = findCards().length;

            // Load more brings in the remaining 3 open findings (13 total).
            await page.click(page.one('button[data-action="findings-more"]'));
            await page.until(() => findCards().length === 13, "all 13 open findings");
            const unrecordedCard = findCards().find(
              (el) => el.textContent.includes("c_tokens")
            ).textContent;

            // Acted on tab shows ONLY the recorded retire act (not c_tokens).
            const actedChip = stateBtns().find((b) => b.textContent.trim().startsWith("Acted on"));
            await page.click(actedChip);
            await page.until(
              () => findCards().length === 1
                && findCards()[0].textContent.includes("c_suite"),
              "1 acted finding"
            );
            const actedText = findCards()[0].textContent;

            // Back to Open, dismiss my_rule (requires a reason).
            const openChip = stateBtns().find((b) => b.textContent.trim().startsWith("Open"));
            await page.click(openChip);
            await page.until(() => findCards().length === 10, "open again");
            await page.click(page.one('button[data-action="findings-more"]'));
            await page.until(
              () => findCards().some((el) => el.textContent.includes(MY_RULE)),
              "my_rule card"
            );
            const myCard = findCards().find((el) => el.textContent.includes(MY_RULE));
            await page.click(myCard.querySelector('button[data-action="dismiss"]'));
            await page.until(() => page.all("dialog").length === 1, "dismiss dialog");
            const submitBtn = page.one('dialog button[type="submit"]');
            const submitDisabledBlank = submitBtn.hasAttribute("disabled");
            await page.set(page.one('dialog input[type="text"]'), "Reviewed and still applies.");
            await page.fire(page.one("dialog form"), "submit");
            await page.until(() => page.all("dialog").length === 0, "dismiss closed");

            // Check Dismissed filter now shows my_rule with our reason.
            const disChip = stateBtns().find((b) => b.textContent.trim().startsWith("Dismissed"));
            await page.click(disChip);
            await page.until(() => findCards().length === 1, "1 dismissed finding");
            const dismissedText = findCards()[0].textContent;

            // Back to Open, filter by kind ("Stuck item") and test Open in scope link.
            await page.click(stateBtns().find((b) => b.textContent.trim().startsWith("Open")));
            await page.until(() => findCards().length === 10, "open again for kind filter");
            const stuckChip = page.all('[data-filter="rp-kind"] button').find(
              (b) => b.textContent.trim().startsWith("Stuck item")
            );
            await page.click(stuckChip);
            await page.until(
              () => findCards().every((el) => el.textContent.includes("Stuck item")),
              "stuck kind filtered"
            );
            const openScopeBtn = findCards()[0].querySelectorAll("button").find(
              (b) => b.textContent.trim().startsWith("Open in ")
            );
            await page.click(openScopeBtn);
            await page.until(() => page.all(".ds-panel").length === 1, "scope panel opened");
            const openedScopeTitle = page.text(".ds-panel h2");

            return {{
              openChipPressed,
              initialCount,
              unrecordedCard,
              actedText,
              submitDisabledBlank,
              dismissedText,
              openedScopeTitle,
              errors: page.errors,
            }};
            """,
            base=base,
        )
        assert out["errors"] == []
        assert out["openChipPressed"].startswith("Open 13")
        assert out["initialCount"] == 10
        assert "not recorded" in out["unrecordedCard"].lower()
        assert "Retired" in out["actedText"] or "retire" in out["actedText"].lower()
        assert out["submitDisabledBlank"] is True
        assert "Reviewed and still applies." in out["dismissedText"]
        assert out["openedScopeTitle"] == "Web"

        # Same report is now settled on Needs you too.
        after_att = httpx.get(f"{base}/attention").json()["items"]
        assert not any(
            i["kind"] == "review_report" and my_rule in (i.get("ids") or []) for i in after_att
        )
    finally:
        server.should_exit = True
        thread.join(timeout=10)


# ---------------------------------------------------------------------------
# 4. "Run now": previews expected calls (confirm=false) and runs only after confirm
# ---------------------------------------------------------------------------


def test_run_now_shows_expected_calls_and_runs_only_after_confirm(
    env_world: tuple[World, Path],
) -> None:
    world, cfg = env_world
    _seed_activity(world)
    cfg.write_text(CONFIG + "[review_pass]\nmax_judge_calls = 2\n", encoding="utf-8")
    base, server, thread = _serve()
    try:
        out = _node(
            OPEN
            + """
            const runSel = '[data-section="review-pass"] button[data-action="run-now"]';
            await page.until(() => page.all(runSel).length === 1, "run now button");
            await page.click(page.one(runSel));
            await page.until(
              () => page.all("dialog").length === 1
                && page.text("dialog").includes("2 judge calls expected"),
              "expected calls preview"
            );
            const previewText = page.text("dialog");
            // Cancel writes nothing.
            await page.click(page.one('dialog button[data-action="cancel"]'));
            await page.until(() => page.all("dialog").length === 0, "dialog cancelled");
            const passesResp = await served(base + "/review-pass/passes").then((r) => r.json());
            const passesAfterCancel = passesResp.total;

            // Open again, pick without the judge, and confirm.
            await page.click(page.one(runSel));
            await page.until(
              () => page.all('dialog input[data-mode="no"]').length === 1,
              "dialog reopened with options"
            );
            await page.click(page.one('dialog input[data-mode="no"]'));
            await page.fire(page.one("dialog form"), "submit");
            await page.until(() => page.all("dialog").length === 0, "dialog confirmed");
            await page.until(
              () => page.all('[data-part="passes"] tbody tr').length >= 1,
              "pass listed"
            );
            return { previewText, passesAfterCancel, asked, errors: page.errors };
            """,
            base=base,
        )
        assert out["errors"] == []
        assert "2 judge calls expected" in out["previewText"]
        assert "1 scope of 3 would be skipped" in out["previewText"]
        assert "Without the judge: 0 judge calls" in out["previewText"]
        assert out["passesAfterCancel"] == 0
        run_posts = [a for a in out["asked"] if a[0] == "POST" and a[1] == "/review-pass/run"]
        assert len(run_posts) >= 3  # 2 previews + 1 confirm

        # Wait for the real detached --no-judge pass to finish cleanly.
        end = time.monotonic() + 30
        while time.monotonic() < end:
            passes = httpx.get(f"{base}/review-pass/passes").json()["passes"]
            if passes and not passes[0]["running"]:
                break
            time.sleep(0.1)
        passes = httpx.get(f"{base}/review-pass/passes").json()["passes"]
        assert len(passes) == 1 and passes[0]["no_judge"] is True and passes[0]["error"] is None
    finally:
        server.should_exit = True
        thread.join(timeout=10)


# ---------------------------------------------------------------------------
# 5. Settings edited together with before-and-after confirm
# ---------------------------------------------------------------------------


def test_settings_edited_together_with_before_and_after_confirm(
    env_world: tuple[World, Path],
) -> None:
    world, _cfg = env_world
    _seed_activity(world)
    base, server, thread = _serve()
    try:
        out = _node(
            OPEN
            + """
            const ctrlSel = '[data-section="review-pass"] [data-part="control"] .ds-section-head';
            await page.until(() => page.all(ctrlSel).length === 1, "control section");
            await page.click(page.one(ctrlSel));
            await page.click(page.one('[data-rp-setting="enabled"] input[type="checkbox"]'));
            await page.set(page.one('[data-rp-setting="every"] input'), "25");
            await page.set(page.one('[data-rp-setting="max_judge_calls"] input'), "2");
            await page.click(
              page.one('[data-rp-setting="alert_review_findings"] input[type="checkbox"]')
            );
            await page.click(page.one('[data-part="control"] button[data-action="save-settings"]'));
            await page.until(() => page.all("dialog").length === 1, "confirm settings dialog");
            const dialogText = page.text("dialog");
            // Nothing written before confirm.
            const beforeConfirm = await served(base + "/review-pass").then((r) => r.json());
            await page.fire(page.one("dialog form"), "submit");
            await page.until(() => page.all("dialog").length === 0, "settings dialog closed");
            await page.until(
              () => page.text('[data-section="review-pass"] [data-part="head"]').includes("On"),
              "status updated to On"
            );
            return { dialogText, beforeConfirm, asked, errors: page.errors };
            """,
            base=base,
        )
        assert out["errors"] == []
        assert out["beforeConfirm"]["enabled"] is False
        assert out["beforeConfirm"]["every"] == 100
        # Confirm dialog shows before and after values plus no catch-up pass warning.
        assert "Off" in out["dialogText"] and "On" in out["dialogText"]
        assert "100" in out["dialogText"] and "25" in out["dialogText"]
        assert "no catch-up pass" in out["dialogText"]

        settings_posts = [
            a for a in out["asked"] if a[0] == "POST" and a[1] == "/review-pass/settings"
        ]
        assert len(settings_posts) == 1
        after = httpx.get(f"{base}/review-pass").json()
        assert (
            after["enabled"],
            after["every"],
            after["max_judge_calls"],
            after["alert_review_findings"],
        ) == (True, 25, 2, False)
        acts = [
            r[0]
            for r in world.store._conn.execute("SELECT action FROM review_pass_acts")  # noqa: SLF001
        ]
        assert acts == ["enable"]
    finally:
        server.should_exit = True
        thread.join(timeout=10)


# ---------------------------------------------------------------------------
# 6. Brand-new empty store renders Review pass below DS.EmptyState (no second .ds-empty)
# ---------------------------------------------------------------------------


def test_review_pass_renders_on_empty_health_store(env_world: tuple[World, Path]) -> None:
    _world, _cfg = env_world
    base, server, thread = _serve()
    try:
        out = _node(
            OPEN
            + """
            await page.until(
              () => page.all(".ds-empty").length === 1
                && page.all('[data-section="review-pass"]').length === 1
                && page.text('[data-section="review-pass"]').includes("No pass has run yet"),
              "empty store with review pass"
            );
            return {
              emptyCount: page.all(".ds-empty").length,
              emptyText: page.text(".ds-empty"),
              rpText: page.text('[data-section="review-pass"]'),
              errors: page.errors,
            };
            """,
            base=base,
        )
        assert out["errors"] == []
        assert out["emptyCount"] == 1
        assert "Nothing recorded yet" in out["emptyText"]
        assert "No pass has run yet." in out["rpText"]
    finally:
        server.should_exit = True
        thread.join(timeout=10)


# ---------------------------------------------------------------------------
# 7. Picking a pass filters findings to that pass; Show all passes clears it
# ---------------------------------------------------------------------------


def test_picking_a_pass_filters_findings_and_clears(env_world: tuple[World, Path]) -> None:
    world, _cfg = env_world
    _seed_activity(world)
    p1 = rp.run(world.store, world.fleet, world.summaries, judge=_judge())["pass_id"]
    p2 = rp.run(world.store, world.fleet, world.summaries, judge=_judge())["pass_id"]
    rp.add_operator_report(world.store, p1, "stuck_item", ["c_pass_one"], "g_web", "First pass.")
    rp.add_operator_report(world.store, p2, "stuck_item", ["c_pass_two"], "g_api", "Second pass.")

    base, server, thread = _serve()
    try:
        out = _node(
            OPEN
            + """
            const findCards = () => page.all('[data-part="findings"] [data-finding]');
            await page.until(
              () => page.all('[data-part="passes"] tbody tr').length === 2
                && findCards().length === 2,
              "two passes and two findings"
            );
            const passButtons = page.all('[data-part="passes"] tbody button.ds-link');
            // Row 0 is newest (p2).
            await page.click(passButtons[0]);
            await page.until(
              () => findCards().length === 1
                && findCards()[0].textContent.includes("c_pass_two")
                && page.text('[data-part="findings"]').includes("Show all passes"),
              "filtered to newest pass"
            );
            const filteredText = findCards()[0].textContent;
            await page.click(page.button("Show all passes"));
            await page.until(() => findCards().length === 2, "back to all passes");
            return { filteredText, afterClear: findCards().length, errors: page.errors };
            """,
            base=base,
        )
        assert out["errors"] == []
        assert "c_pass_two" in out["filteredText"]
        assert "c_pass_one" not in out["filteredText"]
        assert out["afterClear"] == 2
    finally:
        server.should_exit = True
        thread.join(timeout=10)
