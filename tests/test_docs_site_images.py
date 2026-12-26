"""The README's pictures on the docs site: the site serves its own copies (1.26).

The README loads them from the repository on GitHub, which the site may not do (it loads nothing
from another host), so the build points the page at a copy from docs/img/. None of these needs
Sphinx.
"""

from __future__ import annotations

import importlib
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEBSITE = ROOT / "website"

pytestmark = pytest.mark.skipif(
    not (WEBSITE / "docs_build.py").exists(), reason="website/ is not shipped in the sdist"
)

RAW = "https://raw.githubusercontent.com/oren198/Strata/v1.26.0/docs/img/"


@pytest.fixture(scope="module")
def build():
    if str(WEBSITE) not in sys.path:
        sys.path.insert(0, str(WEBSITE))
    return importlib.import_module("docs_build")


def test_a_picture_from_the_repository_points_at_the_sites_own_copy(build) -> None:
    reference = build.split_reference("# Ref\n## One\n")
    assert build.link_rewriter(reference, "index.md")(RAW + "demo-1.26.gif") == "img/demo-1.26.gif"
    deeper = build.link_rewriter(reference, "reference/one.md")
    assert deeper(RAW + "demo-1.26.gif") == "../img/demo-1.26.gif"
    # any other address on another host stays as it is
    other = "https://raw.githubusercontent.com/someone/else/main/docs/img/x.png"
    assert build.link_rewriter(reference, "index.md")(other) == other


def test_the_home_page_shows_every_readme_picture_from_the_site(build, tmp_path: Path) -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    shown = re.findall(re.escape(RAW.rsplit("/v", 1)[0]) + r"/[^/]+/docs/img/([^)\s]+)", readme)
    assert shown, "the README shows no picture from docs/img"

    pages = build.generate(tmp_path)
    for name in shown:
        assert f"](img/{name})" in pages["index.md"]
        assert (tmp_path / "img" / name).read_bytes() == (ROOT / "docs/img" / name).read_bytes()
    assert "raw.githubusercontent.com" not in pages["index.md"]


def test_the_plain_text_keeps_the_readmes_address(build, tmp_path: Path) -> None:
    """Plain text loads nothing, so a picture keeps the address the README gives it."""
    pages = build.generate(tmp_path)
    descriptions = dict.fromkeys(pages, "")
    text = build.plain_text("index.md", pages, descriptions, "https://site.example/1.26.0")
    version = build.project_version()
    assert (
        f"](https://raw.githubusercontent.com/oren198/Strata/v{version}/docs/img/demo-1.26.gif)"
        in text
    )
    assert "](https://site.example/1.26.0/img/" not in text
