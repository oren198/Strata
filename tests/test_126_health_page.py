"""S10b: the Console's Health page, drawn by its own files over tests/console_dom.js.

Covers the approved Console sketch requirements (Task 12d) against invented 90-day fixtures
in ``tests/fixtures/health_page/`` (edge cases: not_kept, all-unpriced, mixed-priced, with and
without token_limit, singular labels) and against the real served ``GET /health`` route built
from the engine's own functions.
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
    calls = input_tokens = output_tokens = today_in = today_out = rows = 0
    priced_rows = unpriced_rows = 0
    cost_sum = 0.0
    for d in _window_days(fixture, window):
        if "judge_usage" in (d.get("not_kept") or []) or "judge" not in d:
            continue
        if cov and d["day"] < cov:
            continue
        for row in d["judge"]:
            rows += 1
            calls += row["calls"]
            in_tok = row["input_tokens"]
            out_tok = row["output_tokens"]
            input_tokens += in_tok
            output_tokens += out_tok
            if d["day"] == end_s:
                today_in += in_tok
                today_out += out_tok
            if isinstance(row.get("cost_usd"), int | float):
                cost_sum += float(row["cost_usd"])
                priced_rows += 1
            else:
                unpriced_rows += 1
    return {
        "calls": calls,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "tokens": input_tokens + output_tokens,
        "today_in": today_in,
        "today_out": today_out,
        "today_tokens": today_in + today_out,
        "cost_sum": cost_sum,
        "priced_rows": priced_rows,
        "unpriced_rows": unpriced_rows,
        "rows": rows,
    }


def _fmt_int(n: int) -> str:
    return f"{n:,}"


def _fmt_day(iso_day: str) -> str:
    d = date.fromisoformat(iso_day)
    return f"{d.strftime('%b')} {d.day}, {d.year}"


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
  if (path === "/staleness") {
    return { status: 200, body: { scopes: [] } };
  }
  if (path.endsWith("/summary")) {
    return { status: 200, body: { version: 1, directives: [], context: "", retirements: [] } };
  }
  if (path.endsWith("/knowledge")) {
    return { status: 200, body: { directives: [], context_lines: [], retired: [] } };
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
    if fixture and fixture.get("freshness"):
        known = {s["id"] for s in world["scopes"]}
        for row in fixture["freshness"]:
            if row["scope_id"] not in known:
                world["scopes"].append(
                    {
                        "id": row["scope_id"],
                        "name": row["name"],
                        "stratum_id": "teams",
                        "color": "#5b6bbf",
                    }
                )
    return _node(OPEN + script, world=world)


# ---------------------------------------------------------------------------
# Item 3: Freshness, worst first (order, links to scope panel, singular words)
# ---------------------------------------------------------------------------


def test_item1_freshness_worst_first_order_links_and_no_memory_yet() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-section="freshness"] tbody tr').length === 4);
        const heading = page.text('[data-section="freshness"] h2');
        const rows = page.all('[data-section="freshness"] tbody tr').map(
          (tr) => tr.querySelectorAll("td").map((td) => td.textContent.trim())
        );
        const links = page.all('[data-section="freshness"] tbody button.ds-link').map(
          (b) => b.textContent.trim()
        );
        // Clicking a scope link opens its panel on the Graph page.
        await page.click(page.one('[data-section="freshness"] tbody button.ds-link'));
        await page.until(() => page.all(".ds-panel").length === 1, "scope panel");
        const panelTitle = page.text(".ds-panel h2");
        const activeNav = page.all(".shell-nav button").find(
          (b) => b.getAttribute("aria-current") === "page"
        ).textContent.trim();
        return { heading, rows, links, panelTitle, activeNav };
        """,
    )
    assert out["heading"] == "Freshness, worst first"
    assert out["rows"] == [
        ["Berth Control", "14 sessions", "53 days ago", "—"],
        ["Crane Crew", "6 sessions", "15 days ago", "—"],
        ["Harbour Ops", "0 sessions", "1 day ago", "—"],
        ["Customs Office", "—", "No memory yet", "—"],
    ]
    assert out["links"] == ["Berth Control", "Crane Crew", "Harbour Ops", "Customs Office"]
    assert out["panelTitle"] == "Berth Control"
    assert out["activeNav"] == "Graph"


def test_freshness_puts_no_memory_yet_last_even_when_engine_sends_it_first() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    fx["freshness"] = [
        {
            "scope_id": "g_customs",
            "name": "Customs Office",
            "last_learned_at": None,
            "days_since": None,
            "sessions_read_since": 25,
        },
        {
            "scope_id": "g_berth",
            "name": "Berth Control",
            "last_learned_at": "2026-11-02T10:00:00+00:00",
            "days_since": 53,
            "sessions_read_since": 14,
        },
        {
            "scope_id": "g_new",
            "name": "New Dock",
            "last_learned_at": None,
            "days_since": None,
            "sessions_read_since": 9,
        },
        {
            "scope_id": "g_crane",
            "name": "Crane Crew",
            "last_learned_at": "2026-12-10T10:00:00+00:00",
            "days_since": 15,
            "sessions_read_since": 6,
        },
        {
            "scope_id": "g_harbour",
            "name": "Harbour Ops",
            "last_learned_at": "2026-12-25T10:00:00+00:00",
            "days_since": 0,
            "sessions_read_since": 1,
        },
    ]
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-section="freshness"] tbody tr').length === 5);
        return page.all('[data-section="freshness"] tbody tr').map(
          (tr) => tr.querySelectorAll("td").map((td) => td.textContent.trim())
        );
        """,
    )
    assert out == [
        ["Berth Control", "14 sessions", "53 days ago", "—"],
        ["Crane Crew", "6 sessions", "15 days ago", "—"],
        ["Harbour Ops", "1 session", "today", "—"],
        ["Customs Office", "—", "No memory yet", "—"],
        ["New Dock", "—", "No memory yet", "—"],
    ]


def test_singular_words_one_session_today_and_no_memory_yet() -> None:
    fx = {
        "since": "2026-12-25",
        "until": "2026-12-25",
        "scope_id": None,
        "timezone": "UTC",
        "coverage": {
            "record": "2026-12-25",
            "judge_usage": "2026-12-25",
            "sessions": "2026-12-25",
            "removals": "2026-12-25",
            "engine_versions": "2026-12-25",
        },
        "token_limit": None,
        "price_note": "No price table is set (STRATA_JUDGE_PRICE_TABLE); tokens only.",
        "days": [
            {
                "day": "2026-12-25",
                "engine_versions": ["1.26.0"],
                "notes": [
                    {
                        "scope_id": "g_harbour",
                        "kind": "context",
                        "sent": 1,
                        "accepted": 1,
                        "declined": 0,
                        "held": 0,
                        "rejected": 0,
                        "lapsed": 0,
                        "judge_failed": 0,
                        "waiting": 0,
                        "removed": 0,
                    }
                ],
                "judge": [
                    {
                        "scope_id": "g_harbour",
                        "call_kind": "judgment",
                        "calls": 1,
                        "input_tokens": 500,
                        "output_tokens": 100,
                        "cost_usd": None,
                    }
                ],
                "sessions": [
                    {"scope_id": "g_harbour", "contributed": 1, "closed_out": 0, "silent": 0}
                ],
            }
        ],
        "freshness": [
            {
                "scope_id": "g_harbour",
                "name": "Harbour Ops",
                "last_learned_at": "2026-12-25T10:00:00+00:00",
                "days_since": 0,
                "sessions_read_since": 1,
            },
            {
                "scope_id": "g_customs",
                "name": "Customs Office",
                "last_learned_at": None,
                "days_since": None,
                "sessions_read_since": 4,
            },
        ],
    }
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-section="freshness"] tbody tr').length === 2);
        return {
          freshness: page.all('[data-section="freshness"] tbody tr').map(
            (tr) => tr.querySelectorAll("td").map((td) => td.textContent.trim())
          ),
          sessionsTotal: page.text('[data-stat="sessions-total"]'),
          judgeWindow: page.text('[data-section="judge-window-totals"]'),
          whole: page.text(".ds-health"),
        };
        """,
    )
    assert out["freshness"] == [
        ["Harbour Ops", "1 session", "today", "—"],
        ["Customs Office", "—", "No memory yet", "—"],
    ]
    assert out["sessionsTotal"] == "1 session. Counts sessions, not agents."
    assert "1 call" in out["judgeWindow"]
    assert "0 days ago" not in out["whole"]
    assert "4 sessions" not in out["whole"]


# ---------------------------------------------------------------------------
# Item 1: What sessions did (3-part bar, sketch wording, 7/30/90 sums, not_kept)
# ---------------------------------------------------------------------------


def test_item2_what_sessions_did_bar_wording_and_7_30_90_sums() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-stat="sessions-breakdown"]').length === 1);
        const snap = () => ({
          heading: page.text('[data-section="sessions"] h2'),
          barCount: page.all('[data-section="sessions"] .ds-health-bar svg rect').length,
          breakdown: page.text('[data-stat="sessions-breakdown"]'),
          total: page.text('[data-stat="sessions-total"]'),
          note: page.all('[data-note="sessions-coverage"]').map((n) => n.textContent.trim()),
          section: page.text('[data-section="sessions"]'),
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
        assert got["heading"] == "What sessions did"
        assert got["barCount"] >= 2  # track + at least 1 segment
        assert got["breakdown"] == (
            f"{_fmt_int(exp['contributed'])} contributed · "
            f"{_fmt_int(exp['closed_out'])} closed with nothing to record · "
            f"{_fmt_int(exp['silent'])} read and gave nothing back"
        )
        assert got["total"] == f"{_fmt_int(exp['total'])} sessions. Counts sessions, not agents."
        assert "Silent" not in got["section"]
        assert "Closed out" not in got["section"]

    assert out["w7"]["note"] == []
    assert out["w30"]["note"] == []
    assert out["w90"]["note"] == ["Sessions not kept before Oct 15, 2026."]


def test_item2_all_not_kept_sessions_never_rendered_as_zero() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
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
    assert "Sessions not kept before Dec 30, 2026." in out
    assert "contributed" not in out


# ---------------------------------------------------------------------------
# Item 2 & 5: Judge use today (in/out split, with/without limit, all-unpriced vs mixed)
# ---------------------------------------------------------------------------


def test_item3_judge_use_today_without_limit_and_mixed_pricing() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-stat="judge-calls"]').length === 1);
        const snap = () => ({
          heading: page.text('[data-section="judge-usage"] h2'),
          today: page.text('[data-stat="judge-today"]'),
          split: page.text('[data-stat="judge-today-split"]'),
          calls: page.text('[data-stat="judge-calls"]'),
          tokens: page.text('[data-stat="judge-tokens"]'),
          cost: page.text('[data-stat="judge-cost"]'),
          limit: page.all('[data-stat="judge-today-limit"]').map((n) => n.textContent),
          limitBar: page.all('[data-section="judge-usage"] .ds-health-bar').length,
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
        assert got["heading"] == "Judge use today"
        assert got["today"] == f"{_fmt_int(exp['today_tokens'])} tokens"
        assert got["split"] == (
            f"{_fmt_int(exp['today_in'])} in, {_fmt_int(exp['today_out'])} out. "
            "No daily limit is set."
        )
        assert got["calls"] == _fmt_int(exp["calls"])
        assert got["tokens"] == f"{_fmt_int(exp['tokens'])} tokens"
        assert got["limit"] == []
        assert got["limitBar"] == 0
        assert " of " not in got["section"]

    exp7 = _expected_judge(fx, 7)
    assert exp7["unpriced_rows"] == 0
    assert out["w7"]["cost"].startswith("$")
    assert "cost not known" not in out["w7"]["cost"]
    assert out["w7"]["priceNote"] == []

    for key in ("w30", "w90"):
        assert out[key]["cost"] == "cost not known for some calls"
        assert out[key]["priceNote"] == [fx["price_note"]]


def test_item3_all_unpriced_calls_never_say_some_calls() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    for d in fx["days"]:
        for row in d.get("judge") or []:
            row["cost_usd"] = None

    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-stat="judge-cost"]').length === 1);
        return {
          cost: page.text('[data-stat="judge-cost"]'),
          tableCosts: page.all('[data-section="judge-table"] tbody tr').map(
            (tr) => tr.querySelectorAll("td")[6].textContent.trim()
          ),
          whole: page.text(".ds-health"),
        };
        """,
    )
    assert out["cost"] == "no price set"
    assert out["tableCosts"] and set(out["tableCosts"]) == {"no price set"}
    assert "cost not known for some calls" not in out["whole"]


def test_item3_judge_use_today_with_token_limit_shows_bar_and_midnight_utc() -> None:
    fx = _load(FIXTURE_WITH_LIMIT)
    exp30 = _expected_judge(fx, 30)
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-stat="judge-today-limit"]').length === 1);
        return {
          today: page.text('[data-stat="judge-today-limit"]'),
          split: page.text('[data-stat="judge-today-split"]'),
          barLabel: page.one('[data-section="judge-usage"] .ds-health-bar')
            .getAttribute("aria-label"),
          total: page.text('[data-stat="judge-tokens"]'),
        };
        """,
    )
    assert out["today"] == f"{_fmt_int(exp30['today_tokens'])} of 250,000 tokens"
    assert out["split"] == (
        f"{_fmt_int(exp30['today_in'])} in, {_fmt_int(exp30['today_out'])} out. "
        "At the limit, new notes wait unjudged until midnight UTC."
    )
    assert out["barLabel"] == "Share of the daily limit used"
    assert out["total"] == f"{_fmt_int(exp30['tokens'])} tokens"


# ---------------------------------------------------------------------------
# Item 4, 5 & 6: Two separate tables, filters, Load more, dates via format.jsx, not_kept
# ---------------------------------------------------------------------------


def test_item4_two_separate_tables_filters_load_more_dates_and_not_kept() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-section="judge-table"] tbody tr').length > 0);
        const judgeHeading = page.text('[data-section="judge-table"] h2');
        const judgeHeaders = page.all('[data-section="judge-table"] thead th').map(
          (th) => th.textContent
        );
        const judgeTotalBefore = page.text('[data-stat="judge-table-total"]');
        const judgeRowsInitial = page.all('[data-section="judge-table"] tbody tr').map(
          (tr) => tr.querySelectorAll("td").map((td) => td.textContent.trim())
        );
        const judgeDates = page.all('[data-section="judge-table"] tbody time.ds-health-day').map(
          (t) => ({ dt: t.getAttribute("dateTime"), text: t.textContent.trim() })
        );
        const priceHelp = page.text('[data-note="price-help"]');

        const notesHeading = page.text('[data-section="notes-table"] h2');
        const notesHeaders = page.all('[data-section="notes-table"] thead th').map(
          (th) => th.textContent
        );
        const notesTotalBefore = page.text('[data-stat="notes-table-total"]');
        const notesRowsInitial = page.all('[data-section="notes-table"] tbody tr').map(
          (tr) => tr.querySelectorAll("td").map((td) => td.textContent.trim())
        );

        // Load more on judge table increases rendered judge rows.
        await page.click(page.one('[data-section="judge-table"] .ds-health-more button'));
        await page.wait(30);
        const judgeAfterMore = page.all('[data-section="judge-table"] tbody tr').length;

        // Load more on notes table increases rendered notes rows.
        await page.click(page.one('[data-section="notes-table"] .ds-health-more button'));
        await page.wait(30);
        const notesAfterMore = page.all('[data-section="notes-table"] tbody tr').length;

        // Switch to 90 days and inspect pre-coverage removals in Notes table.
        await page.click(page.button("90 days"));
        await page.wait(40);
        const notesKindBtn = page.all('[data-filter="notes-kind"] .ds-chips button')
          .find((b) => b.textContent.startsWith("context "));
        await page.click(notesKindBtn);
        await page.wait(30);
        while (page.all('[data-section="notes-table"] .ds-health-more button').length > 0) {
          await page.click(page.one('[data-section="notes-table"] .ds-health-more button'));
          await page.wait(10);
        }
        const notesContext90 = page.all('[data-section="notes-table"] tbody tr').map((tr) => ({
          day: tr.querySelector("time").getAttribute("dateTime"),
          cells: tr.querySelectorAll("td").map((td) => td.textContent.trim()),
        }));

        // Scope filter on notes table narrows to Harbour Ops only.
        const notesScopeBtn = page.all('[data-filter="notes-scope"] .ds-chips button')
          .find((b) => b.textContent.startsWith("Harbour Ops "));
        await page.click(notesScopeBtn);
        await page.wait(30);
        const harbourScopes = page.all('[data-section="notes-table"] tbody tr').map(
          (tr) => tr.querySelectorAll("td")[1].textContent.trim()
        );

        // Kind filter on judge table narrows to review_pass only and checks "no price set".
        const judgeKindBtn = page.all('[data-filter="judge-kind"] .ds-chips button')
          .find((b) => b.textContent.startsWith("review pass "));
        await page.click(judgeKindBtn);
        await page.wait(30);
        const reviewRows = page.all('[data-section="judge-table"] tbody tr').map(
          (tr) => tr.querySelectorAll("td").map((td) => td.textContent.trim())
        );

        return {
          judgeHeading,
          judgeHeaders,
          judgeTotalBefore,
          judgeRowsInitial,
          judgeDates,
          priceHelp,
          notesHeading,
          notesHeaders,
          notesTotalBefore,
          notesRowsInitial,
          judgeAfterMore,
          notesAfterMore,
          notesContext90,
          harbourScopes,
          reviewRows,
        };
        """,
    )

    assert out["judgeHeading"] == "Judge use by day, scope and kind"
    assert out["judgeHeaders"] == ["Day", "Scope", "Call", "Calls", "Input", "Output", "Cost"]
    assert out["notesHeading"] == "Notes by day and scope"
    assert out["notesHeaders"] == [
        "Day",
        "Scope",
        "Kind",
        "Sent",
        "Accepted",
        "Declined",
        "Removed",
    ]

    # Newest first and dates formatted via format.jsx (e.g. "Dec 25, 2026")
    iso_days = [d["dt"] for d in out["judgeDates"]]
    assert iso_days == sorted(iso_days, reverse=True)
    assert out["judgeDates"][0]["text"] == _fmt_day(out["judgeDates"][0]["dt"])

    # No dashes anywhere in either table; no raw scope ids
    for rows in (out["judgeRowsInitial"], out["notesRowsInitial"]):
        for row in rows:
            assert "—" not in row, row
            assert not row[1].startswith("g_"), row

    # Pagination on both tables independently
    assert out["judgeTotalBefore"].startswith("Showing 25 of ")
    assert out["judgeAfterMore"] > 25
    assert out["notesTotalBefore"].startswith("Showing 25 of ")
    assert out["notesAfterMore"] > 25

    # Price help sentence mentions Settings / [judge] price_table / STRATA_JUDGE_PRICE_TABLE
    assert "Settings" in out["priceHelp"]
    assert "[judge] price_table" in out["priceHelp"]
    assert "STRATA_JUDGE_PRICE_TABLE" in out["priceHelp"]

    # Unpriced judge rows say "no price set"
    assert out["reviewRows"]
    assert all(row[2] == "review_pass" for row in out["reviewRows"])
    assert any(row[6] == "no price set" for row in out["reviewRows"])

    # Pre-coverage removals in Notes table show "not kept", never 0 or blank
    assert all(r["cells"][2] == "context" for r in out["notesContext90"])
    pre_rem = [r for r in out["notesContext90"] if r["day"] < "2026-10-20"]
    assert pre_rem
    for r in pre_rem:
        assert r["cells"][6] == "not kept", r

    assert out["harbourScopes"] and set(out["harbourScopes"]) == {"Harbour Ops"}


# ---------------------------------------------------------------------------
# Item 5 & 7: No version comparison, no memory-over-time, no inline styles/hex, no banned words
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
    assert "silent" not in lower
    assert "closed out" not in lower

    jsx = (UI / "health.jsx").read_text(encoding="utf-8")
    assert "style=" not in jsx
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b", jsx)
    assert "rgb(" not in jsx and "rgba(" not in jsx


# ---------------------------------------------------------------------------
# States: loading, error keeping last data, empty store, 422 bad range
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
# Nav placement, keyboard reachability, dark mode
# ---------------------------------------------------------------------------


def test_item7_health_in_nav_after_settings_keyboard_and_dark_mode() -> None:
    fx = _load(FIXTURE_NO_LIMIT)
    out = _health_page(
        fx,
        """
        await page.until(() => page.all('[data-filter="judge-scope"] button').length > 0);
        const navLabels = page.all(".shell-nav button").slice(0, 5).map(
          (b) => b.textContent.trim()
        );
        const healthBtn = page.button("Health");
        const active = healthBtn.getAttribute("aria-current");
        const winBtn = page.button("7 days");
        await page.tabTo(winBtn);
        const winFocused = document.activeElement === winBtn;
        const scopeBtn = page.one('[data-filter="judge-scope"] button');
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
    """Every number in both tables, sessions, judge use, and freshness matches the real store."""
    world = World(tmp_path)
    now = datetime.now(UTC)
    now_sql = now.strftime("%Y-%m-%d %H:%M:%S")
    yesterday_sql = (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")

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

    sessions = SessionStateStore(sessions_dir_for(world.summaries.summaries_dir))
    sessions.record_read("s_contrib", "g_web", now=now)
    sessions.record_contribution("s_contrib", now=now)
    sessions.record_read("s_silent_1", "g_api", now=now)
    sessions.record_read("s_silent_2", "g_api", now=now)
    sessions.record_read("s_silent_3", "g_web", now=now)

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
                && page.all('[data-section="judge-table"] tbody tr').length > 0
                && page.all('[data-section="notes-table"] tbody tr').length > 0,
              "real health page"
            );
            return {
              text: page.text(".ds-health"),
              freshness: page.all('[data-section="freshness"] tbody tr').map(
                (tr) => tr.querySelectorAll("td").map((td) => td.textContent.trim())
              ),
              sessionsBreakdown: page.text('[data-stat="sessions-breakdown"]'),
              sessionsTotal: page.text('[data-stat="sessions-total"]'),
              judgeToday: page.text('[data-stat="judge-today"]'),
              judgeSplit: page.text('[data-stat="judge-today-split"]'),
              judgeCalls: page.text('[data-stat="judge-calls"]'),
              judgeTokens: page.text('[data-stat="judge-tokens"]'),
              judgeCost: page.text('[data-stat="judge-cost"]'),
              judgeRows: page.all('[data-section="judge-table"] tbody tr').map((tr) => ({
                day: tr.querySelector("time").getAttribute("dateTime"),
                cells: tr.querySelectorAll("td").map((td) => td.textContent.trim()),
              })),
              noteRows: page.all('[data-section="notes-table"] tbody tr').map((tr) => ({
                day: tr.querySelector("time").getAttribute("dateTime"),
                cells: tr.querySelectorAll("td").map((td) => td.textContent.trim()),
              })),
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

        scope_names = {row["scope_id"]: row["name"] for row in real["freshness"]}

        # Freshness table keeps engine order for scopes with memory and puts "No memory yet" last.
        with_memory = []
        without_memory = []
        words = {"no_memory": "No memory yet", "stale": "Stale", "fresh": "Fresh"}
        for row in real["freshness"]:
            if row["last_learned_at"] is None and row["state"] == "no_memory":
                without_memory.append([row["name"], "—", "No memory yet", words[row["state"]]])
            else:
                reads = row["sessions_read_since"]
                days_ago = (
                    "—"
                    if row["last_learned_at"] is None
                    else "today"
                    if row["days_since"] == 0
                    else "1 day ago"
                    if row["days_since"] == 1
                    else f"{row['days_since']} days ago"
                )
                with_memory.append(
                    [
                        row["name"],
                        f"{reads} {'session' if reads == 1 else 'sessions'}",
                        days_ago,
                        # a scope that learned and has no summary file has lost it
                        "No summary yet" if row["state"] == "no_memory" else words[row["state"]],
                    ]
                )
        assert out["freshness"] == with_memory + without_memory

        # Sessions breakdown matches real /health response.
        exp_sessions = _expected_sessions(real, 30)
        assert out["sessionsBreakdown"] == (
            f"{_fmt_int(exp_sessions['contributed'])} contributed · "
            f"{_fmt_int(exp_sessions['closed_out'])} closed with nothing to record · "
            f"{_fmt_int(exp_sessions['silent'])} read and gave nothing back"
        )
        assert out["sessionsTotal"] == (
            f"{_fmt_int(exp_sessions['total'])} sessions. Counts sessions, not agents."
        )

        # Judge use today and window totals match real /health response.
        exp_judge = _expected_judge(real, 30)
        assert out["judgeToday"] == f"{_fmt_int(exp_judge['today_tokens'])} tokens"
        assert out["judgeSplit"] == (
            f"{_fmt_int(exp_judge['today_in'])} in, {_fmt_int(exp_judge['today_out'])} out. "
            "No daily limit is set."
        )
        assert out["judgeCalls"] == _fmt_int(exp_judge["calls"])
        assert out["judgeTokens"] == f"{_fmt_int(exp_judge['tokens'])} tokens"
        assert out["judgeCost"] == "no price set"
        assert "cost not known for some calls" not in out["text"]

        # Check EVERY row and EVERY number in Judge use table against real /health JSON.
        expected_judge_rows = []
        for d in sorted(real["days"], key=lambda x: x["day"], reverse=True):
            if "judge_usage" in (d.get("not_kept") or []) or "judge" not in d:
                continue
            for j in d["judge"]:
                expected_judge_rows.append(
                    (
                        d["day"],
                        [
                            _fmt_day(d["day"]),
                            scope_names.get(j["scope_id"], j["scope_id"] or "Fleet-wide"),
                            j["call_kind"],
                            _fmt_int(j["calls"]),
                            _fmt_int(j["input_tokens"]),
                            _fmt_int(j["output_tokens"]),
                            "no price set" if j["cost_usd"] is None else f"${j['cost_usd']:.2f}",
                        ],
                    )
                )
        got_judge_rows = [(r["day"], r["cells"]) for r in out["judgeRows"]]
        assert got_judge_rows == expected_judge_rows

        # Check EVERY row and EVERY number in Notes table against real /health JSON.
        expected_note_rows = []
        for d in sorted(real["days"], key=lambda x: x["day"], reverse=True):
            nk = set(d.get("not_kept") or [])
            rec_missing = "record" in nk or "notes" not in d
            rem_missing = "removals" in nk
            for n in d.get("notes") or []:
                expected_note_rows.append(
                    (
                        d["day"],
                        [
                            _fmt_day(d["day"]),
                            scope_names.get(n["scope_id"], n["scope_id"] or "Fleet-wide"),
                            n["kind"],
                            "not kept" if rec_missing else _fmt_int(n["sent"]),
                            "not kept" if rec_missing else _fmt_int(n["accepted"]),
                            "not kept" if rec_missing else _fmt_int(n["declined"]),
                            "not kept"
                            if rem_missing or "removed" not in n
                            else _fmt_int(n["removed"]),
                        ],
                    )
                )
        got_note_rows = [(r["day"], r["cells"]) for r in out["noteRows"]]
        assert got_note_rows == expected_note_rows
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
