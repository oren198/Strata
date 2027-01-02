"""1.27 newcomer fixes: what the Console shows a person who has only published directives.

Root holds one operator directive and API two, so API has its own (2) and one from above (1),
and Web holds none of its own. Every page test runs the real Console over the real served routes.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from strata import settings_view
from strata.operator import operator_publish
from tests.test_126_s18_pages import LIVE, _direct_load, _serve
from tests.test_console_graph_shell import _node

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

HEALTH_JSX = Path(__file__).resolve().parents[1] / "src" / "strata" / "_ui" / "health.jsx"


def _fleet_doc() -> dict:
    return {
        "strata": [
            {"id": "root", "name": "Project", "ordinal": 0},
            {"id": "team", "name": "Teams", "ordinal": 1},
        ],
        "scopes": [
            {"id": "g_root", "name": "Root", "stratum_id": "root"},
            {"id": "g_api", "name": "API", "stratum_id": "team"},
            {"id": "g_web", "name": "Web", "stratum_id": "team"},
        ],
        "edges": [
            {"from": "g_api", "to": "g_root", "kind": "chain"},
            {"from": "g_web", "to": "g_root", "kind": "chain"},
        ],
    }


def _publish(fleet, store, summaries) -> None:
    for scope, text in (
        ("g_root", "Write dates as ISO 8601."),
        ("g_api", "Version every endpoint."),
        ("g_api", "Return errors as problem documents."),
    ):
        operator_publish(
            scope,
            text,
            record_store=store,
            summaries_dir=str(summaries.summaries_dir),
            fleet=fleet,
        )


@pytest.fixture
def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    with _serve(tmp_path, monkeypatch, _fleet_doc(), seed=_publish) as srv:
        yield srv


def _open(base: str, script: str) -> dict:
    return _node(
        LIVE
        + """
        const { page } = openAt("");
        await page.until(() => page.all(".shell-nav button").length > 0, "nav");
        """
        + script,
        base=base,
    )


# -- item 1: a directive the operator set at a scope is that scope's own --


def test_each_scope_row_says_what_the_operator_set_there(served: SimpleNamespace) -> None:
    import httpx

    rows = {s["id"]: s for s in httpx.get(f"{served.base}/scopes").json()["scopes"]}
    assert {i: s["operator_directives_here"] for i, s in rows.items()} == {
        "g_root": 1,
        "g_api": 2,
        "g_web": 0,
    }
    # the existing counts keep their meaning
    assert rows["g_api"]["counts"]["own_directives"] == 0
    assert rows["g_api"]["counts"]["inherited_directives"] == {
        "total": 3,
        "operator": 3,
        "parent": 0,
    }


@needs_node
def test_graph_counts_operator_directives_set_here(served: SimpleNamespace) -> None:
    out = _open(
        served.base,
        """
        await page.until(() => page.all(".graph-node").length === 3
          && page.all(".graph-node").every((n) => !n.getAttribute("aria-label").includes("…")),
          "every scope read");
        return {
          labels: Object.fromEntries(page.all(".graph-node")
            .map((n) => [n.getAttribute("data-scope"), n.getAttribute("aria-label")])),
          intro: page.all(".graph-intro").length,
        };
        """,
    )
    assert "1 directive, 0 notes" in out["labels"]["g_root"]
    assert "2 directives, 0 notes" in out["labels"]["g_api"]
    assert "nothing yet" in out["labels"]["g_web"]
    assert out["intro"] == 0


@needs_node
def test_list_counts_operator_directives_set_here(served: SimpleNamespace) -> None:
    out = _open(
        served.base,
        """
        await page.until(() => page.all(".graph-node").length === 3, "graph");
        await page.click(page.button("List"));
        const rows = () => page.all("tbody tr")
          .map((r) => r.querySelectorAll("td").map((d) => d.textContent.trim()));
        const head = () => page.all("th").map((h) => h.textContent);
        await page.until(() => rows().length === 3
          && rows().every((r) => r[head().indexOf("Directives")] !== "…"),
          "the list");
        await page.wait(300);
        const at = head().indexOf("Directives");
        return { counts: Object.fromEntries(rows().map((r) => [r[0], r[at]])) };
        """,
    )
    counts = {name.split()[0]: value for name, value in out["counts"].items()}
    assert counts == {"Root": "1", "API": "2", "Web": "0"}


@needs_node
def test_holds_lists_operator_directives_set_here_as_its_own(served: SimpleNamespace) -> None:
    out = _direct_load(
        served.base,
        "#graph/g_api",
        """
        await page.until(() => page.all(".ds-panel .ds-title").length === 1
          && page.text(".ds-panel").includes("from above"), "the scope panel");
        await page.wait(300);
        return { panel: page.text(".ds-panel") };
        """,
    )
    panel = out["panel"]
    assert "Holds nothing of its own" not in panel
    assert re.search(r"Directives\s*2", panel)
    assert "Version every endpoint." in panel
    assert "Return errors as problem documents." in panel
    assert "Write dates as ISO 8601." not in panel
    assert "1 directive from above binds it too." in panel


@needs_node
def test_health_does_not_call_a_scope_with_operator_directives_empty(
    served: SimpleNamespace,
) -> None:
    out = _open(
        served.base,
        """
        await page.click(page.button("Health"));
        const rows = () => page.all("tbody tr")
          .map((r) => r.querySelectorAll("td").map((d) => d.textContent.trim()))
          .filter((r) => r.length === 4);
        await page.until(() => rows().length === 3, "freshness rows");
        return { rows: Object.fromEntries(rows().map((r) => [r[0], r.slice(1)])) };
        """,
    )
    for name in ("Root", "API"):
        assert "No memory yet" not in out["rows"][name], name
        assert out["rows"][name][-1] == "Your directives only"
    assert "No memory yet" in out["rows"]["Web"]


# -- item 2: a full pass is not offered when there is no judge key --


@needs_node
def test_run_now_without_a_judge_key_offers_only_the_no_judge_pass(
    served: SimpleNamespace,
) -> None:
    out = _open(
        served.base,
        """
        await page.click(page.button("Health"));
        const run = '[data-section="review-pass"] button[data-action="run-now"]';
        await page.until(() => page.all(run).length === 1, "run now");
        await page.click(page.one(run));
        await page.until(() => page.all('dialog input[data-mode="no"]').length === 1, "preview");
        await page.wait(300);
        const radio = (mode) => page.one(`dialog input[data-mode="${mode}"]`);
        return {
          full: {
            disabled: radio("judge").hasAttribute("disabled"),
            checked: !!radio("judge").checked,
          },
          noJudge: {
            disabled: radio("no").hasAttribute("disabled"),
            checked: !!radio("no").checked,
          },
          text: page.text("dialog"),
        };
        """,
    )
    assert out["full"] == {"disabled": True, "checked": False}
    assert out["noJudge"] == {"disabled": False, "checked": True}
    assert "The server has no judge API key, so it cannot judge from here." in out["text"]


# -- item 3: a search keeps the outlines the legend explains --


@needs_node
def test_a_search_keeps_the_automation_mode_outlines(served: SimpleNamespace) -> None:
    out = _open(
        served.base,
        """
        await page.until(() => page.all(".graph-node").length === 3, "graph");
        await page.set(page.one(".shell-search"), "endpoint");
        const lit = ".graph-here, .graph-near, .graph-dim";
        await page.until(() => page.all(lit).length === 3, "lit");
        return {
          circles: page.all(".graph-node .graph-circle").map((c) => c.getAttribute("class")),
        };
        """,
    )
    assert all("graph-mode-" in c for c in out["circles"]), out["circles"]


# -- item 4: one name per setting on Health and Settings --


def test_health_and_settings_name_each_review_pass_setting_alike() -> None:
    source = HEALTH_JSX.read_text(encoding="utf-8")
    block = source[source.index("const RP_FIELDS") : source.index("const RP_STATES")]
    pairs = re.findall(r'label: "([^"]+)",\s*toml: "([^"]+)"', block)
    assert len(pairs) == 4
    for label, key in pairs:
        assert settings_view.TITLES[key][1] == label, key


# -- item 5: the button that drops unsaved edits says so --


def test_the_unsaved_edits_button_is_not_called_undo() -> None:
    source = HEALTH_JSX.read_text(encoding="utf-8")
    button = source[source.index('data-action="undo-settings"') :]
    assert button[: button.index("</button>")].rstrip().endswith("Discard edits")


# -- the host list `strata start` passes on is a change only when a host is in it --


@pytest.mark.parametrize(
    ("passed", "row"),
    [
        ("[]", {"value": "this machine", "source": "default", "changed": False}),
        (
            '["console.example"]',
            {"value": '["console.example"]', "source": "strata start", "changed": True},
        ),
    ],
    ids=["no-host-passed", "a-host-passed"],
)
def test_allowed_hosts_counts_as_changed_only_with_a_host(
    served: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, passed: str, row: dict
) -> None:
    import httpx

    monkeypatch.setenv("STRATA_CONSOLE_ALLOWED_HOSTS", passed)
    rows = {r["key"]: r for r in httpx.get(f"{served.base}/settings").json()["settings"]}
    shown = rows["[console] allowed_hosts"]
    assert {k: shown[k] for k in row} == row


# -- the notes table says what "Sent" counts --


@needs_node
def test_the_notes_table_says_sent_includes_the_engines_refresh_jobs(
    served: SimpleNamespace,
) -> None:
    out = _open(
        served.base,
        """
        await page.click(page.button("Health"));
        const section = '[data-section="notes-table"]';
        await page.until(() => page.all(`${section} table`).length === 1, "notes table");
        return { text: page.text(section) };
        """,
    )
    assert "Sent includes the engine's refresh jobs." in out["text"]
