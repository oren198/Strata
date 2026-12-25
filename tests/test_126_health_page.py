"""S10b: the Console's Health page, drawn by its own files over tests/console_dom.js.

Covers every numbered requirement of Task 12 against invented 90-day fixtures in
the S10a JSON shape (``tests/fixtures/health_page/``) and verifies the page against
the real served ``GET /health`` route built from the engine's own functions.
"""

from __future__ import annotations

import json
import re
import shutil
import socket
import threading
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import uvicorn

from strata import judge_usage
from strata.app import create_app
from strata.console_guard import protect_console
from strata.operator import operator_retire
from strata.session_state import SessionStateStore, sessions_dir_for
from strata.settings import get_settings
from tests.test_126_s6a_attention import _note
from tests.test_126_s8_actions import _env
from tests.test_console_graph_shell import UI, _harbour, _node
from tests.v121_126_support import World

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "health_page"
FIXTURE_NO_LIMIT = FIXTURES / "health_90d_no_limit.json"
FIXTURE_WITH_LIMIT = FIXTURES / "health_90d_with_limit.json"


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _window_days(fixture: dict[str, Any], window: int) -> list[dict[str, Any]]:
    end = date.fromisoformat(fixture["until"])
    start = end - timedelta(days=window - 1)
    start_s, end_s = start.isoformat(), end.isoformat()
    return [d for d in fixture["days"] if start_s <= d["day"] <= end_s]


def _expected_sessions(fixture: dict[str, Any], window: int) -> dict[str, int]:
    cov = (fixture.get("coverage") or {}).get("sessions")
    contributed = closed_out = silent = 0
    for d in _window_days(fixture, window):
        if "sessions" in (d.get("not_kept") or []) or "sessions" not in d:
            continue
        if cov and d["day"] < cov:
            continue
        for row in d["sessions"]:
            contributed += row["contributed"]
            closed_out += row["closed_out"]
            silent += row["silent"]
    total = contributed + closed_out + silent
    return {
        "contributed": contributed,
        "closed_out": closed_out,
        "silent": silent,
        "total": total,
    }


def _expected_judge(fixture: dict[str, Any], window: int) -> dict[str, Any]:
    cov = (fixture.get("coverage") or {}).get("judge_usage")
    end_s = fixture["until"]
    calls = tokens = today_tokens = rows = 0
    cost_sum = 0.0
    missing_price = False
    for d in _window_days(fixture, window):
        if "judge_usage" in (d.get("not_kept") or []) or "judge" not in d:
            continue
        if cov and d["day"] < cov:
            continue
        for row in d["judge"]:
            rows += 1
            calls += row["calls"]
            row_tokens = row["input_tokens"] + row["output_tokens"]
            tokens += row_tokens
            if d["day"] == end_s:
                today_tokens += row_tokens
            if isinstance(row.get("cost_usd"), int | float):
                cost_sum += float(row["cost_usd"])
            else:
                missing_price = True
    return {
        "calls": calls,
        "tokens": tokens,
        "today_tokens": today_tokens,
        "cost_sum": cost_sum,
        "missing_price": missing_price,
        "rows": rows,
    }


OPEN = """
let callCount = 0;
const askedHealth = [];
const answer = async (path, options) => {
  if (path === "/scopes") {
    const { strata, scopes, edges } = world;
    return { status: 200, body: { strata, scopes, edges, fleet_file_warning: null } };
  }
  if (path === "/attention") {
    return { status: 200, body: { items: [] } };
  }
  if (path.startsWith("/health")) {
    callCount += 1;
    askedHealth.push(path);
    if (world.hold_health) await new Promise(() => {});
    if (world.fail_after && callCount > world.fail_after) {
      return {
        status: world.fail_status || 500,
        body: { detail: world.fail_detail || "backend error" },
      };
    }
    if (world.health_status && world.health_status >= 400) {
      return {
        status: world.health_status,
        body: { detail: world.health_detail || "bad request" },
      };
    }
    return { status: 200, body: world.health };
  }
  return { status: 404, body: { detail: "not in this test" } };
};
const page = require(DOM).open(UI, { answer, ...(world.options || {}) });
await page.until(() => page.all(".shell-nav button").length > 0, "the top bar");
await page.click(page.button("Health"));
"""


def _health_page(
    fixture: dict[str, Any] | None,
    script: str,
    **extra: Any,
) -> Any:
    world: dict[str, Any] = {**_harbour(), "health": fixture, **extra}
    return _node(OPEN + script, world=world)


def _fmt_int(n: int) -> str:
    return f"{n:,}"


def _fmt_share(part: int, total: int) -> str:
    return "0%" if not total else f"{round(part * 100 / total)}%"


# ---------------------------------------------------------------------------
# Item 1: Freshness ranking
# ---------------------------------------------------------------------------


def test_item1_freshness_ranking_order_and_never_learned() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-section="freshness"] tbody tr').length === 4);
        return page.all('[data-section="freshness"] tbody tr').map(
          (tr) => tr.querySelectorAll("td").map((td) => td.textContent.trim())
        );
        """,
    )
    assert out == [
        ["Berth Control", "read in 14 sessions since it last learned", "last learned 53 days ago"],
        ["Crane Crew", "read in 6 sessions since it last learned", "last learned 15 days ago"],
        ["Customs Office", "read in 3 sessions since it last learned", "never learned"],
        ["Harbour Ops", "read in 0 sessions since it last learned", "last learned 1 days ago"],
    ]


# ---------------------------------------------------------------------------
# Item 2: Sessions (7 / 30 / 90 days) + coverage note + never 0 for not_kept
# ---------------------------------------------------------------------------


def test_item2_sessions_7_30_90_sums_match_fixture_and_coverage_note() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-stat="sessions-contributed"]').length === 1);
        const snap = () => ({
          contributed: page.text('[data-stat="sessions-contributed"]'),
          closed_out: page.text('[data-stat="sessions-closed-out"]'),
          silent: page.text('[data-stat="sessions-silent"]'),
          note: page.all('[data-note="sessions-coverage"]').map((n) => n.textContent.trim()),
        });
        const w30 = snap();
        await page.click(page.button("7 days"));
        await page.wait(40);
        const w7 = snap();
        await page.click(page.button("90 days"));
        await page.wait(40);
        const w90 = snap();
        return { w7, w30, w90 };
        """,
    )

    for key, days in (("w7", 7), ("w30", 30), ("w90", 90)):
        exp = _expected_sessions(fx, days)
        got = out[key]
        t = exp["total"]
        assert (
            got["contributed"]
            == f"{_fmt_int(exp['contributed'])} ({_fmt_share(exp['contributed'], t)})"
        )
        assert (
            got["closed_out"]
            == f"{_fmt_int(exp['closed_out'])} ({_fmt_share(exp['closed_out'], t)})"
        )
        assert got["silent"] == f"{_fmt_int(exp['silent'])} ({_fmt_share(exp['silent'], t)})"

    assert out["w7"]["note"] == []
    assert out["w30"]["note"] == []
    assert out["w90"]["note"] == ["Sessions not kept before 2026-10-15."]


def test_item2_all_not_kept_sessions_never_rendered_as_zero() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    # Build a 7-day slice where every day has sessions not kept.
    fx["coverage"]["sessions"] = "2026-12-30"
    for d in fx["days"]:
        d.pop("sessions", None)
        d["not_kept"] = sorted(set([*(d.get("not_kept") or []), "sessions"]))

    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-section="sessions"]').length === 1);
        return page.text('[data-section="sessions"]');
        """,
    )
    assert "not kept" in out.lower()
    assert "Sessions not kept before 2026-12-30." in out
    assert "0 (" not in out


# ---------------------------------------------------------------------------
# Item 3: Judge usage (sums, cost, price_note, X of Y only with token_limit)
# ---------------------------------------------------------------------------


def test_item3_judge_usage_without_token_limit_and_mixed_pricing() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-stat="judge-calls"]').length === 1);
        const snap = () => ({
          calls: page.text('[data-stat="judge-calls"]'),
          tokens: page.text('[data-stat="judge-tokens"]'),
          cost: page.text('[data-stat="judge-cost"]'),
          limit: page.all('[data-stat="judge-today-limit"]').map((n) => n.textContent),
          priceNote: page.all('[data-note="price-note"]').map((n) => n.textContent),
          section: page.text('[data-section="judge-usage"]'),
        });
        const w30 = snap();
        await page.click(page.button("7 days"));
        await page.wait(40);
        const w7 = snap();
        await page.click(page.button("90 days"));
        await page.wait(40);
        const w90 = snap();
        return { w7, w30, w90 };
        """,
    )

    for key, days in (("w7", 7), ("w30", 30), ("w90", 90)):
        exp = _expected_judge(fx, days)
        got = out[key]
        assert got["calls"] == _fmt_int(exp["calls"])
        assert got["tokens"] == f"{_fmt_int(exp['tokens'])} tokens"
        assert got["limit"] == []
        assert " of " not in got["section"]

    # 7-day window has every row priced -> shows dollar sum, no unknown-cost note.
    exp7 = _expected_judge(fx, 7)
    assert exp7["missing_price"] is False
    assert out["w7"]["cost"].startswith("$")
    assert "cost not known" not in out["w7"]["cost"]
    assert out["w7"]["priceNote"] == []

    # 30-day and 90-day windows include unpriced rows -> unknown cost + price_note.
    for key in ("w30", "w90"):
        assert out[key]["cost"] == "cost not known for some calls"
        assert out[key]["priceNote"] == [fx["price_note"]]


def test_item3_judge_usage_with_token_limit_shows_x_of_y_tokens() -> None:
    fx = _load(FIXTURE_WITH_LIMIT)
    exp30 = _expected_judge(fx, 30)
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-stat="judge-today-limit"]').length === 1);
        return {
          today: page.text('[data-stat="judge-today-limit"]'),
          total: page.text('[data-stat="judge-tokens"]'),
        };
        """,
    )
    assert out["today"] == f"{_fmt_int(exp30['today_tokens'])} of 250,000 tokens"
    assert out["total"] == f"{_fmt_int(exp30['tokens'])} tokens"


# ---------------------------------------------------------------------------
# Item 4: Table by day, scope and kind (columns, order, load more, filters, not_kept)
# ---------------------------------------------------------------------------


def test_item4_daily_table_columns_order_load_more_filters_and_not_kept() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-section="daily-table"] tbody tr').length > 0);
        const headers = page.all('[data-section="daily-table"] thead th').map(
          (th) => th.textContent
        );
        const initialTotal = page.text('[data-stat="table-total"]');
        const initialRows = page.all('[data-section="daily-table"] tbody tr').map(
          (tr) => tr.querySelectorAll("td").map((td) => td.textContent.trim())
        );

        // Load more increases rendered rows.
        await page.click(page.button("Load more"));
        await page.wait(30);
        const afterMoreCount = page.all('[data-section="daily-table"] tbody tr').length;
        const afterMoreTotal = page.text('[data-stat="table-total"]');

        // Switch to 90 days and filter to context kind, then load all to inspect not_kept cells.
        await page.click(page.button("90 days"));
        await page.wait(40);
        const kindBtn = page.all('[data-filter="kind"] .ds-chips button')
          .find((b) => b.textContent.startsWith("context "));
        await page.click(kindBtn);
        await page.wait(30);
        while (page.all('[data-section="daily-table"] .ds-health-more button').length > 0) {
          await page.click(page.button("Load more"));
          await page.wait(10);
        }
        const contextRows90 = page.all('[data-section="daily-table"] tbody tr').map(
          (tr) => tr.querySelectorAll("td").map((td) => td.textContent.trim())
        );

        // Scope filter narrows to Harbour Ops only.
        const scopeBtn = page.all('[data-filter="scope"] .ds-chips button')
          .find((b) => b.textContent.startsWith("Harbour Ops "));
        await page.click(scopeBtn);
        await page.wait(30);
        const harbourScopes = page.all('[data-section="daily-table"] tbody tr').map(
          (tr) => tr.querySelectorAll("td")[1].textContent.trim()
        );

        return {
          headers,
          initialTotal,
          initialRows,
          afterMoreCount,
          afterMoreTotal,
          contextRows90,
          harbourScopes,
        };
        """,
    )

    assert out["headers"] == [
        "Day",
        "Scope",
        "Kind",
        "Sent",
        "Accepted",
        "Declined",
        "Removed",
        "Judge calls",
        "Tokens",
        "Cost",
    ]
    # Newest first
    days = [row[0] for row in out["initialRows"]]
    assert days == sorted(days, reverse=True)
    # Scope names, never raw scope ids
    scopes_shown = {row[1] for row in out["initialRows"]}
    assert not any(s.startswith("g_") for s in scopes_shown), scopes_shown
    assert {"Harbour Ops", "Berth Control", "Crane Crew"} & scopes_shown

    # Pagination: 25 initially, load more expands, total always shown
    assert out["initialTotal"].startswith("Showing 25 of ")
    assert out["afterMoreCount"] > 25
    assert " of " in out["afterMoreTotal"]

    # Kind filter kept only context rows
    assert all(row[2] == "context" for row in out["contextRows90"])

    # Days before 2026-11-10 carry not_kept: ["judge_usage"] -> cells show "not kept", never 0/blank
    pre_judge_rows = [row for row in out["contextRows90"] if row[0] < "2026-11-10"]
    assert pre_judge_rows, "expected rows before judge_usage coverage"
    for row in pre_judge_rows:
        assert row[7] == "not kept", row
        assert row[8] == "not kept", row
        assert row[9] == "not kept", row
    # Days before 2026-10-20 also carry not_kept: ["removals"] -> Removed shows "not kept"
    pre_rem_rows = [row for row in out["contextRows90"] if row[0] < "2026-10-20"]
    assert pre_rem_rows
    for row in pre_rem_rows:
        assert row[6] == "not kept", row

    # Scope filter leaves only Harbour Ops
    assert out["harbourScopes"] and set(out["harbourScopes"]) == {"Harbour Ops"}


# ---------------------------------------------------------------------------
# Item 5: Not on this page (no version comparison, no memory-over-time; no inline styles/colours)
# ---------------------------------------------------------------------------


def test_item5_no_version_comparison_or_memory_over_time_or_inline_styles() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    text = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-section="freshness"]').length === 1);
        return page.text('.ds-health');
        """,
    )
    lower = text.lower()
    assert "compare version" not in lower
    assert "1.26.0" not in lower
    assert "memory over time" not in lower

    jsx = (UI / "health.jsx").read_text(encoding="utf-8")
    assert "style=" not in jsx
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b", jsx)
    assert "rgb(" not in jsx and "rgba(" not in jsx


# ---------------------------------------------------------------------------
# Item 6: States (loading, error keeping last data, empty store, 422 bad range)
# ---------------------------------------------------------------------------


def test_item6_loading_state() -> None:
    out = _health_page(
        None,
        """
        await page.wait(40);
        return page.text(".ds-health");
        """,
        hold_health=True,
    )
    assert "Loading…" in out


def test_item6_error_shows_message_and_keeps_last_data() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-section="freshness"] tbody tr').length === 4);
        await page.click(page.button("90 days"));
        await page.until(() => page.all('[role="alert"]').length === 1, "error bar");
        return {
          alert: page.text('[role="alert"]'),
          freshnessRows: page.all('[data-section="freshness"] tbody tr').length,
        };
        """,
        fail_after=1,
        fail_status=500,
        fail_detail="temporary database error",
    )
    assert "temporary database error" in out["alert"]
    assert out["freshnessRows"] == 4


def test_item6_empty_store_shows_nothing_recorded_yet() -> None:
    empty = {
        "since": "2026-11-26",
        "until": "2026-12-25",
        "scope_id": None,
        "timezone": "UTC",
        "coverage": {
            "record": None,
            "judge_usage": None,
            "sessions": None,
            "removals": None,
            "engine_versions": None,
        },
        "token_limit": None,
        "price_note": None,
        "days": [],
        "freshness": [],
    }
    out = _health_page(
        empty,
        """
        await page.until(() => page.all(".ds-empty").length === 1);
        return page.text(".ds-empty");
        """,
    )
    assert "Nothing recorded yet" in out


def test_item6_422_bad_range_shows_server_message() -> None:
    out = _health_page(
        None,
        """
        await page.until(() => page.all('[role="alert"]').length === 1);
        return page.text('[role="alert"]');
        """,
        health_status=422,
        health_detail="Range cannot exceed 366 days.",
    )
    assert "Range cannot exceed 366 days." in out


# ---------------------------------------------------------------------------
# Item 7: Top nav placement, keyboard reachability, dark mode
# ---------------------------------------------------------------------------


def test_item7_health_in_nav_after_settings_keyboard_and_dark_mode() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-filter="scope"] button').length > 0);
        const navLabels = page.all(".shell-nav button").slice(0, 5).map(
          (b) => b.textContent.trim()
        );
        const healthBtn = page.button("Health");
        const active = healthBtn.getAttribute("aria-current");
        const winBtn = page.button("7 days");
        await page.tabTo(winBtn);
        const winFocused = document.activeElement === winBtn;
        const scopeBtn = page.one('[data-filter="scope"] button');
        await page.tabTo(scopeBtn);
        const selFocused = document.activeElement === scopeBtn;
        const darkBefore = document.documentElement.matches(".dark");
        await page.click(page.all(".shell-top button").pop());
        const darkAfter = document.documentElement.matches(".dark");
        return {
          navLabels,
          active,
          winFocused,
          selFocused,
          darkBefore,
          darkAfter,
          errors: page.errors,
        };
        """,
    )
    assert out["navLabels"] == ["Graph", "History", "Fleet", "Settings", "Health"]
    assert out["active"] == "page"
    assert out["winFocused"] is True
    assert out["selFocused"] is True
    assert (out["darkBefore"], out["darkAfter"]) == (False, True)
    assert out["errors"] == []


# ---------------------------------------------------------------------------
# Real served GET /health route (engine functions + protect_console(create_app()))
# ---------------------------------------------------------------------------

OPEN_SERVED = """
const asked = [];
const served = globalThis.fetch;
const answer = async (path, options) => {
  const sent = options && { method: options.method, headers: options.headers, body: options.body };
  const res = await served(base + path, sent);
  asked.push([path, res.status]);
  return { status: res.status, body: await res.json().catch(() => ({})) };
};
const page = require(DOM).open(UI, { answer });
await page.until(() => page.all(".shell-nav button").length > 0, "the top bar");
await page.click(page.button("Health"));
"""


def _start_served(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    world: World,
) -> tuple[str, uvicorn.Server, threading.Thread]:
    _env(
        monkeypatch,
        tmp_path,
        tmp_path / "fleet.yaml",
        str(tmp_path / "strata.db"),
        str(world.summaries.summaries_dir),
    )
    monkeypatch.delenv("STRATA_JUDGE_PRICE_TABLE", raising=False)
    monkeypatch.delenv("STRATA_JUDGE_DAILY_TOKEN_CAP", raising=False)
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


def _clean_text(text: str) -> None:
    for broken in ("undefined", "[object Object]", "NaN", "could not be read", "Invalid Date"):
        assert broken not in text


def test_health_page_renders_real_served_health_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World(tmp_path)
    now = datetime.now(UTC)
    now_sql = now.strftime("%Y-%m-%d %H:%M:%S")
    yesterday_sql = (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")

    # Seed notes (accepted context + declined directive) using engine helpers.
    _note(
        world,
        "c_web_ok",
        "Keep staging migrations idempotent.",
        scope="g_web",
        session="s_contrib",
        decision="accept_as_context",
        at=yesterday_sql,
    )
    _note(
        world,
        "c_api_no",
        "Skip lint on hotfixes.",
        scope="g_api",
        session="s_contrib",
        decision="decline",
        at=now_sql,
    )

    # Seed a real removal via operator_retire + RecordStore.append_directive_drops.
    operator_retire(
        "g_org",
        "c_suite",
        reason="replaced by automated checks",
        fleet=world.fleet,
        record_store=world.store,
        summary_store=world.summaries,
    )
    world.store.append_directive_drops(
        scope_id="g_org",
        summary_version=2,
        drops=[("c_suite", "retire", None)],
    )

    # Seed real session files via SessionStateStore.
    sessions = SessionStateStore(sessions_dir_for(world.summaries.summaries_dir))
    sessions.record_read("s_contrib", "g_web", now=now)
    sessions.record_contribution("s_contrib", now=now)
    sessions.record_read("s_silent_1", "g_api", now=now)
    sessions.record_read("s_silent_2", "g_api", now=now)
    sessions.record_read("s_silent_3", "g_web", now=now)

    # Seed a real judge_usage row via metered_messages_create.
    fake_client = SimpleNamespace(
        messages=SimpleNamespace(
            create=lambda **_kw: SimpleNamespace(
                model="test-judge-model",
                usage=SimpleNamespace(input_tokens=1500, output_tokens=500),
                stop_reason="end_turn",
            )
        )
    )
    previous = judge_usage.bind_usage_db(str(tmp_path / "strata.db"))
    try:
        judge_usage.metered_messages_create(
            fake_client,
            {
                "model": "test-judge-model",
                "tool_choice": {"type": "tool", "name": "submit_judgment"},
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            "SCOPE: Web (id=g_web)\nNEW CONTRIBUTION TO JUDGE:\n- id: c_web_ok"
                        ),
                    }
                ],
            },
            provider="anthropic",
            scope_id="g_web",
        )
    finally:
        judge_usage.unbind_usage_db(previous)

    base, server, thread = _start_served(tmp_path, monkeypatch, world)
    try:
        today = now.date().isoformat()
        since = (now.date() - timedelta(days=29)).isoformat()
        real = httpx.get(f"{base}/health", params={"since": since, "until": today}).json()

        out = _node(
            OPEN_SERVED
            + """
            await page.until(
              () => page.all('[data-section="freshness"] tbody tr').length > 0
                && page.all('[data-section="daily-table"] tbody tr').length > 0,
              "real health page"
            );
            return {
              text: page.text(".ds-health"),
              freshness: page.all('[data-section="freshness"] tbody tr').map(
                (tr) => tr.querySelectorAll("td").map((td) => td.textContent.trim())
              ),
              contributed: page.text('[data-stat="sessions-contributed"]'),
              closedOut: page.text('[data-stat="sessions-closed-out"]'),
              silent: page.text('[data-stat="sessions-silent"]'),
              judgeCalls: page.text('[data-stat="judge-calls"]'),
              judgeTokens: page.text('[data-stat="judge-tokens"]'),
              judgeCost: page.text('[data-stat="judge-cost"]'),
              priceNote: page.all('[data-note="price-note"]').map((n) => n.textContent.trim()),
              tableRows: page.all('[data-section="daily-table"] tbody tr').map(
                (tr) => tr.querySelectorAll("td").map((td) => td.textContent.trim())
              ),
              asked,
              errors: page.errors,
            };
            """,
            base=base,
        )

        assert [a for a in out["asked"] if a[1] != 200] == []
        assert any(path.startswith("/health?") for path, _ in out["asked"])
        assert out["errors"] == []
        _clean_text(out["text"])

        # Freshness table matches the real /health response order and values.
        expected_freshness = [
            [
                row["name"],
                f"read in {row['sessions_read_since']} sessions since it last learned",
                "never learned"
                if row["last_learned_at"] is None
                else f"last learned {row['days_since']} days ago",
            ]
            for row in real["freshness"]
        ]
        assert out["freshness"] == expected_freshness

        # Sessions and judge summaries match the real /health response.
        exp_sessions = _expected_sessions(real, 30)
        t = exp_sessions["total"]
        contrib_n = exp_sessions["contributed"]
        closed_n = exp_sessions["closed_out"]
        silent_n = exp_sessions["silent"]
        assert out["contributed"] == f"{_fmt_int(contrib_n)} ({_fmt_share(contrib_n, t)})"
        assert out["closedOut"] == f"{_fmt_int(closed_n)} ({_fmt_share(closed_n, t)})"
        assert out["silent"] == f"{_fmt_int(silent_n)} ({_fmt_share(silent_n, t)})"

        exp_judge = _expected_judge(real, 30)
        assert exp_judge["calls"] == 1
        assert exp_judge["tokens"] == 2000
        assert out["judgeCalls"] == "1"
        assert out["judgeTokens"] == "2,000 tokens"
        assert out["judgeCost"] == "cost not known for some calls"
        assert out["priceNote"] == [real["price_note"]]

        # Daily table shows scope names (never raw ids) plus real notes, removal, and judge rows.
        scopes_shown = {row[1] for row in out["tableRows"]}
        assert not any(s.startswith("g_") for s in scopes_shown), scopes_shown
        kinds_shown = {row[2] for row in out["tableRows"]}
        assert "judgment" in kinds_shown
        assert any(
            row[0] == today and row[1] == "Org" and row[2] == "directive" and row[6] == "1"
            for row in out["tableRows"]
        ), out["tableRows"]
        yesterday = (now - timedelta(days=1)).date().isoformat()
        assert any(
            row[0] == yesterday and row[1] == "Web" and row[6] == "not kept"
            for row in out["tableRows"]
        ), out["tableRows"]
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        world.close()
        get_settings.cache_clear()


def test_health_page_empty_real_served_store_shows_nothing_recorded_yet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A freshly opened real store records engine_versions; Health still shows empty state."""
    world = World(tmp_path)
    base, server, thread = _start_served(tmp_path, monkeypatch, world)
    try:
        real = httpx.get(f"{base}/health").json()
        assert real["coverage"]["engine_versions"] is not None
        assert real["coverage"]["record"] is None

        out = _node(
            OPEN_SERVED
            + """
            await page.until(() => page.all(".ds-empty").length === 1, "empty state");
            return { empty: page.text(".ds-empty"), asked, errors: page.errors };
            """,
            base=base,
        )
        assert "Nothing recorded yet" in out["empty"]
        assert [a for a in out["asked"] if a[1] != 200] == []
        assert out["errors"] == []
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        world.close()
        get_settings.cache_clear()
