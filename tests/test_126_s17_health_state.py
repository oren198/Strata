"""S17: Health names each scope Fresh, Stale or No memory yet, by the rule /staleness uses."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from strata.app import create_app
from strata.console_guard import protect_console
from strata.summary_store import ScopeSummary
from tests.test_126_s6a_attention import _note
from tests.test_126_s10a_health import _session, world  # noqa: F401
from tests.test_console_graph_shell import UI
from tests.v121_126_support import STAMP, World


def test_health_and_staleness_say_the_same_state_for_each_scope(world: World) -> None:  # noqa: F811
    world.summaries.write(
        "g_web",
        ScopeSummary(scope_id="g_web", directives=[], context="Web.", updated_at=STAMP),
    )
    _note(world, "c_web", "w", decision="accept_as_context")
    now = datetime.now(tz=UTC).isoformat()
    _session(world, "s_read", now, reads_by_scope={"g_web": {"count": 1, "last_read_at": now}})
    today = now[:10]

    with TestClient(protect_console(create_app()), base_url="http://127.0.0.1:8000") as http:
        health = http.get(f"/health?since={today}&until={today}").json()["freshness"]
        stale = http.get("/staleness").json()["scopes"]

    said = {row["scope_id"]: row["state"] for row in health}
    assert said == {"g_web": "stale", "g_org": "fresh", "g_api": "no_memory"}
    assert said == {row["scope_id"]: row["state"] for row in stale}


def test_health_says_where_older_judge_days_are() -> None:
    page = Path(UI, "health.jsx").read_text("utf-8")
    assert "For days before this window: <code>strata stats judge</code>." in page


def test_the_table_says_how_far_it_looks() -> None:
    assert "State and counts look back 30 days." in Path(UI, "health.jsx").read_text("utf-8")


def test_the_state_is_a_written_word() -> None:
    page = Path(UI, "health.jsx").read_text("utf-8")
    for word in ('"No memory yet"', '"Stale"', '"Fresh"'):
        assert word in page
    assert 'label: "State"' in page
