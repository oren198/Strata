"""S14c: History says what replaced a directive, and by whom, on the engine's own answers."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from strata.settings import get_settings
from tests import v126_s9_support as bakery
from tests.test_126_s9_history_page import Shop, _open
from tests.test_console_graph_shell import UI

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    """The bakery, where the operator then replaced one directive with a reason."""
    bakery.build(tmp_path)
    for served in _open(tmp_path, monkeypatch):
        reply = served.http.post(
            "/scopes/g_counter/directives/c_apron/supersede",
            json={"content": "Wear the green apron.", "reason": "The blue ones are gone."},
        )
        assert reply.status_code == 200, reply.text
        yield served
    get_settings.cache_clear()


def _why(shop: Shop, words: str) -> str:
    return shop.history(
        f"""await chip("Counter");
        return cells().find((c) => c[3].includes({words!r}))[4];"""
    )


def test_the_operators_replacement_is_named_linked_and_explained(shop: Shop) -> None:
    new = next(
        r["replaced_by"]
        for r in shop.http.get("/removals").json()["removals"]
        if r["id"] == "c_apron" and r.get("replaced_by")
    )

    assert _why(shop, "blue apron") == (
        f"Replaced by you, the operator{new}The blue ones are gone."
        "c_apron was already restored. To bring the rule back, write it again."
    )
    opened = shop.history(
        f"""await chip("Counter");
        const line = lines().find((tr) => tr.textContent.includes("blue apron"));
        await page.click(line.querySelectorAll("button").find((b) => b.textContent === "{new}"));
        await idle();
        return panel();"""
    )
    assert "Wear the green apron." in opened


def test_an_agents_replacement_names_its_scope_and_shows_no_reason(shop: Shop) -> None:
    assert _why(shop, "Rye bread costs five.") == "Replaced by an agent of Counterc_rye3"


def test_a_retirement_reads_as_before(shop: Shop) -> None:
    assert _why(shop, "Count the till") == "RetiredThe new till counts itself.Bring it back…"


def test_months_bars_and_the_panel_say_the_same(shop: Shop) -> None:
    out = shop.history(
        """await chip("Counter"); await press("Show all 14");
        const bars = box("Life of Counter").querySelectorAll(".ds-life-track svg")
          .map((s) => s.getAttribute("aria-label")).join(" | ");
        const months = box("Counter, month by month").textContent;
        await row("blue apron");
        return { bars, months, panel: panel() };"""
    )
    said = "Replaced by you, the operator"
    for part in ("bars", "months", "panel"):
        assert said in out[part], part
    assert "Removed by you, the operatorDirective" not in out["months"]
    assert "Wear the blue apron.Removed by you, the operator" not in out["months"]
    assert "Replaced by a newer note" not in out["panel"]


def test_the_panels_retired_list_says_the_same(shop: Shop) -> None:
    out = shop.page(
        """await page.click(page.one('.graph-node[data-scope="g_counter"]')); await idle();
        const heads = page.all(".ds-section-head");
        await page.click(heads.find((b) => b.textContent.startsWith("Retired")));
        await idle();
        return panel();"""
    )
    assert "Replaced by you, the operator" in out
    assert "Replaced by an agent of Counter" in out
    assert "Retired" in out


def test_the_settings_table_stacks_on_a_phone() -> None:
    """The fake DOM lays nothing out, so the rule is read; the width was measured in Chrome."""
    css = Path(UI, "atlas.css").read_text("utf-8")
    phone = css.split("@media (max-width: 600px) {\n  .ds-settings", 1)[1].split("\n}\n", 1)[0]
    assert ".ds-settings .ds-table td { display: block;" in ".ds-settings" + phone
    assert 'content: "Default: "' in phone
