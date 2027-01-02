"""S18 items 3–10: whole-Console page fixes verified on the engine's real served output."""

from __future__ import annotations

import shutil
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
import yaml

from strata.app import create_app
from strata.console_guard import protect_console
from strata.fleet_config import FleetConfig
from strata.migrator import run_migrations
from strata.operator import operator_publish
from strata.record_store import ContributorRef, RecordStore
from strata.settings import get_settings
from strata.summary_store import Directive, ScopeSummary, SummaryStore
from tests.test_console_graph_shell import UI, _node

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

# Shared helper snippet to open the real Console against a live local Strata server.
LIVE = """
const served = globalThis.fetch;
const openAt = (hash, { size, delayStaleness } = {}) => {
  let releaseStaleness = null;
  const answer = async (path, options) => {
    if (delayStaleness && path === "/staleness") {
      await new Promise((done) => { releaseStaleness = done; });
    }
    const sent = options && {
      method: options.method, headers: options.headers, body: options.body,
    };
    const res = await served(base + path, sent);
    return { status: res.status, body: await res.json().catch(() => ({})) };
  };
  const page = require(DOM).open(UI, { answer, size });
  if (hash) {
    // Re-mount cleanly with the requested initial hash, as on a direct link or reload.
    window.location.hash = hash;
  }
  const fireHash = async (nextHash) => {
    window.location.hash = nextHash;
    for (const l of window.listeners.slice()) {
      if (l.type === "hashchange") l.run.call(window, { type: "hashchange" });
    }
    await page.wait(30);
  };
  return { page, fireHash, releaseStaleness: () => releaseStaleness && releaseStaleness() };
};
"""


@contextmanager
def _serve(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fleet_doc: dict,
    *,
    seed=None,
) -> Iterator[SimpleNamespace]:
    """Start a real FastAPI Console server over a scratch store in *tmp_path*."""
    fleet_file = tmp_path / "fleet.yaml"
    fleet_file.write_text(yaml.safe_dump(fleet_doc, sort_keys=False), encoding="utf-8")
    db_path = tmp_path / "strata.db"
    summaries_dir = tmp_path / "summaries"
    summaries_dir.mkdir(exist_ok=True)
    # Run from tmp_path so project config lookup never sees the repo checkout.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(fleet_file))
    monkeypatch.setenv("STRATA_DB_PATH", str(db_path))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(summaries_dir))
    monkeypatch.delenv("JUDGE_API_KEY", raising=False)
    monkeypatch.delenv("STRATA_JUDGE_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    get_settings.cache_clear()

    run_migrations(str(db_path))
    store = RecordStore(db_path)
    summaries = SummaryStore(summaries_dir)
    fleet = FleetConfig.load(fleet_file)
    extra = seed(fleet, store, summaries) if seed else None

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
        yield SimpleNamespace(base=f"http://127.0.0.1:{port}", extra=extra, fleet_file=fleet_file)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        store.close()
        get_settings.cache_clear()


def _big_fleet_doc() -> dict:
    """4 layers, 40 scopes (1 org + 5 div + 12 dept + 22 team) matching Task 14."""
    strata = [
        {"id": "org", "name": "Organization", "ordinal": 0},
        {"id": "div", "name": "Division", "ordinal": 1},
        {"id": "dept", "name": "Department", "ordinal": 2},
        {"id": "team", "name": "Team", "ordinal": 3},
    ]
    scopes = [
        {
            "id": "g_org",
            "name": "Harbour Corp",
            "stratum_id": "org",
            "description": "Fleet-wide port operations.",
        }
    ]
    edges = []
    for i in range(5):
        scopes.append(
            {
                "id": f"g_div_{i}",
                "name": f"Division {i}",
                "stratum_id": "div",
                "description": f"Division {i} purpose.",
                "permitted_skills": ["ops"],
                "default_skill": "ops",
            }
        )
        edges.append({"from": f"g_div_{i}", "to": "g_org", "kind": "chain"})
    for i in range(12):
        scopes.append(
            {
                "id": f"g_dept_{i}",
                "name": f"Department {i:02d}",
                "stratum_id": "dept",
                "description": f"Department {i:02d} work.",
                "permitted_skills": ["ops"],
                "default_skill": "ops",
            }
        )
        edges.append({"from": f"g_dept_{i}", "to": f"g_div_{i % 5}", "kind": "chain"})
    for i in range(22):
        scopes.append(
            {
                "id": f"g_team_{i}",
                "name": f"Team {i:02d}",
                "stratum_id": "team",
                "description": f"Team {i:02d} shift.",
                "permitted_skills": ["ops", "qa"] if i == 0 else ["ops"],
                "default_skill": "qa" if i == 0 else "ops",
            }
        )
        edges.append({"from": f"g_team_{i}", "to": f"g_dept_{i % 12}", "kind": "chain"})
    return {"strata": strata, "scopes": scopes, "edges": edges}


def _empty_fleet_doc() -> dict:
    return {
        "strata": [{"id": "root", "name": "Project", "ordinal": 0}],
        "scopes": [{"id": "g_root", "name": "Root", "stratum_id": "root"}],
        "edges": [],
    }


def _direct_load(base: str, initial_hash: str, script: str, *, size: dict | None = None):
    """Open the Console with *initial_hash* set before mounting a fresh App."""
    harness = f"""
const served = globalThis.fetch;
const answer = async (p, options) => {{
  const sent = options && {{
    method: options.method, headers: options.headers, body: options.body,
  }};
  const res = await served(base + p, sent);
  return {{ status: res.status, body: await res.json().catch(() => ({{}})) }};
}};
const page = require(DOM).open(UI, {{ answer, size: size || undefined }});
await page.until(() => page.all(".shell-top").length > 0, "first mount");
window.location.hash = initialHash;
const freshRoot = document.createElement("div");
freshRoot.setAttribute("id", "root");
page.root.removeAttribute("id");
page.root.childNodes = [];
page.root.appendChild(freshRoot);
ReactDOM.createRoot(freshRoot).render(
  React.createElement(ErrorBoundary, null, React.createElement(App, null))
);
{script}
"""
    return _node(harness, base=base, initialHash=initial_hash, size=size)


# ── Item 3 (M4): Dialogs with many scopes ─────────────────────────────────────────────────────────


def test_item3_add_scope_uses_engine_dry_run_and_searchable_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Add a scope probes POST /fleet/dry-run for the chosen layer and uses a searchable list >8."""
    with _serve(tmp_path, monkeypatch, _big_fleet_doc()) as srv:
        out = _node(
            LIVE
            + """
            const { page } = openAt("");
            await page.until(() => page.all(".shell-nav button").length > 0, "nav");
            await page.click(page.all(".shell-nav button").find((b) => b.textContent === "Fleet"));
            await page.until(() => page.all('button[data-form="add"]').length === 1, "add btn");
            await page.click(page.one('button[data-form="add"]'));
            const beforeLayer = page.text('dialog [data-field="parent_id"]');

            // Pick Team -> Nothing + 12 Departments = 13 choices (>8 -> searchable list)
            await page.click(page.all('dialog [data-field="stratum_id"] button')
              .find((b) => b.textContent === "Team"));
            await page.until(
              () => page.all('dialog [data-field="parent_id"] .ds-pick-list button').length === 13,
              "13 valid Team parents",
            );
            const teamParents = page.all('dialog [data-field="parent_id"] .ds-pick-list button')
              .map((b) => b.textContent);
            await page.set(page.one('dialog [data-field="parent_id"] input[type="search"]'), "07");
            const filtered = page.all('dialog [data-field="parent_id"] .ds-pick-list button')
              .map((b) => b.textContent);

            // Switch to Organization -> ONLY Nothing (1 choice, chips not pick-list)
            await page.click(page.all('dialog [data-field="stratum_id"] button')
              .find((b) => b.textContent === "Organization"));
            await page.until(
              () => page.all('dialog [data-field="parent_id"] .ds-chips button').length === 1,
              "1 valid Org parent",
            );
            const orgParents = page.all('dialog [data-field="parent_id"] .ds-chips button')
              .map((b) => b.textContent);
            return { beforeLayer, teamParents, filtered, orgParents };
            """,
            base=srv.base,
        )

    assert "Pick a layer first." in out["beforeLayer"]
    assert out["teamParents"] == ["Nothing", *(f"Department {i:02d}" for i in range(12))]
    assert out["filtered"] == ["Department 07"]
    assert out["orgParents"] == ["Nothing"]


def test_item3_read_another_uses_searchable_list_above_8(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read another with >8 target scopes uses a searchable list and filters cleanly."""
    with _serve(tmp_path, monkeypatch, _big_fleet_doc()) as srv:
        out = _node(
            LIVE
            + """
            const { page } = openAt("");
            await page.until(() => page.all(".shell-nav button").length > 0, "nav");
            await page.click(page.all(".shell-nav button").find((b) => b.textContent === "Fleet"));
            await page.until(() => page.all('[data-scope="g_team_0"]').length === 1, "team row");
            await page.click(page.one('[data-scope="g_team_0"] button[data-menu]'));
            await page.click(page.one('[data-scope="g_team_0"] button[data-form="connect"]'));
            const total = page.all('dialog [data-field="to"] .ds-pick-list button').length;
            await page.set(page.one('dialog [data-field="to"] input[type="search"]'), "Division 3");
            const found = page.all('dialog [data-field="to"] .ds-pick-list button')
              .map((b) => b.textContent);
            const hasStickyLayout = page.all("dialog.ds-fleet-dialog .ds-dialog-body").length === 1
              && page.all("dialog.ds-fleet-dialog .ds-dialog-actions").length === 1;
            return { total, found, hasStickyLayout };
            """,
            base=srv.base,
        )

    assert out["total"] == 39
    assert out["found"] == ["Division 3"]
    assert out["hasStickyLayout"] is True


# ── Item 4 (S1): Hash-only router (all 5 required cases from 15b) ────────────────────────────────


def test_item4_direct_hash_opens_scope_panel_and_reload_keeps_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fresh load at #graph/<id> opens that scope panel; fresh load at #history keeps History."""
    with _serve(tmp_path, monkeypatch, _big_fleet_doc()) as srv:
        panel = _direct_load(
            srv.base,
            "#graph/g_dept_0",
            """
            await page.until(() => page.all(".ds-panel .ds-title").length === 1, "scope panel");
            return {
              title: page.text(".ds-panel .ds-title"),
              hash: window.location.hash,
              errors: page.errors,
            };
            """,
        )
        reloaded = _direct_load(
            srv.base,
            "#history",
            """
            await page.until(() => page.all(".history-page").length === 1, "history page");
            return {
              current: page.one('.shell-nav button[aria-current="page"]').textContent,
              hash: window.location.hash,
              errors: page.errors,
            };
            """,
        )

    assert panel == {"title": "Department 00", "hash": "#graph/g_dept_0", "errors": []}
    assert reloaded == {"current": "History", "hash": "#history", "errors": []}


def test_item4_back_returns_to_previous_page_and_open_scope_panel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Back returns from Fleet -> open scope panel on Graph -> closed panel on Graph."""
    with _serve(tmp_path, monkeypatch, _big_fleet_doc()) as srv:
        out = _node(
            LIVE
            + """
            const { page, fireHash } = openAt("");
            await page.until(() => page.all('[data-scope="g_div_0"]').length === 1, "graph");
            await page.click(page.one('[data-scope="g_div_0"]'));
            await page.until(() => page.all(".ds-panel .ds-title").length === 1, "panel open");
            const hashOnScope = window.location.hash;

            await page.click(page.all(".shell-nav button").find((b) => b.textContent === "Fleet"));
            await page.until(() => page.all('button[data-form="add"]').length === 1, "fleet");
            const hashOnFleet = window.location.hash;

            // Back to scope panel on Graph
            await fireHash(hashOnScope);
            await page.until(() => page.all(".ds-panel .ds-title").length === 1, "panel restored");
            const restoredTitle = page.text(".ds-panel .ds-title");

            // Back to plain Graph (closes panel)
            await fireHash("#graph");
            await page.until(() => page.all(".ds-panel").length === 0, "panel closed");
            return {
              hashOnScope, hashOnFleet, restoredTitle,
              panelCount: page.all(".ds-panel").length,
            };
            """,
            base=srv.base,
        )

    assert out == {
        "hashOnScope": "#graph/g_div_0",
        "hashOnFleet": "#fleet",
        "restoredTitle": "Division 0",
        "panelCount": 0,
    }


def test_item4_back_while_dialog_open_closes_dialog_and_stays_on_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Back while a dialog is open closes the dialog and stays on the current page."""
    with _serve(tmp_path, monkeypatch, _big_fleet_doc()) as srv:
        out = _node(
            LIVE
            + """
            const { page, fireHash } = openAt("");
            await page.until(() => page.all(".shell-nav button").length > 0, "nav");
            await page.click(page.all(".shell-nav button").find((b) => b.textContent === "Fleet"));
            await page.until(() => page.all('button[data-form="add"]').length === 1, "fleet");
            await page.click(page.one('button[data-form="add"]'));
            await page.until(
              () => page.all("dialog").length === 1 && page.one("dialog").open,
              "dialog open",
            );

            // Browser Back attempts to return to #graph while dialog is open.
            await fireHash("#graph");
            return {
              dialogs: page.all("dialog").length,
              current: page.one('.shell-nav button[aria-current="page"]').textContent,
              hash: window.location.hash,
            };
            """,
            base=srv.base,
        )

    assert out == {"dialogs": 0, "current": "Fleet", "hash": "#fleet"}


def test_item4_back_with_unsaved_fleet_edits_asks_first_and_cancel_keeps_edits_and_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Back with unsaved fleet edits calls confirm(); Cancel keeps the edits and #fleet."""
    with _serve(tmp_path, monkeypatch, _big_fleet_doc()) as srv:
        out = _node(
            LIVE
            + """
            const { page, fireHash } = openAt("");
            await page.until(() => page.all(".shell-nav button").length > 0, "nav");
            await page.click(page.all(".shell-nav button").find((b) => b.textContent === "Fleet"));
            await page.until(() => page.all(".fleet-edit-textarea").length === 1, "textarea");
            await page.set(page.one(".fleet-edit-textarea"), "strata: []\\n# unsaved edit");

            let asked = 0;
            window.confirm = () => { asked += 1; return false; };
            await fireHash("#graph");
            const afterCancel = {
              asked,
              hash: window.location.hash,
              page: page.one('.shell-nav button[aria-current="page"]').textContent,
              text: page.one(".fleet-edit-textarea").value,
            };

            window.confirm = () => { asked += 1; return true; };
            await fireHash("#graph");
            await page.until(() => page.all(".graph-card").length === 1, "left fleet");
            return { afterCancel, askedAfterOk: asked, finalHash: window.location.hash };
            """,
            base=srv.base,
        )

    assert out["afterCancel"] == {
        "asked": 1,
        "hash": "#fleet",
        "page": "Fleet",
        "text": "strata: []\n# unsaved edit",
    }
    assert out["askedAfterOk"] == 2
    assert out["finalHash"] == "#graph"


def test_item4_missing_scope_hash_shows_plain_sentence_and_graph_without_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Opening #graph/missing shows a plain sentence and the graph, with no crash or empty panel."""
    with _serve(tmp_path, monkeypatch, _big_fleet_doc()) as srv:
        out = _direct_load(
            srv.base,
            "#graph/no_such_scope",
            """
            await page.until(() => page.all(".graph-node").length > 0, "graph rendered");
            return {
              alert: page.text('[role="alert"]'),
              nodes: page.all(".graph-node").length,
              panels: page.all(".ds-panel").length,
              errors: page.errors,
            };
            """,
        )

    assert "Scope not found" in out["alert"] and "no_such_scope" in out["alert"]
    assert out["nodes"] == 40
    assert out["panels"] == 0
    assert out["errors"] == []


# ── Item 5 (S2): Internal words removed ──────────────────────────────────────────────────────────


def test_item5_no_internal_words_on_real_engine_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No '· act' in Retired, no scope IDs in fleet-change Needs you, no 'op_' IDs in sentences."""

    def seed(fleet: FleetConfig, store: RecordStore, summaries: SummaryStore) -> None:
        # 1. Retired directive with cause="act"
        summaries.write(
            "g_org",
            ScopeSummary(
                scope_id="g_org",
                directives=[
                    Directive(
                        id="c_keep",
                        subject="Keep",
                        content="Keep docks clear.",
                        source_scope_id="g_org",
                        created_at="2026-12-20T10:00:00Z",
                    )
                ],
                context="",
                version=2,
                updated_at="2026-12-20T10:00:00Z",
            ),
        )
        store.append_retirement(
            scope_id="g_org",
            directive_id="c_old",
            retired_by="scope-manager",
            kind="currency",
            notice="Old crane replaced.",
            cause="act",
        )
        # 2. Fleet change proposal naming g_team_0 and g_dept_1
        store.insert_fleet_change_proposal(
            change_type="add_edge",
            payload={"from": "g_team_0", "to": "g_dept_1"},
            proposer_position="g_team_0",
            owner_scope_id="g_org",
            widens_proposer_reach=True,
            changes_proposer_binding=False,
        )
        # 3. Operator directive at g_org (creates an op_ change event waiting for g_team_0's judge)
        operator_publish(
            "g_org",
            "Always log mooring checks.",
            record_store=store,
            summaries_dir=summaries.summaries_dir,
            fleet=fleet,
        )

    with _serve(tmp_path, monkeypatch, _big_fleet_doc(), seed=seed) as srv:
        out = _node(
            LIVE
            + """
            const { page } = openAt("");
            // Check Retired on g_org (no "· act")
            await page.until(() => page.all('[data-scope="g_org"]').length === 1, "g_org");
            await page.click(page.one('[data-scope="g_org"]'));
            await page.until(() => page.root.textContent.includes("Old crane replaced"), "retired");
            const holdsText = page.text(".scope-panel");

            // Check Agents see on g_team_0 (no "op_" id in waiting notice)
            await page.click(page.one('[data-scope="g_team_0"]'));
            await page.until(() => page.text(".ds-panel .ds-title") === "Team 00", "team panel");
            await page.click(page.all('[role="tab"]').find((b) => b.textContent === "Agents see"));
            await page.until(
              () => page.text(".scope-panel").includes("Always log mooring checks"),
              "sees",
            );
            const seesText = page.text(".scope-panel");

            // Check Needs you fleet_change (names instead of g_team_0 / g_dept_1)
            await page.click(page.one(".ds-needs-you"));
            await page.until(
              () => page.all('[data-item="fleet_change"]').length === 1,
              "fleet_change",
            );
            const fleetChangeText = page.text('[data-item="fleet_change"]');

            return { holdsText, seesText, fleetChangeText };
            """,
            base=srv.base,
        )

    assert "Old crane replaced." in out["holdsText"]
    assert "· act" not in out["holdsText"]
    assert "op_" not in out["seesText"]
    assert "Team 00" in out["fleetChangeText"] and "Department 01" in out["fleetChangeText"]
    assert "g_team_0" not in out["fleetChangeText"] and "g_dept_1" not in out["fleetChangeText"]


# ── Item 6 (S3): New project guidance and alignment ──────────────────────────────────────────────


def test_item6_new_project_guidance_and_alignment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Empty project guides the user on Graph, Needs you, and History without 'Not on record'."""
    with _serve(tmp_path, monkeypatch, _empty_fleet_doc()) as srv:
        out = _node(
            LIVE
            + """
            const { page } = openAt("");
            await page.until(() => page.all(".graph-intro").length === 1, "graph intro");
            const graphIntro = page.text(".graph-intro");

            await page.click(page.one(".ds-needs-you"));
            await page.until(
              () => page.all(".ds-needs-page .ds-empty").length === 1,
              "needs empty",
            );
            const needsEmpty = page.text(".ds-needs-page .ds-empty");

            const histBtn = page.all(".shell-nav button").find((b) => b.textContent === "History");
            await page.click(histBtn);
            await page.until(() => page.all(".history-life").length === 1
              && !page.text(".history-life").includes("Loading"), "history loaded");
            const historyLife = page.text(".history-life");
            return { graphIntro, needsEmpty, historyLife };
            """,
            base=srv.base,
        )

    assert "no scope holds any memory yet" in out["graphIntro"].lower()
    assert "usual state" in out["needsEmpty"].lower()
    assert "Not on record" not in out["historyLife"]
    assert "no recorded memory yet" in out["historyLife"].lower()
    css = (UI / "atlas.css").read_text("utf-8")
    assert ".ds-needs-page { max-width: 960px; width: 100%;" in css


# ── Item 7 (S4): Graph List 'Loading…' and 'Needs you' column ────────────────────────────────────


def test_item7_list_shows_loading_and_needs_you_column(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """List shows 'Loading…' while /staleness is in flight, and shows per-scope Needs you counts."""

    def seed(_fleet: FleetConfig, store: RecordStore, _summaries: SummaryStore) -> None:
        for i in range(2):
            c = store.append_contribution(
                scope_id="g_dept_0",
                content=f"Failed note {i}.",
                contributor=ContributorRef(
                    scope_id="g_dept_0", session_id="s1", skill="ops", ts="2026-12-25T10:00:00Z"
                ),
                proposed_classification="context",
                subject=None,
                supersedes=None,
            )
            store.record_judgment_attempt(
                contribution_id=c.id, error_class="APIError", outcome="judge_failed"
            )

    with _serve(tmp_path, monkeypatch, _big_fleet_doc(), seed=seed) as srv:
        out = _node(
            LIVE
            + """
            const { page, releaseStaleness } = openAt("", { delayStaleness: true });
            await page.until(() => page.all(".graph-bar").length === 1, "graph bar");
            await page.until(() => page.text(".ds-needs-you").includes("2"), "attention loaded");
            await page.click(page.button("List"));
            await page.until(() => page.all("tbody tr").length === 40, "list rows");
            const headers = page.all("th").map((h) => h.textContent);
            const deptRowBefore = page.all("tbody tr")
              .find((r) => r.textContent.includes("Department 00"))
              .querySelectorAll("td").map((d) => d.textContent.trim());
            const orgRowBefore = page.all("tbody tr")
              .find((r) => r.textContent.includes("Harbour Corp"))
              .querySelectorAll("td").map((d) => d.textContent.trim());

            releaseStaleness();
            await page.until(() => !page.text("tbody").includes("Loading…"), "staleness loaded");
            const deptRowAfter = page.all("tbody tr")
              .find((r) => r.textContent.includes("Department 00"))
              .querySelectorAll("td").map((d) => d.textContent.trim());
            return { headers, deptRowBefore, orgRowBefore, deptRowAfter };
            """,
            base=srv.base,
        )

    assert out["headers"] == [
        "Scope",
        "Layer",
        "Automation mode",
        "From",
        "Directives",
        "Notes",
        "Last learned",
        "Needs you",
    ]
    assert out["deptRowBefore"][6] == "Loading…"
    assert out["deptRowBefore"][7] == "2"
    assert out["orgRowBefore"][7] == ""
    assert out["deptRowAfter"][6] == "never"


# ── Item 8 (S5): 40-scope Graph scroll cue + 'Add a scope' button ────────────────────────────────


def test_item8_graph_scroll_cue_and_add_scope_button(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tall 40-scope graph shows a scroll cue, and 'Add a scope' opens Fleet's Add dialog."""
    with _serve(tmp_path, monkeypatch, _big_fleet_doc()) as srv:
        out = _node(
            LIVE
            + """
            const { page } = openAt("", { size: { width: 1398, height: 480 } });
            await page.until(() => page.all(".graph-more").length === 1, "scroll cue");
            const cue = page.text(".graph-more");
            await page.click(page.button("Add a scope"));
            await page.until(() => page.all("dialog .ds-title").length === 1, "add dialog");
            return {
              cue,
              dialogTitle: page.text("dialog .ds-title"),
              currentPage: page.one('.shell-nav button[aria-current="page"]').textContent,
            };
            """,
            base=srv.base,
        )

    assert "More scopes below" in out["cue"] and "4 layers" in out["cue"]
    assert out["dialogTitle"] == "Add a scope"
    assert out["currentPage"] == "Fleet"


# ── Item 9 (S6): Held condense explains why Approve needs a judge key ────────────────────────────


def test_item9_held_condense_title_and_both_buttons_disabled_without_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Held condense uses a plain title (scope name, word counts, no raw IDs), and without a judge
    key both Approve and Reject are disabled with a sentence explaining why both need the judge."""

    def seed(_fleet: FleetConfig, store: RecordStore, _summaries: SummaryStore) -> str:
        c = store.append_contribution(
            scope_id="g_dept_0",
            content="Waiting note.",
            contributor=ContributorRef(
                scope_id="g_dept_0", session_id="s1", skill="ops", ts="2026-12-25T10:00:00Z"
            ),
            proposed_classification="context",
            subject=None,
            supersedes=None,
        )
        store.append_held_condense(
            scope_id="g_dept_0",
            contribution_ids=[c.id],
            new_context="Short context.",
            lineage=[],
            dropped_note_ids=[c.id],
            old_words=820,
            new_words=45,
            summary_version=1,
            reason="820 -> 45 words (held by context-loss rule)",
        )
        return c.id

    with _serve(tmp_path, monkeypatch, _big_fleet_doc(), seed=seed) as srv:
        out = _node(
            LIVE
            + """
            const { page } = openAt("");
            await page.until(() => page.all(".ds-needs-you").length === 1, "badge");
            await page.click(page.one(".ds-needs-you"));
            await page.until(() => page.all('[data-item="held"]').length === 1
              && page.text('[data-item="held"]').includes("judge API key"), "condense reason");
            const title = page.text('[data-item="held"] b');
            const listText = page.text('[data-item="held"]');
            const approveDisabled = page.one('[data-item="held"] button[data-run="held_approve"]')
              .hasAttribute("disabled");
            const rejectDisabled = page.one('[data-item="held"] button[data-run="held_reject"]')
              .hasAttribute("disabled");
            await page.click(page.one('[data-item="held"] button[data-read]'));
            await page.until(() => page.all("dialog.ds-held-view").length === 1
              && page.text("dialog.ds-held-view").includes("judge API key"), "modal reason");
            const modalText = page.text("dialog.ds-held-view");
            const modalApproveDisabled = page.one(
              'dialog.ds-held-view button[data-run="held_approve"]'
            ).hasAttribute("disabled");
            const modalRejectDisabled = page.one(
              'dialog.ds-held-view button[data-run="held_reject"]'
            ).hasAttribute("disabled");
            return {
              title,
              listText,
              approveDisabled,
              rejectDisabled,
              modalText,
              modalApproveDisabled,
              modalRejectDisabled,
            };
            """,
            base=srv.base,
        )

    assert (
        out["title"] == "A shorter version of Department 00's context is held for review: "
        "45 words instead of 820."
    )
    assert "g_dept_0" not in out["title"]
    assert srv.extra not in out["title"]
    assert out["approveDisabled"] is True
    assert out["rejectDisabled"] is True
    assert out["modalApproveDisabled"] is True
    assert out["modalRejectDisabled"] is True
    for text in (out["listText"], out["modalText"]):
        assert "judges the waiting notes" in text
        assert "rejecting it condenses and judges them again" in text
        assert "environment or .env" in text


# ── Item 10 (L2): Four specific polish items ─────────────────────────────────────────────────────


def test_item10_four_polish_items_on_real_engine_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Commas in FilterChips, description once in About, no '1 token (0%)' for empty layer,
    and Fleet skills don't repeat default_in scopes under permitted in."""

    def seed(_fleet: FleetConfig, _store: RecordStore, summaries: SummaryStore) -> None:
        # g_org has a directive; g_div_0 has NO directives (empty inherited layer for g_dept_0).
        summaries.write(
            "g_org",
            ScopeSummary(
                scope_id="g_org",
                directives=[
                    Directive(
                        id="c_org_1",
                        subject="Safety",
                        content="Wear vests.",
                        source_scope_id="g_org",
                        created_at="2026-12-20T10:00:00Z",
                    )
                ],
                context="Org notes.",
                version=1,
                updated_at="2026-12-20T10:00:00Z",
            ),
        )
        summaries.write(
            "g_div_0",
            ScopeSummary(
                scope_id="g_div_0",
                directives=[],
                context="",
                version=1,
                updated_at="2026-12-20T10:00:00Z",
            ),
        )
        summaries.write(
            "g_dept_0",
            ScopeSummary(
                scope_id="g_dept_0",
                directives=[
                    Directive(
                        id="c_d0_1",
                        subject="Gate",
                        content="Lock gate at 22:00.",
                        source_scope_id="g_dept_0",
                        created_at="2026-12-20T10:00:00Z",
                    )
                ],
                context="Dept 0 context.",
                version=1,
                updated_at="2026-12-20T10:00:00Z",
            ),
        )

    with _serve(tmp_path, monkeypatch, _big_fleet_doc(), seed=seed) as srv:
        out = _node(
            LIVE
            + """
            const { page } = openAt("");
            // 1. FilterChips thousands separator
            const slot = document.createElement("div");
            document.body.appendChild(slot);
            ReactDOM.createRoot(slot).render(React.createElement(DS.FilterChips, {
              items: [{ id: "all", label: "All", count: 8473 }],
              active: "all",
            }));
            await page.until(() => slot.textContent !== "", "chip rendered");
            const chipText = slot.textContent;

            // 2. Description once in About + 3. No "about 1 token (0%)" on empty inherited layer
            await page.until(() => page.all('[data-scope="g_dept_0"]').length === 1, "g_dept_0");
            await page.click(page.one('[data-scope="g_dept_0"]'));
            await page.until(
              () => page.text(".ds-panel .ds-title") === "Department 00",
              "dept panel",
            );
            await page.click(page.all('[role="tab"]').find((b) => b.textContent === "About"));
            await page.until(() => page.text(".scope-panel").includes("Description"), "about tab");
            const aboutText = page.text(".scope-panel");

            await page.click(page.all('[role="tab"]').find((b) => b.textContent === "Agents see"));
            await page.until(() => page.text(".scope-panel").includes("Division 0"), "sees tab");
            const seesText = page.text(".scope-panel");

            // 4. Fleet skills don't list the same default_in scopes twice
            await page.click(page.all(".shell-nav button").find((b) => b.textContent === "Fleet"));
            await page.until(() => page.all('[data-skill="ops"]').length === 1, "skills loaded");
            const opsText = page.text('[data-skill="ops"]');
            const qaText = page.text('[data-skill="qa"]');
            return { chipText, aboutText, seesText, opsText, qaText };
            """,
            base=srv.base,
        )

    assert "8,473" in out["chipText"] and "8473" not in out["chipText"]
    assert out["aboutText"].count("Department 00 work.") == 1
    assert "binds · no directives" in out["seesText"]
    assert "about 1 token" not in out["seesText"]
    # ops is default in 38 scopes and also permitted (not default) ONLY in Team 00
    assert out["opsText"].count("Department 00") == 1
    assert "also permitted in Team 00" in out["opsText"]
    # qa is default AND permitted ONLY in Team 00 -> Team 00 listed once, no "permitted in"
    assert out["qaText"].count("Team 00") == 1
    assert "permitted in" not in out["qaText"]
