"""S18: with more than 8 scopes the scope chips fold into "Filter by scope (N)"."""

from __future__ import annotations

import shutil

import pytest
import yaml

from strata.settings import get_settings
from tests import test_126_s9_history_page as harness
from tests.test_126_s6a_attention import _note
from tests.test_126_s9_history_page import _open
from tests.test_console_graph_shell import UI
from tests.v121_126_support import World

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

NEEDS = """await page.click(page.one(".shell-top .ds-needs-you")); await idle();
  const root = ".ds-needs-page";
  const toggle = () => page.all(`${root} .ds-pick-toggle`);
"""


def _shop(tmp_path_factory: pytest.TempPathFactory, scopes: list[str]):
    """One note the judge failed on in each scope."""
    root = tmp_path_factory.mktemp("chips")
    world = World(root)
    fleet = yaml.safe_load((root / "fleet.yaml").read_text(encoding="utf-8"))
    for scope in scopes:
        fleet["scopes"].append({"id": scope, "name": scope, "stratum_id": "L1"})
        fleet["edges"].append({"from": scope, "to": "g_org"})
    (root / "fleet.yaml").write_text(yaml.safe_dump(fleet), encoding="utf-8")
    for n, scope in enumerate(scopes):
        _note(world, f"c_f{n}", f"failed {n}", scope=scope)
        world.store.record_judgment_attempt(
            contribution_id=f"c_f{n}", error_class="APIError", outcome="judge_failed"
        )
    world.close()
    with pytest.MonkeyPatch.context() as monkeypatch:
        # the shared harness waits for the three scopes of its own world
        any_size = harness.PAGE.replace('".graph-node").length === 3', '".graph-node").length >= 3')
        assert '".graph-node").length >= 3' in any_size
        monkeypatch.setattr(harness, "PAGE", any_size)
        yield from _open(root, monkeypatch)
    get_settings.cache_clear()


@pytest.fixture(scope="module")
def nine(tmp_path_factory: pytest.TempPathFactory):
    yield from _shop(tmp_path_factory, [f"g_s{n}" for n in range(9)])


@pytest.fixture(scope="module")
def eight(tmp_path_factory: pytest.TempPathFactory):
    yield from _shop(tmp_path_factory, [f"g_s{n}" for n in range(8)])


def test_eight_scopes_keep_their_chips(eight) -> None:
    out = eight.page(
        NEEDS
        + """return { toggles: toggle().length,
          chips: page.all(`${root} [aria-label="Scope"] button`).length };"""
    )
    assert out == {"toggles": 0, "chips": 9}


def test_nine_scopes_fold_into_the_searchable_list(nine) -> None:
    out = nine.page(
        NEEDS
        + """const words = toggle()[0].textContent;
        const before = page.all(`${root} [aria-label="Scope"] button`).length;
        await page.click(toggle()[0]); await idle();
        const listed = page.all(`${root} .ds-pick-list button`);
        const rows = listed.length;
        await page.click(listed[1]); await idle();
        return { words, before, rows, after: page.all("[data-item]").length };"""
    )
    assert out == {"words": "Filter by scope (9)", "before": 0, "rows": 10, "after": 1}


def test_history_and_health_use_the_same_folding_filter() -> None:
    for name in ("needs-you.jsx", "history.jsx", "health.jsx"):
        assert "<DS.ScopeChips" in (UI / name).read_text(encoding="utf-8"), name


def test_the_jump_link_and_the_filters_are_spaced_with_the_tokens() -> None:
    css = (UI / "atlas.css").read_text(encoding="utf-8")
    rule = css.split(".ds-needs-filters {", 1)[1].split("}", 1)[0]
    assert "gap: var(--sp-" in rule and "margin" in rule
