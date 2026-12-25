"""S16: the History page's dates, words, links and labels, on the engine's own answers."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from tests.test_126_s9_history_page import Shop, shop  # noqa: F401
from tests.test_console_graph_shell import UI

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def test_dates_are_formatted_in_one_place() -> None:
    for name in ("ds.jsx", "history.jsx"):
        assert "toLocaleDateString" not in Path(UI, name).read_text("utf-8"), name


def test_a_directives_bar_says_the_exact_time(shop: Shop) -> None:  # noqa: F811
    titles = shop.history(
        """await chip("Counter");
        return box("Life of Counter").querySelectorAll(".ds-life-track svg title")
          .map((t) => t.textContent);"""
    )
    assert any(re.search(r"Apr 1, 2026, 8:00:00", t) for t in titles), titles


def test_a_judge_that_did_not_answer_is_said_in_plain_words(shop: Shop) -> None:  # noqa: F811
    out = shop.history(
        """const rows = () => cells().map((c) => c[4]);
        const why = cells().find((c) => c[3].includes("at noon."))[4];
        await row("at noon.");
        return { why, panel: panel() };"""
    )
    assert "The judge didn't answer in time; the note waits to be judged again." in out["why"]
    assert "APITimeoutError" not in out["why"]
    assert "APITimeoutError" in out["panel"]


def test_what_a_note_replaced_is_a_link(shop: Shop) -> None:  # noqa: F811
    out = shop.history(
        """await chip("Counter");
        const link = box("Counter, month by month").querySelectorAll("button")
          .find((b) => b.textContent === "c_rye2");
        await page.click(link); await idle();
        return panel();"""
    )
    assert "Rye bread costs five." in out


def test_no_quiet_sessions_line_when_there_are_none(shop: Shop) -> None:  # noqa: F811
    out = shop.history('await chip("Counter"); return list();')
    assert "Separately:" not in out


def test_two_bars_of_one_subject_can_be_told_apart(shop: Shop) -> None:  # noqa: F811
    out = shop.history(
        """await chip("Counter"); await press("Show all 12");
        return box("Life of Counter").querySelectorAll(".ds-life-track svg")
          .map((s) => s.getAttribute("aria-label")).filter((l) => l);"""
    )
    labels = [label.rsplit(": ", 1)[0] for label in out]
    assert len(labels) == len(set(labels)), labels
    assert "cakes · Wrap cakes in foil." in labels
