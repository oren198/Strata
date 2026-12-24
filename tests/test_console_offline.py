"""The Console works without internet access (issue #293): it ships its third-party libraries and
names no outside address.

No network and no judge calls: the files are only read, and the wheel is built without isolation.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import re
import shutil
import subprocess
import sys
import zipfile
from html.parser import HTMLParser
from pathlib import Path

import pytest

import strata
from tests.test_console_sri import _External

ROOT = Path(__file__).resolve().parent.parent
UI = Path(strata.__file__).resolve().parent / "_ui"
VENDOR = UI / "vendor"

VENDORED = {
    "react.production.min.js": "react.txt",
    "react-dom.production.min.js": "react-dom.txt",
    "babel.min.js": "babel-standalone.txt",
    "lucide.min.js": "lucide.txt",
}

# The Console's own default address, and two XML namespace names (never fetched).
ALLOWED = {
    "http://127.0.0.1:8000",
    "http://www.w3.org/1999/xhtml",
    "http://www.w3.org/2000/svg",
}
ADDRESS = re.compile(r"https?://[^\s\"'`<>()\\]*", re.IGNORECASE)
# An address that leaves out the scheme (//host/path) where a page or a stylesheet loads a file.
NO_SCHEME = re.compile(r"(?:(?:src|href)\s*=\s*|url\(\s*|@import\s+)[\"']?//", re.IGNORECASE)


class _Loads(HTMLParser):
    """Every script and stylesheet a page loads, as (address, integrity)."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list[tuple[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        data = dict(attrs)
        url = {"script": data.get("src"), "link": data.get("href")}.get(tag)
        if url:
            self.found.append((url, data.get("integrity")))


def _loads() -> list[tuple[str, str | None]]:
    parser = _Loads()
    parser.feed((UI / "index.html").read_text(encoding="utf-8"))
    return parser.found


def _outside_addresses(text: str) -> list[str]:
    found = [a for a in ADDRESS.findall(text) if a.rstrip("/.,;") not in ALLOWED]
    return found + NO_SCHEME.findall(text)


def _own_files() -> list[Path]:
    return sorted(p for p in UI.rglob("*") if p.is_file() and VENDOR not in p.parents)


@pytest.mark.parametrize(
    "text",
    [
        '<script src="https://unpkg.com/react@18.3.1/umd/react.production.min.js">',
        '@import url("https://fonts.googleapis.com/css2?family=Inter+Tight");',
        "fetch('HTTP://example.com')",
        "http://127.0.0.1:8000.example.com/",
        "http://www.w3.org/other",
        '<script src="//unpkg.com/react">',
        "background: url(//example.com/a.png)",
    ],
)
def test_the_address_check_finds_an_outside_address(text: str) -> None:
    assert _outside_addresses(text)


@pytest.mark.parametrize("text", [*sorted(ALLOWED), "http://127.0.0.1:8000/", "// a comment"])
def test_the_address_check_lets_the_allowed_ones_through(text: str) -> None:
    assert _outside_addresses(text) == []


def test_no_console_file_names_an_outside_address() -> None:
    files = _own_files()
    assert {"index.html", "atlas.css", "store.js", "app.jsx"} <= {p.name for p in files}
    found = {
        p.relative_to(UI).as_posix(): hits
        for p in files
        if (hits := _outside_addresses(p.read_text(encoding="utf-8")))
    }
    assert found == {}


def test_the_pinning_tests_would_find_an_outside_script_and_stylesheet() -> None:
    """The page loads nothing from outside, so ``test_console_sri.py`` has nothing to check in it.
    Its parser must still find both kinds, or those tests would pass whatever the page loads."""
    parser = _External()
    parser.feed(
        """<html><head>
        <link rel="stylesheet" href="own.css" />
        <link rel="stylesheet" href="https://cdn.example/a@1.2.3/a.css" />
        <script src="vendor/own.js"></script>
        <script src="https://cdn.example/b@4.5.6/b.js"></script>
        </head></html>"""
    )
    found = [(item["tag"], item.get("src") or item.get("href")) for item in parser.found]
    assert found == [
        ("link", "https://cdn.example/a@1.2.3/a.css"),
        ("script", "https://cdn.example/b@4.5.6/b.js"),
    ]


def test_every_script_and_stylesheet_in_the_page_is_in_the_package() -> None:
    urls = [url for url, _ in _loads()]
    assert "atlas.css" in urls and "app.jsx" in urls
    assert {f"vendor/{name}" for name in VENDORED} <= set(urls)
    missing = [url for url in urls if not (UI / url).is_file()]
    assert missing == []


def test_each_vendored_script_matches_its_integrity_hash() -> None:
    """A browser refuses a script whose bytes differ from its hash; the Console would be blank."""
    pinned = {url: integrity for url, integrity in _loads() if url.startswith("vendor/")}
    actual = {
        f"vendor/{name}": "sha384-"
        + base64.b64encode(hashlib.sha384((VENDOR / name).read_bytes()).digest()).decode()
        for name in VENDORED
    }
    assert pinned == actual


def test_each_vendored_script_has_its_licence_text() -> None:
    assert {p.name for p in VENDOR.glob("*.js")} == set(VENDORED)
    for licence in VENDORED.values():
        text = (VENDOR / "LICENSES" / licence).read_text(encoding="utf-8")
        assert "Copyright (c)" in text and "Permission" in text, licence


@pytest.mark.skipif(
    importlib.util.find_spec("build") is None or importlib.util.find_spec("hatchling") is None,
    reason="needs the build and hatchling packages (the build runs without isolation, offline)",
)
def test_a_built_wheel_holds_the_vendored_scripts_and_licences(tmp_path: Path) -> None:
    """Build a real wheel from a copy of the packaging files plus the Console."""
    work = tmp_path / "tree"
    package = work / "src" / "strata"
    package.mkdir(parents=True)
    for name in ("pyproject.toml", "README.md", "LICENSE", ".gitignore"):
        if (ROOT / name).exists():
            shutil.copy(ROOT / name, work / name)
    (package / "__init__.py").write_text('__version__ = "0"\n', encoding="utf-8")
    shutil.copytree(UI, package / "_ui")
    out = tmp_path / "dist"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "build",
            "--wheel",
            "--no-isolation",
            "--outdir",
            str(out),
            str(work),
        ],
        check=True,
        capture_output=True,
    )
    (archive,) = out.glob("*.whl")
    with zipfile.ZipFile(archive) as wheel:
        for path in [*VENDORED, *(f"LICENSES/{name}" for name in VENDORED.values())]:
            packed = wheel.read(f"strata/_ui/vendor/{path}")
            assert packed == (VENDOR / path).read_bytes(), path
