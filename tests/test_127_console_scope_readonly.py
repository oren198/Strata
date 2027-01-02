"""C2 review: read-only Console views, rendered from the real engine's output."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from strata.app import create_app
from strata.console_guard import protect_console
from strata.settings import Settings, get_settings
from tests.test_console_graph_shell import _node

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

TOKEN = "c2-review-test-token"
CHANGE = {
    "change_type": "set_setting",
    "payload": {"scope_id": "g_web", "key": "summary_max_words", "value": 500},
}


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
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
                    {"id": "g_org", "name": "Org", "stratum_id": "top"},
                    {
                        "id": "g_web",
                        "name": "Web",
                        "stratum_id": "teams",
                        "settings": {"summary_max_words": 400},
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
    app = protect_console(create_app(settings=settings), token=TOKEN)
    auth = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        real: dict[str, Any] = {"/attention": {"items": []}}
        for path in ("/scopes", "/staleness", "/scopes/g_org/summary", "/scopes/g_web/summary"):
            response = client.get(path, headers=auth)
            assert response.status_code == 200, response.text
            real[path] = response.json()
        assert "read_only" not in real["/scopes"]
        assert "token_required" not in real["/scopes"]

        missing = client.post("/fleet/apply", json=CHANGE)
        foreign = client.post(
            "/fleet/apply",
            json=CHANGE,
            headers={**auth, "Sec-Fetch-Site": "cross-site"},
        )
        assert missing.status_code == 401, missing.text
        assert foreign.status_code == 403, foreign.text
        saved = yaml.safe_load(fleet_path.read_text(encoding="utf-8"))
        assert saved["scopes"][1]["settings"]["summary_max_words"] == 400
        yield {
            "answers": real,
            "refusals": {
                401: {"status": missing.status_code, "body": missing.json()},
                403: {"status": foreign.status_code, "body": foreign.json()},
            },
        }
    get_settings.cache_clear()


def _render(engine: dict[str, Any], address: str, refusal: int | None = None) -> Any:
    refused = engine["refusals"][refusal] if refusal is not None else None
    return _node(
        """
const sent = [];
const answer = async (path, options) => {
  if (options && options.method && options.method !== "GET") {
    sent.push([path, JSON.parse(options.body)]);
    if (refused !== null) return refused;
    return { status: 500, body: { detail: "unexpected write" } };
  }
  if (answers[path] !== undefined) return { status: 200, body: answers[path] };
  return { status: 404, body: { detail: "no answer for " + path } };
};
const page = require(DOM).open(UI, { answer });
const idle = async () => {
  for (let was = -1; was !== page.asked.length;) { was = page.asked.length; await page.wait(30); }
};
await page.until(() => page.all(".graph-node").length === 2, "graph nodes");
await idle();
if (address === "query") window.location.search = "?readonly=true";
await page.click(page.one('.graph-node[data-scope="g_web"]'));
await idle();
if (address === "hash") window.location.hash = "#readonly";
const aboutTab = page.all('[role="tab"]').find((t) => t.textContent === "About");
await page.click(aboutTab);
await idle();

const labels = (els) => els.map((el) => el.textContent.trim());
const snapshot = () => {
  const settings = page.all('[data-setting]');
  const readonly = page.all('[data-testid="scope-settings-readonly"]');
  return {
    settings: settings.length,
    buttons: labels(settings.flatMap((el) => el.querySelectorAll("button"))),
    editFleet: labels(page.all("button")).filter((t) => t === "Edit fleet").length,
    readonly: readonly.length ? readonly[0].textContent : null,
  };
};
const before = snapshot();
if (refused !== null) {
  const setting = page.one('[data-setting="summary_max_words"]');
  const change = setting.querySelectorAll("button").find((b) => b.textContent.trim() === "Change");
  await page.click(change);
  await idle();
  await page.set(page.one('dialog input[type="number"]'), "500");
  await page.fire(page.one("dialog form"), "submit");
  await idle();
  await page.fire(page.one("dialog form"), "submit");
  await idle();
}
return { before, after: snapshot(), sent, errors: page.errors };
""",
        address=address,
        answers=engine["answers"],
        refused=refused,
    )


def _assert_editable(view: dict[str, Any]) -> None:
    assert view["settings"] == 6
    assert view["buttons"].count("Change") == 6
    assert view["buttons"].count("Use the fleet's") == 6
    assert view["readonly"] is None


def _assert_read_only(view: dict[str, Any]) -> None:
    assert view["settings"] == 6
    assert "Change" not in view["buttons"]
    assert "Use the fleet's" not in view["buttons"]
    assert view["readonly"] is not None
    assert "strata fleet set g_web automation <mode>" in view["readonly"]
    assert "strata fleet set g_web summary_max_words <number>" in view["readonly"]


def test_real_engine_readonly_query_hides_changes_and_shows_cli(engine: dict[str, Any]) -> None:
    out = _render(engine, "query")
    assert out["errors"] == []
    _assert_read_only(out["before"])
    assert out["sent"] == []


@pytest.mark.parametrize("status", [401, 403])
def test_real_engine_refused_write_switches_to_read_only(
    engine: dict[str, Any], status: int
) -> None:
    out = _render(engine, "", refusal=status)
    assert out["errors"] == []
    _assert_editable(out["before"])
    assert out["before"]["editFleet"] == 1
    assert out["sent"] == [["/fleet/apply", CHANGE]]
    _assert_read_only(out["after"])
    assert out["after"]["editFleet"] == 0


@pytest.mark.parametrize("address", ["query", "hash"])
def test_real_engine_edit_fleet_hidden_in_read_only(engine: dict[str, Any], address: str) -> None:
    out = _render(engine, address)
    assert out["errors"] == []
    assert out["before"]["settings"] == 6
    assert out["before"]["editFleet"] == 0


def test_real_engine_default_view_keeps_change_and_edit_fleet(engine: dict[str, Any]) -> None:
    out = _render(engine, "")
    assert out["errors"] == []
    _assert_editable(out["before"])
    assert out["before"]["editFleet"] == 1
    assert out["sent"] == []
