"""S18, A1: bringing back a retired directive from the Console, on the engine's own answers."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from strata.settings import get_settings
from tests import v126_s9_support as bakery
from tests.test_126_s9_history_page import PAGE, Shop, _open
from tests.test_console_graph_shell import _node

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

ALL = "/operator/restorable"
RESTORE = "/operator/scopes/g_counter/directives/c_apron/restore"
AGAIN = "To bring the rule back, write it again."


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    """The bakery, where the operator then retired the apron rule."""
    bakery.build(tmp_path)
    for served in _open(tmp_path, monkeypatch):
        reply = served.http.post(
            "/scopes/g_counter/directives/c_apron/retire", json={"reason": "No aprons left."}
        )
        assert reply.status_code == 200, reply.text
        yield served
    get_settings.cache_clear()


def _entry(shop: Shop, directive_id: str) -> dict[str, Any]:
    rows = shop.http.get(ALL).json()["directives"]
    mine = {r["directive_id"]: r for r in rows if r["scope_id"] == "g_counter"}
    return mine[directive_id]


def _held(shop: Shop) -> list[str]:
    summary = shop.http.get("/scopes/g_counter/summary").json()
    return [d["id"] for d in summary["directives"]]


def _bytes(root: Path) -> dict[str, bytes]:
    return {str(p): p.read_bytes() for p in (root / "summaries").rglob("*.md")} | {
        "db": (root / "strata.db").read_bytes()
    }


def test_the_engine_says_what_it_would_accept_and_writes_nothing(shop: Shop) -> None:
    before = _bytes(shop.root)

    apron, rye = _entry(shop, "c_apron"), _entry(shop, "c_rye1")

    assert apron == {
        "scope_id": "g_counter",
        "directive_id": "c_apron",
        "retired": True,
        "restorable": True,
        "why_not": None,
    }
    assert rye["retired"] is False and rye["restorable"] is False
    assert rye["why_not"] == "No retirement on record for 'c_rye1' in 'g_counter'."
    assert _bytes(shop.root) == before


def test_a_restore_makes_it_current_everywhere(shop: Shop) -> None:
    assert "c_apron" not in _held(shop)

    reply = shop.http.post(RESTORE, json={"reason": "New aprons came."})

    assert reply.status_code == 200, reply.text
    assert "c_apron" in _held(shop)
    seen = shop.http.get("/scopes/g_counter/perspective").json()
    own = next(layer for layer in seen["layers"] if layer["relation"] == "self")
    assert "c_apron" in [d["id"] for d in own["summary"]["directives"]]
    left = shop.http.get("/left-memory?scope=g_counter&states=removed").json()["rows"]
    assert all(r["stands"] for r in left if r["id"] == "c_apron")
    assert _entry(shop, "c_apron")["restorable"] is False


@pytest.mark.parametrize(
    ("path", "body", "status", "said"),
    [
        (RESTORE.replace("c_apron", "c_rye1"), {"reason": "x"}, 409, "No retirement on record"),
        (RESTORE, {"reason": "  "}, 422, "needs a reason"),
        (RESTORE.replace("g_counter", "g_nowhere"), {"reason": "x"}, 404, "Scope not found"),
    ],
)
def test_a_refused_restore_answers_the_engines_sentence(
    shop: Shop, path: str, body: dict[str, str], status: int, said: str
) -> None:
    reply = shop.http.post(path, json=body)

    assert reply.status_code == status, reply.text
    assert said in reply.json()["detail"]


def test_a_second_restore_is_refused(shop: Shop) -> None:
    assert shop.http.post(RESTORE, json={"reason": "New aprons came."}).status_code == 200

    reply = shop.http.post(RESTORE, json={"reason": "Again."})

    assert reply.status_code == 409
    assert reply.json()["detail"] == "c_apron is not retired: it is in the scope's summary."


# -- the page -------------------------------------------------------------------------------------

READ_ONLY = 'if (options.method && options.method !== "GET") throw new Error(`a write: ${path}`);'
KEEPS = """if (options.method && options.method !== "GET") {
    posted.push([path, JSON.parse(options.body)]);
    return { status: 200, body: {} };
  }"""
assert READ_ONLY in PAGE
WRITING = "const posted = [];" + PAGE.replace(READ_ONLY, KEEPS)

PANEL = """await page.click(page.one('.graph-node[data-scope="g_counter"]')); await idle();
  const heads = page.all(".ds-section-head");
  await page.click(heads.find((b) => b.textContent.startsWith("Retired")));
  await idle();
  const lines = () => page.all(".ds-panel li").map((li) => li.textContent);
"""
BRING = """await idle();
  const locked = page.all("dialog .ds-btn-primary")[0].hasAttribute("disabled");
  const dialog = page.text("dialog");
  await page.set(page.one("dialog input"), "New aprons came.");
  await page.fire(page.one("dialog form"), "submit");
  await idle();
  return { dialog, locked, posted, left: page.all("dialog").length };"""


def _page(shop: Shop, script: str) -> Any:
    for _ in range(12):
        got = _node(WRITING.replace("SCRIPT", script), answers=shop.answers)
        new = [path for path in got["missing"] if path not in shop.answers]
        if not new:
            assert got["errors"] == []
            return got["out"]
        for path in new:
            reply = shop.http.get(path)
            shop.answers[path] = {"status": reply.status_code, "body": reply.json()}
    raise AssertionError(f"the page keeps asking for more: {new}")


def _asked_and_sent(shop: Shop, out: dict[str, Any]) -> None:
    assert out["locked"] is True
    assert "It binds agents again" in out["dialog"]
    assert out["posted"] == [[RESTORE, {"reason": "New aprons came."}]]
    assert out["left"] == 0
    assert shop.http.post(*out["posted"][0][:1], json=out["posted"][0][1]).status_code == 200


def test_the_panel_offers_it_only_where_the_engine_would(shop: Shop) -> None:
    said = _page(shop, PANEL + "return lines();")
    apron = [line for line in said if "Wear the blue apron." in line]
    # one button for one directive, however often it left
    assert ["Bring it back…" in line for line in apron] == [True, False]
    # an agent's replacement was never retired: there is nothing to say
    rye = next(line for line in said if "Rye bread costs four." in line)
    assert "Bring it back…" not in rye and AGAIN not in rye


def test_the_operators_replacement_says_to_write_the_rule_again(shop: Shop) -> None:
    reply = shop.http.post(
        "/scopes/g_counter/directives/c_rye3/supersede",
        json={"content": "Rye bread costs seven.", "reason": "Flour is dearer."},
    )
    assert reply.status_code == 200, reply.text

    said = _page(shop, PANEL + "return lines();")

    line = next(line for line in said if "Rye bread costs six." in line)
    assert "Bring it back…" not in line
    assert f"No retirement on record for 'c_rye3' in 'g_counter'. {AGAIN}" in line


def test_the_panel_asks_for_a_reason_and_sends_it(shop: Shop) -> None:
    out = _page(
        shop,
        PANEL
        + """const line = page.all(".ds-panel li")
          .find((li) => li.textContent.includes("Wear the blue apron."));
        await page.click(line.querySelectorAll("button")
          .find((b) => b.textContent === "Bring it back…"));
        """
        + BRING,
    )
    _asked_and_sent(shop, out)


def test_history_offers_it_on_the_row(shop: Shop) -> None:
    out = _page(
        shop,
        """await press("History"); await chip("Counter");
        const line = lines().find((tr) => tr.textContent.includes("No aprons left."));
        await page.click(line.querySelectorAll("button")
          .find((b) => b.textContent === "Bring it back…"));
        """
        + BRING,
    )
    _asked_and_sent(shop, out)
