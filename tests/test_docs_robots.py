"""The docs site has no robots.txt while it lives under a path (#327).

A crawler reads robots.txt only at a domain's root, so one under ``/Strata/`` would never be read
and would only look as if it did something. This checks the ways a file could get into the site.
"""

from __future__ import annotations

import importlib
import runpy
import sys
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEBSITE = ROOT / "website"

pytestmark = pytest.mark.skipif(
    not (WEBSITE / "docs_build.py").exists(), reason="website/ is not shipped in the sdist"
)


def _load(name: str):
    if str(WEBSITE) not in sys.path:
        sys.path.insert(0, str(WEBSITE))
    return importlib.import_module(name)


@pytest.fixture(scope="module")
def build():
    build = _load("docs_build")
    if not urlsplit(build.SITE_URL).path.strip("/"):
        pytest.skip("the site is at its domain's root, where a robots.txt works")
    return build


def test_no_robots_txt_is_among_the_files_the_site_is_built_from(build) -> None:
    conf = runpy.run_path(str(WEBSITE / "conf.py"))
    extra = [WEBSITE / path for path in conf.get("html_extra_path", [])]
    found = [
        path
        for folder in [WEBSITE, *extra]
        for path in [folder, *folder.rglob("*")]
        if path.name == "robots.txt" and build.BUILD not in path.parents
    ]
    assert found == []


def test_the_build_adds_no_robots_txt(build, tmp_path) -> None:
    build.finish(tmp_path, *build.make_pages(), "https://example.test/Strata/9.9.9")
    assert list(tmp_path.rglob("robots.txt")) == []


def test_deploy_publishes_no_robots_txt_even_from_a_build_that_has_one(tmp_path) -> None:
    site = tmp_path / "site"
    (site / "reference").mkdir(parents=True)
    for name in ("index.html", "robots.txt", "reference/robots.txt"):
        (site / name).write_text("<html><head></head></html>", encoding="utf-8")
    pages = tmp_path / "pages"
    _load("docs_versions").deploy(site, pages, "9.9.9", "https://example.test/Strata")
    assert (pages / "9.9.9" / "index.html").is_file()
    assert list(pages.rglob("robots.txt")) == []


def test_the_docs_workflow_text_does_not_name_robots_txt(build) -> None:
    """The publish job runs shell steps around deploy; those can't run here, so read their text."""
    workflow = ROOT / ".github" / "workflows" / "docs.yml"
    assert "robots.txt" not in workflow.read_text(encoding="utf-8")
