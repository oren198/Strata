"""The Needs you and Fleet pages fed the engine's own answers: one store with an entry of each
kind, built with the engine's functions and served as ``strata start`` serves it."""

from __future__ import annotations

import re
import shutil
import socket
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
import yaml

from strata import alerts, attention
from strata.app import create_app
from strata.console_guard import protect_console
from strata.fleet_changes import apply_as_operator, parse_change
from strata.fleet_config import FleetConfig
from strata.operator import operator_publish
from strata.record_store import PendingNoticeInput
from strata.settings import get_settings
from tests.test_126_s6a_attention import _directive, _note, _report, _retired_notice
from tests.test_126_s8_actions import _env, _missing, _reporter
from tests.test_app_correction_withdrawals import _seed_restorable_withdrawal
from tests.test_console_graph_shell import _node
from tests.v121_126_support import World, directive_answer

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

SKILL = "---\nname: dev\ndescription: >-\n  Writes the code\n  and its tests.\n---\nbody\n"
NOTE = "The staging host moved to the second floor."

OPEN = """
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
"""


def _seed(w: World) -> str:
    """One entry of each kind on the attention list, and applied fleet changes for the Fleet
    page. Returns the held condensation's id."""
    for change_type, payload in (
        ("rename", {"scope_id": "g_api", "name": "Api team"}),
        ("set_skills", {"scope_id": "g_web", "permitted_skills": ["dev"], "default_skill": "dev"}),
        ("describe", {"scope_id": "g_web", "description": "The website."}),
        ("add_edge", {"from": "g_api", "to": "g_web"}),
        ("remove_edge", {"from": "g_api", "to": "g_web"}),
        ("set_automation", {"level": "auto"}),
    ):
        apply_as_operator(w.fleet, w.store, parse_change(change_type, payload))

    def rule(text: str) -> str:
        return operator_publish(
            "g_org", text, record_store=w.store, summaries_dir=w.summaries.summaries_dir,
            fleet=w.fleet,
        ).id  # fmt: skip

    _missing(w)  # directive_missing
    _directive(w, "c_differs", "Sent.", "Stored.", prefix="[accept_as_directive; append c_differs]")
    _note(w, "c_nothing", NOTE)
    w.store.record_judgment(
        contribution_id="c_nothing", decision="accept_as_context", judged_by="judge",
        pending_notices=[PendingNoticeInput(kind="not_stored", reason="nothing was stored")],
    )  # fmt: skip
    _note(w, "c_failed", "The build takes 9 minutes.")
    w.store.record_judgment_attempt(
        contribution_id="c_failed", error_class="APIError", outcome="judge_failed"
    )
    alerts.raise_alert(w.store, "g_web", alerts.FAILURES_IN_ROW, {"failures": 4})
    w.propose(directive_answer([{"op": "append"}]))  # held: g_org is at level 1
    condensed = w.store.append_held_condense(
        scope_id="g_web", contribution_ids=["c_nothing"], new_context="The short version.",
        lineage=[], dropped_note_ids=["c_nothing"], old_words=900, new_words=20,
        summary_version=1, reason="900 -> 20 words (rule A)",
    )  # fmt: skip
    _seed_restorable_withdrawal(
        SimpleNamespace(db_path=w.store.db_path, summaries_dir=w.summaries.summaries_dir)
    )  # correction_withdrawal
    _report(w, "rr_1", [rule("No deploys on Fridays.")])  # review_report
    _note(w, "c_lost_rule", "Tag every build.")  # lost_rule
    w.store.record_judgment(
        contribution_id="c_lost_rule", decision="accept_as_directive", judged_by="judge",
        notes="seeded",
    )  # fmt: skip
    w.store._conn.execute(
        "INSERT INTO review_reports (id, pass_id, recipient_scope, kind, item_ids_json, reason) "
        "VALUES ('rr_lost', 'rp_1', 'g_web', 'lost_rule', '[\"c_lost_rule\"]', 'found')"
    )
    w.store.open_retirement_candidate(
        directive_id=rule("Keep the old host."), scope_id="g_org", ground="age"
    )
    w.store.append_operator_evidence(
        operator_item_id=rule("Ship weekly."), raised_from="c_nothing", reporter=_reporter(),
        content="It blocked a fix.",
    )  # fmt: skip
    w.store.insert_fleet_change_proposal(
        change_type="add_edge", payload={"from": "g_web", "to": "g_api"},
        proposer_position="g_web", owner_scope_id="g_org",
        widens_proposer_reach=True, changes_proposer_binding=False,
    )  # fmt: skip
    _retired_notice(w)  # undelivered_notice
    w.store._conn.execute("UPDATE change_events SET created_at = '2026-01-01 00:00:00'")
    now = f"{datetime.now(tz=UTC):%Y-%m-%d %H:%M:%S}"
    for n in range(3):
        _note(w, f"c_no{n}", f"Try {n}.", session="s_no", decision="decline", at=now)
    w.store._conn.commit()
    return condensed.id


@pytest.fixture
def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    w = World(tmp_path, {"g_org": 1})
    fleet_file = tmp_path / "fleet.yaml"
    raw = yaml.safe_load(fleet_file.read_text("utf-8"))
    raw["scopes"].append({"id": "g_active", "name": "Active", "stratum_id": "L1"})
    fleet_file.write_text(yaml.safe_dump(raw), encoding="utf-8")
    w.fleet = FleetConfig.load(fleet_file)
    skill = tmp_path / ".claude" / "skills" / "dev" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(SKILL, encoding="utf-8")
    _env(monkeypatch, tmp_path, fleet_file, str(tmp_path / "strata.db"), w.summaries.summaries_dir)
    held = _seed(w)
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
    yield SimpleNamespace(base=f"http://127.0.0.1:{port}", fleet_file=fleet_file, held=held)
    server.should_exit = True
    thread.join(timeout=10)
    w.close()
    get_settings.cache_clear()


def _clean(text: str) -> None:
    for broken in ("undefined", "[object Object]", "NaN", "could not be read", "Invalid Date"):
        assert broken not in text


def test_the_fleet_page_shows_the_engines_answers(served: SimpleNamespace) -> None:
    acts = httpx.get(f"{served.base}/fleet/acts").json()["acts"]
    out = _node(
        OPEN
        + """
        await page.click(page.all(".shell-nav button").find((b) => b.textContent === "Fleet"));
        await page.until(() => page.all("[data-act]").length > 0
          && page.all("[data-scope]").length > 0
          && page.all(".fleet-edit-textarea").length === 1
          && page.root.textContent.includes("Writes the code"), "the page");
        return { text: page.root.textContent, box: page.one(".fleet-edit-textarea").value,
          acts: page.all("[data-act]").length, scopes: page.all("[data-scope]").length, asked };
        """,
        base=served.base,
    )

    assert out["box"] == served.fleet_file.read_text("utf-8")
    assert (out["acts"], out["scopes"]) == (len(acts), 4) and len(acts) == 6
    for act in acts:
        assert act["summary"] in out["text"]
        assert all(event["summary"] in out["text"] for event in act["events"])
    assert "Writes the code and its tests." in out["text"]
    assert [a for a in out["asked"] if a[1] != 200] == []
    _clean(out["text"].replace(out["box"], ""))


def test_needs_you_shows_one_entry_of_every_kind(served: SimpleNamespace) -> None:
    kinds = set(re.findall(r'_item\(\s*"([a-z_]+)"', Path(attention.__file__).read_text("utf-8")))
    httpx.get(f"{served.base}/scopes")  # the server has the good file before it breaks
    served.fleet_file.write_text("scopes: [unclosed", encoding="utf-8")  # fleet_file
    items = httpx.get(f"{served.base}/attention").json()["items"]
    assert {i["kind"] for i in items} == kinds and len(kinds) == 14

    out = _node(
        OPEN
        + """
        await page.click(page.one(".shell-top .ds-needs-you"));
        await page.until(() => page.all("[data-item]").length > 0, "the list");
        const list = page.root.textContent, entries = page.all("[data-item]").length;
        await page.click(page.one(`button[data-read]`));
        await page.until(() => page.all(".ds-held-columns").length > 0, "the held view");
        return { list, entries, held: page.text(".ds-held-view"), asked };
        """,
        base=served.base,
    )

    assert out["entries"] == len(items)
    _clean(out["list"])
    _clean(out["held"])
    for words in ("The short version.", NOTE, "20 words instead of 900", "Now (900 words)"):
        assert words in out["held"]
    assert [a for a in out["asked"] if a[1] != 200] == []
