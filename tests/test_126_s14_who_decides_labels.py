"""S14 item 3: 'Who decides' capitalises Auto, Supervised, Manual while sending lowercase values."""

from __future__ import annotations

import shutil

import pytest

from tests.test_126_s12b_forms import _run

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def test_who_decides_capitalises_labels_and_lines_but_sends_lowercase_values() -> None:
    out = _run(
        """
        await open(null, "automation");
        const labels = page.all('dialog [data-field="level"] button')
          .map((b) => b.textContent);
        const active = page.all('dialog button[aria-pressed="true"]')
          .map((b) => b.textContent);
        const text = page.text("dialog");

        await pick("level", "Auto");
        await submit();
        await page.until(() => posted.length === 1, "the check");
        await submit();
        await page.until(() => page.all("dialog").length === 0, "closing");

        return { labels, active, text, posted };
        """
    )

    assert out["labels"] == ["Auto", "Supervised", "Manual"]
    assert out["active"] == ["Manual"]
    for line in (
        "Auto: Nothing is held.",
        "Supervised: A retire or a supersede is held for you; an addition still applies.",
        "Manual: Every directive change is held for you.",
    ):
        assert line in out["text"]
    expected = {"change_type": "set_automation", "payload": {"level": "auto"}}
    assert out["posted"] == [["check", expected], ["apply", expected]]
