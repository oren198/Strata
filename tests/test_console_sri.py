"""Every script or stylesheet the Console loads from another site is pinned: an exact version, an
``integrity`` hash (sha384) and ``crossorigin``. No network: the page is only parsed."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import strata

INDEX = Path(strata.__file__).parent / "_ui" / "index.html"
VERSIONED = re.compile(r"/[^/@]+@\d+\.\d+\.\d+/|/[^/]+@\d+\.\d+\.\d+$")


class _External(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.found: list[dict[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in ("script", "link"):
            return
        data = dict(attrs)
        url = data.get("src") or data.get("href") or ""
        if re.match(r"(https?:)?//", url):
            self.found.append({"tag": tag, **data})


def _external() -> list[dict[str, str | None]]:
    parser = _External()
    parser.feed(INDEX.read_text(encoding="utf-8"))
    return parser.found


def test_the_console_loads_some_outside_scripts_so_this_test_checks_something() -> None:
    names = " ".join(str(item.get("src")) for item in _external())
    assert "react" in names and "lucide" in names


def test_every_outside_script_or_stylesheet_has_a_sha384_hash_and_crossorigin() -> None:
    for item in _external():
        url = item.get("src") or item.get("href")
        assert str(item.get("integrity", "")).startswith("sha384-"), url
        assert "crossorigin" in item, url


def test_every_outside_script_or_stylesheet_names_an_exact_version() -> None:
    for item in _external():
        url = str(item.get("src") or item.get("href"))
        assert VERSIONED.search(url), url
