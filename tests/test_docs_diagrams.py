"""The concept diagrams in docs/img/: valid SVG, titled, described and self-contained."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DIAGRAMS = sorted((ROOT / "docs" / "img").glob("concept-*.svg"))
SVG = "{http://www.w3.org/2000/svg}"

pytestmark = pytest.mark.skipif(not DIAGRAMS, reason="docs/img/ is not shipped in the sdist")


def test_there_are_four_diagrams() -> None:
    assert [p.name for p in DIAGRAMS] == [
        "concept-contribution.svg",
        "concept-perspective.svg",
        "concept-publication.svg",
        "concept-scopes.svg",
    ]


@pytest.mark.parametrize("path", DIAGRAMS, ids=lambda p: p.name)
def test_a_diagram_has_a_title_a_desc_and_loads_nothing(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    root = ET.fromstring(text)
    assert root.tag == f"{SVG}svg"
    for name in ("title", "desc"):
        element = root.find(f"{SVG}{name}")
        assert element is not None and (element.text or "").strip(), name
    # the XML namespace is a name, not an address anything is fetched from
    rest = text.replace('xmlns="http://www.w3.org/2000/svg"', "")
    assert not re.search(r"https?://|@import|url\((?!#)", rest)
