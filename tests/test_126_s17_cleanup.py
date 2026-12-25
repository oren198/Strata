"""S17: the pages that were replaced are gone, with every route into them."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_console_graph_shell import UI

GONE = ["freshness.jsx", "judge-usage.jsx", "declines.jsx"]
NAMES = [
    "FreshnessView",
    "ScopeHealthStrip",
    "SessionOutcomes",
    "JudgeUsageView",
    "fetchJudgeUsage",
    "DeclinesView",
    "ScopesRail",
    "EarlierPages",
    "Earlier pages",
    "shell-menu",
    "IconBtn, Tag",
    "function Tag(",
    "scope-health-strip",
    "pulse-",
]


@pytest.mark.parametrize("name", GONE)
def test_the_replaced_page_is_not_shipped(name: str) -> None:
    assert not Path(UI, name).exists()


def test_nothing_left_leads_to_them() -> None:
    files = [p for p in Path(UI).iterdir() if p.suffix in (".jsx", ".js", ".html", ".css")]
    found = [(p.name, n) for p in files for n in GONE + NAMES if n in p.read_text("utf-8")]
    assert found == []
