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


def test_neither_the_build_nor_the_publish_step_adds_a_robots_txt(build, tmp_path) -> None:
    build.finish(tmp_path, *build.make_pages(), "https://example.test/Strata/9.9.9")
    assert list(tmp_path.rglob("robots.txt")) == []
    assert "robots.txt" not in _load("docs_versions").ROOT_COPIES
    workflow = ROOT / ".github" / "workflows" / "docs.yml"
    assert "robots.txt" not in workflow.read_text(encoding="utf-8")
