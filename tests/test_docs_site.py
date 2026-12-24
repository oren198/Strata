"""The docs site (website/): its page list, its link rewriting, and the checks CI runs on it.

None of these needs Sphinx; CI's `docs` job runs the strict build (website/docs_checks.py).
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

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
    return _load("docs_build")


@pytest.fixture(scope="module")
def checks():
    return _load("docs_checks")


@pytest.fixture(scope="module")
def pages(build, tmp_path_factory):
    return build.generate(tmp_path_factory.mktemp("site"))


# --- the page list ----------------------------------------------------------------------------


def test_the_site_has_exactly_the_listed_pages(build, pages) -> None:
    reference = (ROOT / "REFERENCE.md").read_text(encoding="utf-8")
    _, sections = build.split_sections(reference, 2)
    fixed = {
        "index.md",
        "quick-start.md",
        "security.md",
        "reference/index.md",
        "release-notes/index.md",
    }
    assert fixed <= set(pages)
    assert {p for p in pages if p.startswith("reference/")} - {"reference/index.md"} == {
        f"reference/{page.slug}.md" for page in build.split_reference(reference).pages
    }
    assert len(sections) == len([p for p in pages if p.startswith("reference/")]) - 1
    assert set(build.SOURCES.values()) == {
        "README.md",
        "REFERENCE.md",
        "CHANGELOG.md",
        ".github/SECURITY.md",
    }


def test_no_source_is_a_file_that_stays_off_the_site(build) -> None:
    for source in build.SOURCES.values():
        assert not any(source == e or source.startswith(e + "/") for e in build.NEVER_PUBLISHED)


def test_release_notes_start_at_1_25_0_and_older_ones_link_to_the_changelog(build, pages) -> None:
    notes = sorted(
        p for p in pages if p.startswith("release-notes/") and p != "release-notes/index.md"
    )
    assert "release-notes/1.25.0.md" in notes
    assert "release-notes/1.24.1.md" not in notes
    assert "CHANGELOG.md" in pages["release-notes/index.md"]


def test_the_security_page_is_the_repository_policy(pages) -> None:
    policy = (ROOT / ".github/SECURITY.md").read_text(encoding="utf-8")
    assert "private vulnerability reporting" in pages["security.md"]
    assert policy.splitlines()[0] == pages["security.md"].splitlines()[0]
    # its link into REFERENCE.md lands on the site's own page
    assert "reference/console.md#who-can-reach-the-console" in pages["security.md"]


def test_reference_links_become_site_links(pages) -> None:
    home = pages["index.md"]
    assert re.search(r"\]\(reference/[\w-]+\.md#judge-models\)", home)
    assert "blob/main/REFERENCE.md" not in "".join(pages.values())
    # a link to a file that is not on the site stays a GitHub link
    assert "](https://github.com/oren198/Strata/blob/main/docs/evidence/v1.22-chain.md)" in home


# --- anchors ----------------------------------------------------------------------------------


def test_github_anchors_follow_their_heading_to_its_page(build) -> None:
    text = "\n".join(
        [
            "# Ref",
            "## One",
            "### Notes",
            "```bash",
            "## not a heading",
            "```",
            "## Two `code`",
            "### Notes",
            '<a id="kept"></a>',
            "### Notes",
        ]
    )
    reference = build.split_reference(text)
    assert [p.slug for p in reference.pages] == ["one", "two-code"]
    # GitHub numbers duplicates across the file; each site page numbers its own
    assert reference.anchors["notes"] == ("one", "notes")
    assert reference.anchors["notes-1"] == ("two-code", "notes")
    assert reference.anchors["notes-2"] == ("two-code", "notes-1")
    assert reference.anchors["kept"] == ("two-code", "kept")
    assert reference.anchors["two-code"] == ("two-code", "")


def test_an_unknown_reference_anchor_stops_the_build(build) -> None:
    reference = build.split_reference("# Ref\n## One\n")
    rewrite = build.link_rewriter(reference, "index.md")
    assert rewrite("https://github.com/oren198/Strata/blob/main/REFERENCE.md#one") == (
        "reference/one.md"
    )
    with pytest.raises(build.UnknownAnchor, match="#nope"):
        rewrite("https://github.com/oren198/Strata/blob/main/REFERENCE.md#nope")


# --- check 1: coverage -----------------------------------------------------------------------


def test_coverage_names_what_is_missing_and_where_to_add_it(checks) -> None:
    reference = (
        "Run `strata doctor`.\n\n`strata fleet add-scope`, `reparent`.\n\n`strata_read`, `a_b`"
    )
    errors = checks.check_coverage(
        reference,
        commands=[["doctor"], ["fleet", "add-scope"], ["fleet", "reparent"], ["fleet", "reemit"]],
        tools=["strata_read", "strata_publish"],
        setting_names=["a_b", "c_d"],
        known=set(),
    )
    assert len(errors) == 3
    assert "`strata fleet reemit`" in errors[0] and "src/strata/__main__.py" in errors[0]
    assert "`strata_publish`" in errors[1] and "REFERENCE.md" in errors[1]
    assert "`c_d`" in errors[2] and "Memory settings" in errors[2]


def test_a_known_gap_passes_until_it_is_documented(checks) -> None:
    gap = checks.Item("cli", "status")
    assert checks.check_coverage("", [["status"]], [], [], known={gap}) == []
    stale = checks.check_coverage("`strata status`", [["status"]], [], [], known={gap})
    assert len(stale) == 1 and "Delete that line from website/known-gaps.txt" in stale[0]


def test_the_code_and_reference_agree_apart_from_the_known_gaps(checks) -> None:
    assert checks.check_coverage() == []


# --- check 2: the version has release notes ---------------------------------------------------


def test_the_version_needs_a_changelog_section(checks) -> None:
    errors = checks.check_version("9.9.9", "# Changelog\n\n## 1.25.0 (2026-12-23)\n\nx\n")
    assert len(errors) == 1 and '"## Unreleased"' in errors[0] and "9.9.9" in errors[0]
    assert checks.check_version("9.9.9", "# Changelog\n\n## Unreleased\n\nx\n") == []
    assert checks.check_version("9.9.9", "# Changelog\n\n## 9.9.9 (2027-01-01)\n\nx\n") == []


def test_the_version_needs_a_release_notes_page(checks) -> None:
    changelog = "# Changelog\n\n## 9.9.9 (2027-01-01)\n\nx\n"
    assert checks.check_version("9.9.9", changelog, pages={"release-notes/9.9.9.md": ""}) == []
    errors = checks.check_version("9.9.9", changelog, pages={})
    assert len(errors) == 1 and "release-notes/9.9.9" in errors[0]


def test_the_current_version_passes(checks, pages) -> None:
    assert checks.check_version(pages=pages) == []


# --- check 3: links, files kept off the site, nothing loaded from elsewhere ------------------


def test_a_page_with_text_from_an_excluded_file_fails(checks, tmp_path) -> None:
    (tmp_path / "docs" / "adr").mkdir(parents=True)
    secret = "This decision record is internal and its exact sentence must stay off the site."
    (tmp_path / "docs" / "adr" / "0001.md").write_text(f"# ADR\n\n{secret}\n", encoding="utf-8")
    errors = checks.check_kept_off_the_site({"index.md": f"# Home\n\n{secret}\n"}, {}, tmp_path)
    assert len(errors) == 1 and "docs/adr/0001.md" in errors[0]
    errors = checks.check_kept_off_the_site({}, {"x": "docs/evidence/a.md"}, tmp_path)
    assert len(errors) == 1 and "Remove it from SOURCES" in errors[0]


def test_the_real_pages_carry_nothing_from_the_excluded_files(checks, pages) -> None:
    assert checks.check_kept_off_the_site(pages) == []


def test_sphinx_cache_in_the_site_folder_fails(build, checks, tmp_path) -> None:
    assert build.DOCTREES.parent == build.HTML.parent  # beside the site, not inside it
    _html(tmp_path / "index.html", "<h1>Home</h1>")
    assert checks.check_kept_off_the_site({"index.md": "# Home\n"}, {}, tmp_path, tmp_path) == []
    (tmp_path / ".doctrees").mkdir()
    (tmp_path / ".doctrees" / "index.doctree").write_bytes(b"x")
    errors = checks.check_kept_off_the_site({"index.md": "# Home\n"}, {}, tmp_path, tmp_path)
    assert len(errors) == 1 and "Sphinx's cache (.doctrees)" in errors[0]


def _html(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"<html><head></head><body>{body}</body></html>", encoding="utf-8")


def test_a_broken_link_or_anchor_fails(checks, tmp_path) -> None:
    _html(tmp_path / "index.html", '<a href="a.html#there">ok</a><a href="b.html">gone</a>')
    _html(tmp_path / "a.html", '<h1 id="there">A</h1><a href="index.html#nope">bad</a>')
    errors = checks.check_links(tmp_path)
    assert len(errors) == 2
    assert any("b.html, which is not a page" in e for e in errors)
    assert any("has no #nope" in e for e in errors)


def test_anything_loaded_from_another_host_fails(checks, tmp_path) -> None:
    _html(tmp_path / "index.html", '<script src="https://cdn.example/x.js"></script>')
    (tmp_path / "s.css").write_text("@font-face{src:url(https://fonts.example/f.woff2)}")
    _html(tmp_path / "ok.html", '<link rel="stylesheet" href="_static/x.css"><img src="data:x">')
    errors = checks.check_no_loads_from_elsewhere(tmp_path)
    assert len(errors) == 2


# --- versions ---------------------------------------------------------------------------------


def test_each_version_gets_its_own_folder_and_the_newest_is_the_default(tmp_path) -> None:
    versions = _load("docs_versions")
    site = tmp_path / "site"
    _html(site / "index.html", "v")
    pages = tmp_path / "pages"
    versions.deploy(site, pages, "1.25.0", "https://example.test/Strata/")
    versions.deploy(site, pages, "1.26.0", "https://example.test/Strata")
    assert versions.deploy(site, pages, "1.25.1", "https://example.test/Strata") == [
        "1.26.0",
        "1.25.1",
        "1.25.0",
    ]
    listed = json.loads((pages / "versions.json").read_text(encoding="utf-8"))
    assert listed[0] == {
        "name": "1.26.0 (latest)",
        "version": "1.26.0",
        "url": "https://example.test/Strata/1.26.0/",
        "preferred": True,
    }
    assert 'url=1.26.0/"' in (pages / "index.html").read_text(encoding="utf-8")
    assert (pages / ".nojekyll").exists() and (pages / "1.25.0" / "index.html").exists()
    with pytest.raises(ValueError):
        versions.deploy(site, pages, "latest", "https://example.test")


# --- packaging -------------------------------------------------------------------------------


@pytest.mark.skipif(
    importlib.util.find_spec("build") is None or importlib.util.find_spec("hatchling") is None,
    reason="needs the build and hatchling packages (the build runs without isolation, offline)",
)
def test_a_built_sdist_holds_no_website_path(tmp_path: Path) -> None:
    work = tmp_path / "tree"
    (work / "src" / "strata").mkdir(parents=True)
    for name in ("pyproject.toml", "README.md", "LICENSE"):
        if (ROOT / name).exists():
            shutil.copy(ROOT / name, work / name)
    (work / "src" / "strata" / "__init__.py").write_text('__version__ = "0"\n', encoding="utf-8")
    (work / "website").mkdir()
    (work / "website" / "conf.py").write_text("x = 1\n", encoding="utf-8")
    out = tmp_path / "dist"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "build",
            "--sdist",
            "--no-isolation",
            "--outdir",
            str(out),
            str(work),
        ],
        check=True,
        capture_output=True,
    )
    (archive,) = out.glob("*.tar.gz")
    with tarfile.open(archive) as tar:
        names = [n.split("/", 1)[1] for n in tar.getnames() if "/" in n]
    assert "src/strata/__init__.py" in names
    assert not [n for n in names if n.startswith("website")]
