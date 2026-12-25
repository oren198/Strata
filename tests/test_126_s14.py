"""S14: what the removed pages showed is still shown, fed the engine's own answers."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from strata import attention
from strata.app import create_app
from strata.console_guard import protect_console
from strata.fleet_changes import Actor, approve, flag_phrases, parse_change, propose
from strata.fleet_config import FleetConfig
from strata.forgetting import retire_directive
from strata.operator import operator_publish
from strata.record_store import ContributorRef
from strata.settings import get_settings
from strata.summary_store import EndCondition
from tests.test_126_s8_actions import _env
from tests.test_console_graph_shell import _node
from tests.test_console_scope_panel import OPEN
from tests.test_console_scope_panel import _node as _panel
from tests.v121_126_support import World
from tests.v124_s7_support import put_rules, rule

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

URL = "http://127.0.0.1:8000"


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    w = World(tmp_path)
    _env(monkeypatch, tmp_path, tmp_path / "fleet.yaml", str(tmp_path / "strata.db"),
         str(tmp_path / "summaries"))  # fmt: skip
    yield w
    w.close()
    get_settings.cache_clear()


@pytest.mark.parametrize(("ground", "prompts"), [("age", True), ("date_near", False)])
def test_needs_you_says_when_a_candidate_only_prompts_the_question(
    world: World, ground: str, prompts: bool
) -> None:
    item_id = operator_publish(
        "g_org", "Keep the old host.", record_store=world.store,
        summaries_dir=world.summaries.summaries_dir, fleet=world.fleet,
    ).id  # fmt: skip
    world.store.open_retirement_candidate(directive_id=item_id, scope_id="g_org", ground=ground)

    items = attention.attention_report(world.store, world.summaries, world.fleet, config_path=None)[
        "items"
    ]

    (item,) = [i for i in items if i["kind"] == "operator_candidate"]
    assert ("prompts the question only" in item["why"]) is prompts
    assert item["actions"][1]["days"] == 30 and "--days 30" in item["actions"][1]["cli"]


@pytest.mark.parametrize(("days", "taken"), [(365, True), (366, False)])
def test_putting_a_candidate_off_stops_at_365_days_here_too(
    world: World, days: int, taken: bool
) -> None:
    item_id = operator_publish(
        "g_org", "Keep the old host.", record_store=world.store,
        summaries_dir=world.summaries.summaries_dir, fleet=world.fleet,
    ).id  # fmt: skip
    world.store.open_retirement_candidate(directive_id=item_id, scope_id="g_org", ground="age")
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        (item,) = [
            i for i in http.get("/attention").json()["items"] if i["kind"] == "operator_candidate"
        ]
        answer = http.post(
            "/attention/act",
            json={"fingerprint": item["fingerprint"], "action": "snooze_candidate",
                  "reason": "Still right.", "days": days},
        )  # fmt: skip
        left = [
            i for i in http.get("/attention").json()["items"] if i["kind"] == "operator_candidate"
        ]

    assert (answer.status_code == 200) is taken and (left == []) is taken
    if not taken:
        assert "from 1 to 365" in answer.text


def test_a_scope_called_operator_is_not_shown_as_you_in_applied_changes(world: World) -> None:
    fleet_file = world.tmp_path / "fleet.yaml"
    raw = yaml.safe_load(fleet_file.read_text("utf-8"))
    raw["scopes"].append({"id": "operator", "name": "Operator desk", "stratum_id": "L1"})
    fleet_file.write_text(yaml.safe_dump(raw), encoding="utf-8")
    fleet = FleetConfig.load(fleet_file)
    change = parse_change("describe", {"scope_id": "operator", "description": "The desk."})
    proposed = propose(fleet, world.store, change, proposer=Actor("operator"))
    if proposed.proposal_id:
        approve(fleet, world.store, proposed.proposal_id, approver=Actor(None))
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        answers = {
            path: http.get(path).json()
            for path in ("/scopes", "/skills", "/fleet", "/fleet/acts", "/attention")
        }
    text = _node(
        """
        const answer = async (path) =>
          answers[path] ? { status: 200, body: answers[path] } : { status: 404, body: {} };
        const page = require(DOM).open(UI, { answer });
        const link = () => page.all(".shell-nav button").find((b) => b.textContent === "Fleet");
        await page.until(() => link(), "the link");
        await page.click(link());
        await page.until(() => page.all("[data-act]").length === 1, "the applied change");
        return page.text("[data-act]");
        """,
        answers=answers,
    )

    assert "proposed by scope:operator, applied by operator" in text


@pytest.mark.parametrize(("widens", "binds"), [(True, True), (False, False)])
def test_needs_you_shows_who_decides_a_proposal_and_its_warnings(
    world: World, widens: bool, binds: bool
) -> None:
    world.store.insert_fleet_change_proposal(
        change_type="add_edge", payload={"from": "g_web", "to": "g_api"},
        proposer_position="g_web", owner_scope_id="g_org",
        widens_proposer_reach=widens, changes_proposer_binding=binds,
    )  # fmt: skip
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        answers = {path: http.get(path).json() for path in ("/scopes", "/attention")}
    text = _node(
        """
        const answer = async (path) =>
          answers[path] ? { status: 200, body: answers[path] } : { status: 404, body: {} };
        const page = require(DOM).open(UI, { answer });
        await page.until(() => page.all(".shell-top .ds-needs-you").length > 0, "the top bar");
        await page.click(page.one(".shell-top .ds-needs-you"));
        await page.until(() => page.all("[data-item]").length === 1, "the list");
        return page.text("[data-item]");
        """,
        answers=answers,
    )
    (item,) = answers["/attention"]["items"]
    flags = flag_phrases(widens=widens, binds=binds)

    assert "waits for Org to decide" in text and len(flags) == (2 if widens else 0)
    assert all(f"Warning: {flag}." in text for flag in flags)
    assert ("Warning:" in text) is widens
    assert item["why"] in attention.format_attention(
        attention.attention_report(world.store, world.summaries, world.fleet, config_path=None)
    )


def test_the_scope_panel_shows_an_end_date_and_a_retraction_above(world: World) -> None:
    ends = EndCondition(kind="date", until="2999-03-31")
    put_rules(world, "g_web", [rule("r_web", "Ship on Mondays.", "g_web", end_condition=ends)])
    put_rules(world, "g_org", [rule("c_keep", "Keep the old host.", "g_org")])
    retire_directive(
        "g_org", "c_keep", "correction", "The host is gone.",
        ContributorRef("g_org", "lead", "s_1", "2026-12-25T00:00:00Z"),
        fleet=world.fleet, record_store=world.store, summary_store=world.summaries,
    )  # fmt: skip
    script = (
        OPEN.replace("=== 4", "=== 3")
        + """
        await open("g_web");
        const holds = panel();
        await tab("Agents see");
        return { holds, sees: panel(), urls: page.asked };"""
    )
    with TestClient(protect_console(create_app()), base_url=URL) as http:
        real = {path: http.get(path).json() for path in ("/scopes", "/scopes/g_web/perspective")}
        for _ in range(6):
            out = _panel(script, answers=real)
            urls = {url.replace("http://127.0.0.1:8000", "") for url in out["urls"]}
            missing = {url for url in urls if url.startswith("/")} - set(real)
            if not missing:
                break
            for path in missing:
                real[path] = http.get(path).json()

    assert "Ends on 2999-03-31" in out["holds"]
    assert "retracted: The host is gone." in out["sees"]


def test_a_life_bar_has_no_notch_and_an_unexplained_end_is_amber(world: World) -> None:
    rows = [{"id": "a", "name": "Rule", "start": "2026-10-01T00:00", "end": "2026-12-01",
             "fault": True, "cause": "Left memory; no act records why"}]  # fmt: skip
    out = _node(
        """
        const page = require(DOM).open(UI, { answer: async () => ({ status: 404, body: {} }) });
        const host = document.createElement("div");
        document.body.appendChild(host);
        ReactDOM.createRoot(host).render(React.createElement(DS.LifeTimeline, {
          rows: [{ id: "s", name: "Scope", start: "2026-10-01T00:00", open: true, children: rows }],
          from: "2026-10-01T00:00", to: "2026-12-25T00:00" }));
        await page.wait(50);
        const kid = host.querySelectorAll(".ds-life-row")[2];
        const rx = kid.querySelectorAll("rect").map((r) => r.getAttribute("rx"));
        return { corners: [...new Set(rx)],
          warn: kid.querySelectorAll(".ds-tone-warn").length,
          bad: kid.querySelectorAll(".ds-tone-bad").length };
        """,
        rows=rows,
    )

    assert len(out["corners"]) == 1 and (out["warn"], out["bad"]) == (1, 0)
