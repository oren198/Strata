"""S18: a scope with accepted notes and no summary file is not said to have no memory."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from strata.settings import get_settings
from tests.test_126_s6a_attention import _note
from tests.test_126_s9_history_page import _open
from tests.v121_126_support import World

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def test_accepted_notes_without_a_summary_file_read_no_summary_yet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World(tmp_path)
    _note(world, "c_web", "w", decision="accept_as_context")
    world.close()

    for served in _open(tmp_path, monkeypatch):
        rows = served.page(
            """await press("Health");
            return page.all('[data-section="freshness"] tbody tr').map(
              (tr) => tr.querySelectorAll("td").map((td) => td.textContent.trim()));"""
        )
    get_settings.cache_clear()

    states = {row[0]: row[3] for row in rows}
    assert states == {"Web": "No summary yet", "Org": "Fresh", "Api": "No memory yet"}
