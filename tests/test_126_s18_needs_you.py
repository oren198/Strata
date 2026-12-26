"""S18, B2: Needs you with hundreds of items, on the served app's own /attention answer."""

from __future__ import annotations

import shutil
from collections.abc import Iterator

import pytest

from strata.settings import get_settings
from tests.test_126_s6a_attention import _note
from tests.test_126_s9_history_page import Shop, _open
from tests.v121_126_support import World

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

OPEN = """await page.click(page.one(".shell-top .ds-needs-you")); await idle();
  const shown = (i) => page.all(".ds-needs-page .ds-section")[i].querySelectorAll("[data-item]");
  const chips = (label) => page.one(`.ds-needs-page [aria-label="${label}"]`)
    .querySelectorAll("button");
  const pick = async (label, words) => { await page.click(
    chips(label).find((b) => b.textContent.startsWith(words))); await idle(); };
"""


@pytest.fixture(scope="module")
def shop(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Shop]:
    """454 notes the judge failed on, in two scopes, and 8 held for the operator."""
    root = tmp_path_factory.mktemp("many")
    world = World(root)
    for n in range(454):
        scope = "g_web" if n < 400 else "g_api"
        _note(world, f"c_f{n}", f"failed {n}", scope=scope)
        world.store.record_judgment_attempt(
            contribution_id=f"c_f{n}", error_class="APIError", outcome="judge_failed"
        )
    for n in range(8):
        _note(world, f"c_h{n}", f"held {n}", decision="accept_as_context")
        world.store._conn.execute(
            "UPDATE judgments SET disposition = 'held' WHERE contribution_id = ?", (f"c_h{n}",)
        )
    world.store._conn.commit()
    world.close()
    with pytest.MonkeyPatch.context() as monkeypatch:
        yield from _open(root, monkeypatch)
    get_settings.cache_clear()


def _groups(shop: Shop) -> dict[str, int]:
    items = shop.http.get("/attention").json()["items"]
    return {g: sum(i["group"] == g for i in items) for g in ("fault", "waiting")}


def test_the_world_is_as_large_as_it_says(shop: Shop) -> None:
    assert _groups(shop) == {"fault": 454, "waiting": 8}


def test_each_section_shows_ten_and_loads_ten_more(shop: Shop) -> None:
    out = shop.page(
        OPEN
        + """const first = [shown(0).length, shown(1).length];
        await press("Load more");
        return { first, then: shown(0).length, titles: page.all(".ds-section-head")
          .map((b) => b.textContent) };"""
    )
    assert out["first"] == [10, 8]
    assert out["then"] == 20
    assert "Faults454" in out["titles"][0] and "Waiting for you8" in out["titles"][1]


def test_one_click_reaches_what_waits(shop: Shop) -> None:
    out = shop.page(
        OPEN
        + """const jump = page.one(".ds-needs-jump");
        const words = jump.textContent;
        await page.click(jump);
        const section = page.all(".ds-needs-page .ds-section")[1];
        return { words, there: !!(section.scrolledTo || section.parentNode.scrolledTo) };"""
    )
    assert out == {"words": "Waiting for you 8", "there": True}


def test_the_chips_filter_by_scope_and_by_kind(shop: Shop) -> None:
    out = shop.page(
        OPEN
        + r"""const scopes = chips("Scope").map((b) => b.textContent);
        const kinds = chips("Kind").map((b) => b.textContent);
        await pick("Scope", "Api");
        const api = [page.all(".ds-section-head").map((b) => b.textContent.replace(/[^\w]+$/, "")),
          shown(0).length];
        await pick("Scope", "All"); await pick("Kind", "Held for review");
        const held = page.all("[data-item]").map((n) => n.getAttribute("data-item"));
        return { scopes, kinds, api, held };"""
    )
    assert out["scopes"] == ["All scopes", "Web 408", "Api 54"]
    assert out["kinds"] == ["All kinds", "Judge failed 454", "Held for review 8"]
    assert out["api"] == [["Faults54"], 10]
    assert out["held"] == ["held"] * 8
