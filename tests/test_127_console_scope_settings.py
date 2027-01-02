# ruff: noqa: E501  (the JavaScript harness lines are strings)
"""C2 (#318) + C3 Console scope settings tests.

Covers Done-when rows 1-6 (including the frozen C3 shape for directive_warn_words,
directive_alert_words, candidate_age_days, and candidate_disuse_days) using the real
Console UI over tests/console_dom.js and real FastAPI GET /scopes + POST /fleet/apply.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

import strata
from strata.app import create_app
from strata.settings import Settings, get_settings
from tests.test_console_graph_shell import _node

UI = Path(strata.__file__).resolve().parent / "_ui"
TESTS = Path(__file__).resolve().parent

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def _fixture_fleet(
    *, with_exceptions: bool = True, read_only: bool = False, token_required: bool = False
) -> dict[str, Any]:
    """Invented fleet matching the frozen GET /scopes shape (C1 + C3)."""
    fleet_mode = "manual"
    scopes = [
        {
            "id": "g_company",
            "name": "Harbour Freight",
            "stratum_id": "top",
            "description": "Company-wide rules.",
            "human_review": 0,
            "effective_settings": {
                "automation": {"value": fleet_mode, "source": "fleet"},
                "summary_max_words": {"value": 800, "source": "fleet"},
                "directive_warn_words": {"value": 600, "source": "fleet"},
                "directive_alert_words": {"value": 1200, "source": "fleet"},
                "candidate_age_days": {"value": 90, "source": "default"},
                "candidate_disuse_days": {"value": 60, "source": "default"},
            },
            "counts": {
                "own_directives": 1,
                "inherited_directives": {"total": 0, "operator": 0, "parent": 0},
                "context_words": 40,
                "last_learned": "2026-12-20T08:00:00Z",
                "read": {"sessions": 5, "window_days": 30},
            },
        },
        {
            "id": "g_dock",
            "name": "Dock",
            "stratum_id": "teams",
            "description": "Loading bay rules.",
            "human_review": 0,
            "effective_settings": {
                "automation": {
                    "value": "auto" if with_exceptions else fleet_mode,
                    "source": "scope" if with_exceptions else "fleet",
                },
                "summary_max_words": {"value": 400, "source": "scope"},
                "directive_warn_words": {"value": 500, "source": "scope"},
                "directive_alert_words": {"value": 1200, "source": "fleet"},
                "candidate_age_days": {"value": 90, "source": "default"},
                "candidate_disuse_days": {"value": 60, "source": "default"},
            },
            "counts": {
                "own_directives": 2,
                "inherited_directives": {"total": 1, "operator": 0, "parent": 1},
                "context_words": 120,
                "last_learned": "2026-12-24T09:00:00Z",
                "read": {"sessions": 12, "window_days": 30},
            },
        },
        {
            "id": "g_gate",
            "name": "Gate",
            "stratum_id": "teams",
            "description": "Gate access.",
            "human_review": 1,
            "effective_settings": {
                "automation": {"value": "manual", "source": "human_review"},
                "summary_max_words": {"value": 800, "source": "default"},
                "directive_warn_words": {"value": 600, "source": "fleet"},
                "directive_alert_words": {"value": 1200, "source": "fleet"},
                "candidate_age_days": {"value": 45, "source": "scope"},
                "candidate_disuse_days": {"value": 60, "source": "default"},
            },
            "counts": {
                "own_directives": 0,
                "inherited_directives": {"total": 1, "operator": 0, "parent": 1},
                "context_words": 0,
                "last_learned": None,
                "read": {"sessions": 0, "window_days": 30},
            },
        },
        {
            "id": "g_night",
            "name": "Night shift",
            "stratum_id": "teams",
            "description": "Overnight work.",
            "human_review": 1,
            "effective_settings": {
                "automation": {
                    "value": "supervised" if with_exceptions else fleet_mode,
                    "source": "scope" if with_exceptions else "human_review",
                },
                "summary_max_words": {"value": 800, "source": "fleet"},
                "directive_warn_words": {"value": 600, "source": "fleet"},
                "directive_alert_words": {"value": 1200, "source": "fleet"},
                "candidate_age_days": {"value": 90, "source": "default"},
                "candidate_disuse_days": {"value": 60, "source": "default"},
            },
            "counts": {
                "own_directives": 1,
                "inherited_directives": {"total": 1, "operator": 0, "parent": 1},
                "context_words": 20,
                "last_learned": "2026-12-18T08:00:00Z",
                "read": {"sessions": 3, "window_days": 30},
            },
        },
    ]
    return {
        "/scopes": {
            "strata": [
                {"id": "top", "name": "Company", "ordinal": 0},
                {"id": "teams", "name": "Teams", "ordinal": 1},
            ],
            "scopes": scopes,
            "edges": [
                {"from_scope_id": "g_dock", "to_scope_id": "g_company", "kind": "chain"},
                {"from_scope_id": "g_gate", "to_scope_id": "g_company", "kind": "chain"},
                {"from_scope_id": "g_night", "to_scope_id": "g_company", "kind": "chain"},
            ],
            "fleet_file_warning": None,
            "automation": fleet_mode,
            "automation_line": (
                "manual, except 2 scopes (g_dock: auto, g_night: supervised)"
                if with_exceptions
                else "manual"
            ),
            "read_only": read_only,
            "token_required": token_required,
        },
        "/staleness": {
            "window_days": 30,
            "scopes": [
                {
                    "scope_id": s["id"],
                    "summary_version": 1,
                    "last_accepted_contribution_at": s["counts"]["last_learned"],
                }
                for s in scopes
            ],
        },
        "/attention": {"items": []},
        **{
            f"/scopes/{s['id']}/summary": {
                "scope_id": s["id"],
                "exists": s["counts"]["own_directives"] > 0,
                "version": 1,
                "directives": [
                    {"id": f"c_{i}", "subject": "Rule", "content": "Follow safety."}
                    for i in range(s["counts"]["own_directives"])
                ],
                "context": "Some context." if s["counts"]["context_words"] > 0 else "",
                "retirements": [],
            }
            for s in scopes
        },
    }


HARNESS = """
const sent = [];
const refusePost = {};
const answer = async (path, options) => {
  if (options && options.method && options.method !== "GET") {
    const body = options.body ? JSON.parse(options.body) : {};
    sent.push([path, body]);
    if (refusePost[path]) {
      return { status: 422, body: { detail: refusePost[path] } };
    }
    return { status: 200, body: { status: "applied", act_id: "act_1", change_type: body.change_type } };
  }
  if (answers[path] !== undefined) return { status: 200, body: answers[path] };
  return { status: 404, body: { detail: "no answer for " + path } };
};
const page = require(DOM).open(UI, { answer });
const idle = async () => {
  for (let was = -1; was !== page.asked.length;) { was = page.asked.length; await page.wait(30); }
};
const node = (id) => page.one('.graph-node[data-scope="' + id + '"]');
const openAbout = async (id) => {
  await page.click(node(id));
  await idle();
  const aboutTab = page.all('[role="tab"]').find((t) => t.textContent === "About");
  await page.click(aboutTab);
  await idle();
};
const settingEl = (key) => page.one('[data-setting="' + key + '"]');
const btnIn = (el, label) => el.querySelectorAll("button").find((b) => b.textContent.trim() === label);
await page.until(() => page.all(".graph-node").length === expectedCount, "graph nodes");
await idle();
"""


def _run(answers: dict[str, Any], script: str) -> Any:
    return _node(
        HARNESS + script,
        answers=answers,
        expectedCount=len(answers["/scopes"]["scopes"]),
    )


# -- Row 1: About tab Settings section + C3 pairs --------------------------------------------------


def test_row1_about_tab_shows_settings_section_with_actions_and_c3_pairs() -> None:
    out = _run(
        _fixture_fleet(),
        """
        await openAbout("g_dock");
        const heads = page.all(".ds-section-head").map((h) => h.textContent);
        const dockAuto = settingEl("automation").textContent;
        const dockAutoUnsetDisabled = btnIn(settingEl("automation"), "Use the fleet's").hasAttribute("disabled");
        const dockBudget = settingEl("summary_max_words").textContent;
        const dockBudgetUnsetDisabled = btnIn(settingEl("summary_max_words"), "Use the fleet's").hasAttribute("disabled");
        const dockWarn = settingEl("directive_warn_words").textContent;
        const dockWarnUnsetDisabled = btnIn(settingEl("directive_warn_words"), "Use the fleet's").hasAttribute("disabled");
        const dockAlert = settingEl("directive_alert_words").textContent;
        const dockAlertUnsetDisabled = btnIn(settingEl("directive_alert_words"), "Use the fleet's").hasAttribute("disabled");
        const dockAge = settingEl("candidate_age_days").textContent;
        const dockAgeUnsetDisabled = btnIn(settingEl("candidate_age_days"), "Use the fleet's").hasAttribute("disabled");
        const dockDisuse = settingEl("candidate_disuse_days").textContent;

        await openAbout("g_gate");
        const gateAuto = settingEl("automation").textContent;
        const gateAutoUnsetDisabled = btnIn(settingEl("automation"), "Use the fleet's").hasAttribute("disabled");
        const gateAge = settingEl("candidate_age_days").textContent;
        const gateAgeUnsetDisabled = btnIn(settingEl("candidate_age_days"), "Use the fleet's").hasAttribute("disabled");

        await openAbout("g_company");
        const compAuto = settingEl("automation").textContent;
        const compAutoUnsetDisabled = btnIn(settingEl("automation"), "Use the fleet's").hasAttribute("disabled");

        return {
          heads, dockAuto, dockAutoUnsetDisabled, dockBudget, dockBudgetUnsetDisabled,
          dockWarn, dockWarnUnsetDisabled, dockAlert, dockAlertUnsetDisabled,
          dockAge, dockAgeUnsetDisabled, dockDisuse,
          gateAuto, gateAutoUnsetDisabled, gateAge, gateAgeUnsetDisabled,
          compAuto, compAutoUnsetDisabled, errors: page.errors,
        };
        """,
    )
    assert out["errors"] == []
    heads = [h.rstrip("–+") for h in out["heads"]]
    assert heads.index("Settings for this scope") < heads.index("Details")
    assert "auto" in out["dockAuto"] and "set by the operator" in out["dockAuto"]
    assert "looser than the fleet's manual" in out["dockAuto"]
    assert out["dockAutoUnsetDisabled"] is False
    assert "400 words" in out["dockBudget"] and "set by the operator" in out["dockBudget"]
    assert out["dockBudgetUnsetDisabled"] is False
    assert "Warn when directives pass" in out["dockWarn"] and "500 words" in out["dockWarn"]
    assert out["dockWarnUnsetDisabled"] is False
    assert "Alert when directives pass" in out["dockAlert"] and "1,200 words" in out["dockAlert"]
    assert out["dockAlertUnsetDisabled"] is True
    assert "Ask about a directive older than" in out["dockAge"] and "90 days" in out["dockAge"]
    assert out["dockAgeUnsetDisabled"] is True
    assert (
        "Ask about a directive not used for" in out["dockDisuse"] and "60 days" in out["dockDisuse"]
    )
    assert "manual (set by human_review)" in out["gateAuto"]
    assert "set by human_review" in out["gateAuto"]
    assert out["gateAutoUnsetDisabled"] is True
    assert "45 days" in out["gateAge"] and out["gateAgeUnsetDisabled"] is False
    assert "the fleet's" in out["compAuto"] and out["compAutoUnsetDisabled"] is True


# -- Row 2: Two-step change, looser label, human_review wording, C3 alert <= warn refusal ----------


def test_row2_two_step_change_and_unset_with_looser_and_human_review_and_c3_refusal() -> None:
    out = _run(
        _fixture_fleet(),
        """
        await openAbout("g_gate");
        await page.click(btnIn(settingEl("automation"), "Change"));
        await idle();
        const chooserText = page.text("dialog");
        const autoRadio = page.all('dialog input[type="radio"]').find((r) => r.value === "auto");
        if (!autoRadio) throw new Error("no auto radio");
        autoRadio.checked = true;
        await page.fire(autoRadio, "click");
        await page.fire(autoRadio, "change");
        await page.fire(page.one("dialog form"), "submit");
        await idle();
        const confirmAutoText = page.text("dialog");
        await page.fire(page.one("dialog form"), "submit");
        await idle();

        await openAbout("g_night");
        await page.click(btnIn(settingEl("automation"), "Use the fleet's"));
        await idle();
        const unsetNightText = page.text("dialog");
        await page.fire(page.one("dialog form"), "submit");
        await idle();

        await openAbout("g_dock");
        await page.click(btnIn(settingEl("directive_alert_words"), "Change"));
        await idle();
        await page.set(page.one('dialog input[type="number"]'), "400");
        await page.fire(page.one("dialog form"), "submit");
        await idle();
        const alertRefusalText = page.text("dialog");
        const alertConfirmDisabled = btnIn(page.one("dialog"), "Confirm change").hasAttribute("disabled");
        await page.click(btnIn(page.one("dialog"), "Cancel"));
        await idle();

        await page.click(btnIn(settingEl("summary_max_words"), "Change"));
        await idle();
        await page.set(page.one('dialog input[type="number"]'), "6000");
        await page.fire(page.one("dialog form"), "submit");
        await idle();
        const budgetConfirmText = page.text("dialog");
        await page.fire(page.one("dialog form"), "submit");
        await idle();

        return {
          chooserText, confirmAutoText, unsetNightText,
          alertRefusalText, alertConfirmDisabled, budgetConfirmText,
          sent, errors: page.errors,
        };
        """,
    )
    assert out["errors"] == []
    assert "looser than the fleet's manual" in out["chooserText"]
    assert "Gate will be looser than the fleet's manual." in out["confirmAutoText"]
    assert "Now" in out["confirmAutoText"] and "After" in out["confirmAutoText"]
    assert "human_review: 1" in out["confirmAutoText"]
    assert "directive changes in this scope no longer wait for a person" in out["confirmAutoText"]
    assert "Changes already held for you stay held" in out["confirmAutoText"]
    assert "human_review: 1 stays in fleet.yaml" in out["unsetNightText"]
    assert "goes back to manual (set by human_review)" in out["unsetNightText"]
    assert "must be above the warn threshold" in out["alertRefusalText"]
    assert out["alertConfirmDisabled"] is True
    assert "Over 5,000 words" in out["budgetConfirmText"]
    assert out["sent"] == [
        [
            "/fleet/apply",
            {
                "change_type": "set_setting",
                "payload": {"scope_id": "g_gate", "key": "automation", "value": "auto"},
            },
        ],
        [
            "/fleet/apply",
            {
                "change_type": "set_setting",
                "payload": {"scope_id": "g_night", "key": "automation", "value": None},
            },
        ],
        [
            "/fleet/apply",
            {
                "change_type": "set_setting",
                "payload": {"scope_id": "g_dock", "key": "summary_max_words", "value": 6000},
            },
        ],
    ]


# -- Row 3: Fleet mode never shown alone -----------------------------------------------------------


def test_row3_fleet_mode_is_never_shown_alone() -> None:
    with_exc = _run(
        _fixture_fleet(with_exceptions=True),
        """
        const bar = page.text('[data-testid="fleet-automation-bar"]');
        await openAbout("g_company");
        const panel = settingEl("automation").textContent;
        return { bar, panel };
        """,
    )
    assert "manual, except 2 scopes:" in with_exc["bar"]
    assert "Dock (auto)" in with_exc["bar"] and "Night shift (supervised)" in with_exc["bar"]
    assert "manual, except 2 scopes:" in with_exc["panel"]

    no_exc = _run(
        _fixture_fleet(with_exceptions=False),
        """
        const bar = page.text('[data-testid="fleet-automation-bar"]');
        await openAbout("g_company");
        const panel = settingEl("automation").textContent;
        return { bar, panel };
        """,
    )
    assert "manual, with no exceptions" in no_exc["bar"]
    assert "manual, with no exceptions" in no_exc["panel"]


# -- Row 4: Graph outlines, own mode label, legend, tooltips, aria-label, list columns -------------


def test_row4_graph_mode_outlines_labels_legend_tooltips_and_list_columns() -> None:
    out = _run(
        _fixture_fleet(with_exceptions=True),
        """
        const inspect = () => Object.fromEntries(page.all(".graph-node").map((n) => [
          n.getAttribute("data-scope"),
          {
            circleClass: n.querySelector(".graph-circle").getAttribute("class"),
            title: n.querySelector("title") ? n.querySelector("title").textContent : "",
            aria: n.getAttribute("aria-label"),
            ownLabel: n.querySelector(".graph-own-mode") ? n.querySelector(".graph-own-mode").textContent : null,
          },
        ]));
        const knowledge = inspect();
        const keyKnowledge = page.text(".graph-key");
        const swatches = page.all(".graph-mode-swatch").length;

        await page.click(page.button("Activity"));
        await idle();
        const activity = inspect();

        await page.click(page.button("List"));
        await idle();
        const head = page.all("th").map((h) => h.textContent);
        const rows = page.all("tbody tr").map((r) => r.querySelectorAll("td").map((d) => d.textContent.trim()));
        return { knowledge, keyKnowledge, swatches, activity, head, rows, errors: page.errors };
        """,
    )
    assert out["errors"] == []
    assert "graph-mode-manual" in out["knowledge"]["g_company"]["circleClass"]
    assert "graph-mode-auto" in out["knowledge"]["g_dock"]["circleClass"]
    assert "graph-mode-supervised" in out["knowledge"]["g_night"]["circleClass"]
    assert "graph-mode-manual" in out["knowledge"]["g_gate"]["circleClass"]
    assert "graph-bare" in out["knowledge"]["g_gate"]["circleClass"]
    assert out["knowledge"]["g_dock"]["ownLabel"] == "own mode: auto"
    assert out["knowledge"]["g_night"]["ownLabel"] == "own mode: supervised"
    assert out["knowledge"]["g_company"]["ownLabel"] is None
    assert out["knowledge"]["g_gate"]["ownLabel"] is None
    assert out["swatches"] == 3
    for word in ("Auto", "Supervised", "Manual", "Arrow: directives flow down."):
        assert word in out["keyKnowledge"]
    for lens_map in (out["knowledge"], out["activity"]):
        assert "automation mode auto" in lens_map["g_dock"]["title"]
        assert "automation mode auto" in lens_map["g_dock"]["aria"]
        assert "automation mode manual" in lens_map["g_gate"]["title"]
        assert "automation mode manual" in lens_map["g_gate"]["aria"]
    assert "graph-mode-" not in out["activity"]["g_dock"]["circleClass"]
    assert "Automation mode" in out["head"] and "From" in out["head"]
    dock_row = next(r for r in out["rows"] if "Dock" in r[0])
    gate_row = next(r for r in out["rows"] if "Gate" in r[0])
    assert "auto" in dock_row[2] and "looser than the fleet's manual" in dock_row[2]
    assert dock_row[3] == "set by the operator"
    assert gate_row[2] == "manual" and gate_row[3] == "set by human_review"


# -- Row 5: Read-only view (no token) --------------------------------------------------------------


def test_row5_read_only_view_hides_change_buttons_and_shows_cli_commands() -> None:
    out = _run(
        _fixture_fleet(),
        """
        window.location.search = "?readonly=true";
        await openAbout("g_dock");
        const sec = page.all(".ds-section").find((s) => s.querySelector(".ds-section-head").textContent.startsWith("Settings"));
        const buttons = sec.querySelectorAll("button").map((b) => b.textContent.trim());
        const readonlyBox = page.text('[data-testid="scope-settings-readonly"]');
        return { buttons, readonlyBox, errors: page.errors };
        """,
    )
    assert out["errors"] == []
    assert "Change" not in out["buttons"]
    assert "Use the fleet's" not in out["buttons"]
    assert "strata fleet set g_dock automation <mode>" in out["readonlyBox"]
    assert "strata fleet set g_dock summary_max_words <number>" in out["readonlyBox"]
    assert "strata fleet set g_dock directive_warn_words <number>" in out["readonlyBox"]
    assert "strata fleet set g_dock candidate_age_days <number>" in out["readonlyBox"]


# -- Row 6: Real engine output through GET /scopes + POST /fleet/apply -----------------------------


def test_row6_real_engine_get_scopes_rendered_and_updated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fleet_path = tmp_path / "fleet.yaml"
    fleet_path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "automation": "manual",
                "strata": [
                    {"id": "top", "name": "Company", "ordinal": 0},
                    {"id": "teams", "name": "Teams", "ordinal": 1},
                ],
                "scopes": [
                    {
                        "id": "g_org",
                        "name": "Org",
                        "stratum_id": "top",
                        "description": "Org rules.",
                    },
                    {
                        "id": "g_web",
                        "name": "Web",
                        "stratum_id": "teams",
                        "description": "Web team.",
                        "settings": {
                            "automation": "auto",
                            "summary_max_words": 400,
                            "directive_warn_words": 350,
                        },
                    },
                    {
                        "id": "g_ops",
                        "name": "Ops",
                        "stratum_id": "teams",
                        "description": "Ops team.",
                        "human_review": 1,
                        "settings": {"candidate_age_days": 45},
                    },
                ],
                "edges": [
                    {"from": "g_web", "to": "g_org", "kind": "chain"},
                    {"from": "g_ops", "to": "g_org", "kind": "chain"},
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    settings = Settings(
        db_path=str(tmp_path / "strata.db"),
        summaries_dir=str(tmp_path / "summaries"),
        fleet_yaml_path=str(fleet_path),
        manager_model="claude-haiku-4-5",
        anthropic_api_key="test-key",
    )
    with TestClient(create_app(settings=settings)) as client:
        real: dict[str, Any] = {
            "/scopes": client.get("/scopes").json(),
            "/staleness": client.get("/staleness").json(),
            "/attention": {"items": []},
        }
        for scope in real["/scopes"]["scopes"]:
            path = f"/scopes/{scope['id']}/summary"
            real[path] = client.get(path).json()

        out = _run(
            real,
            """
            const bar = page.text('[data-testid="fleet-automation-bar"]');
            await openAbout("g_web");
            const webAuto = settingEl("automation").textContent;
            const webBudget = settingEl("summary_max_words").textContent;
            const webWarn = settingEl("directive_warn_words").textContent;
            const webWarnOwn = !btnIn(settingEl("directive_warn_words"), "Use the fleet's").hasAttribute("disabled");
            const webAge = settingEl("candidate_age_days").textContent;
            await openAbout("g_ops");
            const opsAuto = settingEl("automation").textContent;
            const opsAge = settingEl("candidate_age_days").textContent;
            const opsAgeOwn = !btnIn(settingEl("candidate_age_days"), "Use the fleet's").hasAttribute("disabled");
            const opsWarn = settingEl("directive_warn_words").textContent;
            await openAbout("g_org");
            const orgAuto = settingEl("automation").textContent;
            return { bar, webAuto, webBudget, webWarn, webWarnOwn, webAge, opsAuto, opsAge, opsAgeOwn, opsWarn, orgAuto, errors: page.errors };
            """,
        )
        assert out["errors"] == []
        assert "manual, except 1 scope: Web (auto)" in out["bar"]
        assert "auto" in out["webAuto"] and "set by the operator" in out["webAuto"]
        assert "400 words" in out["webBudget"]
        assert "manual (set by human_review)" in out["opsAuto"]
        assert "set by human_review" in out["opsAuto"]
        assert "manual" in out["orgAuto"] and "the fleet's" in out["orgAuto"]

        scopes = {s["id"]: s["effective_settings"] for s in real["/scopes"]["scopes"]}
        assert scopes["g_web"]["directive_warn_words"] == {"value": 350, "source": "scope"}
        assert scopes["g_ops"]["candidate_age_days"] == {"value": 45, "source": "scope"}
        assert scopes["g_org"]["directive_warn_words"]["source"] in ("fleet", "default")
        assert "Warn when directives pass" in out["webWarn"] and "350 words" in out["webWarn"]
        assert "set by the operator" in out["webWarn"]
        assert out["webWarnOwn"] is True
        assert "Ask about a directive older than" in out["opsAge"] and "45 days" in out["opsAge"]
        assert "set by the operator" in out["opsAge"]
        assert out["opsAgeOwn"] is True
        assert "set by the operator" not in out["opsWarn"]

        resp = client.post(
            "/fleet/apply",
            json={
                "change_type": "set_setting",
                "payload": {"scope_id": "g_ops", "key": "automation", "value": "supervised"},
            },
        )
        assert resp.status_code == 200, resp.text
        updated = client.get("/scopes").json()
        ops_after = next(s for s in updated["scopes"] if s["id"] == "g_ops")
        assert ops_after["effective_settings"]["automation"] == {
            "value": "supervised",
            "source": "scope",
        }
        assert ops_after["human_review"] == 1
        assert "g_ops: supervised" in updated["automation_line"]
    get_settings.cache_clear()


def test_c3_engine_refuses_an_alert_at_or_below_the_warn_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real engine refuses directive_alert_words at or below the warn value in force."""
    fleet_path = tmp_path / "fleet.yaml"
    fleet_path.write_text(
        yaml.safe_dump(
            {
                "automation": "manual",
                "strata": [
                    {"id": "top", "name": "Company", "ordinal": 0},
                    {"id": "teams", "name": "Teams", "ordinal": 1},
                ],
                "scopes": [
                    {"id": "g_org", "name": "Org", "stratum_id": "top"},
                    {
                        "id": "g_web",
                        "name": "Web",
                        "stratum_id": "teams",
                        "settings": {"directive_warn_words": 350},
                    },
                ],
                "edges": [{"from": "g_web", "to": "g_org", "kind": "chain"}],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    settings = Settings(
        db_path=str(tmp_path / "strata.db"),
        summaries_dir=str(tmp_path / "summaries"),
        fleet_yaml_path=str(fleet_path),
        manager_model="claude-haiku-4-5",
        anthropic_api_key="test-key",
    )
    with TestClient(create_app(settings=settings)) as client:
        before = client.get("/scopes").json()
        web = next(s for s in before["scopes"] if s["id"] == "g_web")
        assert web["effective_settings"]["directive_warn_words"] == {
            "value": 350,
            "source": "scope",
        }
        refused = client.post(
            "/fleet/apply",
            json={
                "change_type": "set_setting",
                "payload": {"scope_id": "g_web", "key": "directive_alert_words", "value": 350},
            },
        )
        assert refused.status_code == 422, refused.text
        detail = refused.json()["detail"]
        text = detail["detail"] if isinstance(detail, dict) else str(detail)
        assert "directive_alert_words" in text and "directive_warn_words" in text
        after = client.get("/scopes").json()
        web_after = next(s for s in after["scopes"] if s["id"] == "g_web")
        assert "directive_alert_words" not in (
            yaml.safe_load(fleet_path.read_text(encoding="utf-8"))["scopes"][1].get("settings")
            or {}
        )
        assert web_after["effective_settings"]["directive_alert_words"]["source"] != "scope"
    get_settings.cache_clear()
