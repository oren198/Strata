"""The docs for agents and search engines (#327): descriptions, plain text, llms.txt, canonicals.

None of these needs Sphinx: a stand-in HTML file per page takes the place of its output. CI's `docs`
job checks the real build (website/docs_checks.py).
"""

from __future__ import annotations

import importlib
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEBSITE = ROOT / "website"
SITE = "https://example.test/Strata/9.9.9"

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
def versions():
    return _load("docs_versions")


@pytest.fixture(scope="module")
def made(build):
    return build.make_pages()


def _stand_in(folder: Path, paths, body: str = "x") -> None:
    for path in paths:
        page = (folder / path).with_suffix(".html")
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(f"<html><head><title>t</title></head><body>{body}</body></html>", "utf-8")


@pytest.fixture
def site(build, made, tmp_path):
    pages, descriptions = made
    _stand_in(tmp_path, pages)
    build.finish(tmp_path, pages, descriptions, SITE)
    return tmp_path


# --- descriptions -----------------------------------------------------------------------------


def test_every_page_has_its_own_description(checks, made) -> None:
    pages, descriptions = made
    assert checks.check_descriptions(pages, descriptions) == []
    assert not [p for p, text in pages.items() if "<!-- description:" in text]


def test_a_page_without_a_description_or_with_a_copied_one_fails(checks) -> None:
    pages = {"a.md": "# A\n", "b.md": "# B\n", "c.md": "# C\n"}
    errors = checks.check_descriptions(pages, {"a.md": "same", "b.md": "same", "c.md": ""})
    assert len(errors) == 2
    assert "b.md and a.md have the same one" in errors[0]
    assert "c.md has none" in errors[1] and "<!-- description: ... -->" in errors[1]


def test_a_description_in_a_code_block_is_text(build) -> None:
    lines = [
        "# A",
        "",
        "<!-- description: Real. -->",
        "",
        "```",
        "<!-- description: No. -->",
        "```",
    ]
    kept, description = build.take_description(lines)
    assert description == "Real."
    assert kept == ["# A", "", "```", "<!-- description: No. -->", "```"]


# --- "Is Strata right for you?" ---------------------------------------------------------------


def test_the_fit_page_is_cut_from_the_readme_and_is_not_repeated_on_the_home_page(made) -> None:
    pages, _ = made
    page = pages["is-strata-right-for-you.md"]
    assert page.startswith("# Is Strata right for you?\n")
    assert "\n## When it doesn't\n" in page
    assert "### When it doesn't" not in pages["index.md"]
    assert "](quick-start.md#quick-start-two-agents-one-memory)" in page
    assert "](is-strata-right-for-you.md)" in pages["index.md"]


def test_a_link_to_a_readme_section_that_is_gone_stops_the_build(build) -> None:
    rewrite = build.link_rewriter(build.split_reference("# Ref\n"), "index.md", {"limits": "x.md"})
    assert rewrite(f"{build.BLOB}README.md#limits") == "x.md"
    with pytest.raises(build.UnknownAnchor, match="#gone"):
        rewrite(f"{build.BLOB}README.md#gone")


def test_every_number_on_the_fit_page_is_stated_elsewhere_in_the_docs() -> None:
    """The page may round nothing and add nothing: its figures are the README's and REFERENCE's."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    start = readme.index("## Is Strata right for you?")
    end = readme.index("## Reference", start)
    page = re.sub(r"\]\([^)]*\)", "]", readme[start:end])
    reference = (ROOT / "REFERENCE.md").read_text(encoding="utf-8")
    elsewhere = " ".join((readme[:start] + readme[end:] + reference).split())
    figures = re.findall(r"\$?\d+(?:\.\d+)*(?: of (?:the )?\d+)?", page)
    assert {"141 of 162", "2 of 93", "6 of 42", "$0.0157", "$0.2139"} <= set(figures)
    for figure in figures:
        assert re.search(rf"(?<![\d.]){re.escape(figure)}(?!\d)", elsewhere), figure


# --- plain text and llms.txt ------------------------------------------------------------------


def test_the_finished_site_passes_its_own_check(checks, made, site) -> None:
    assert checks.check_plain_text(site, made[0], SITE) == []


def test_plain_text_is_ordinary_markdown_with_absolute_links(build) -> None:
    pages = {
        "index.md": "# Home\n",
        "reference/a.md": "\n".join(
            [
                "# A",
                "(kept)=",
                "[b](b.md#x) [home](../index.md) [here](#kept) [out](https://example.test/)",
                "```bash",
                "[b](b.md)",
                "```",
                "```{toctree}",
                ":maxdepth: 1",
                "",
                "b",
                "```",
            ]
        ),
        "reference/b.md": "# B\n",
    }
    text = build.plain_text("reference/a.md", pages, dict.fromkeys(pages, "About."), SITE)
    assert text.splitlines() == [
        "# A",
        '<a id="kept"></a>',
        f"[b]({SITE}/reference/b.md#x) [home]({SITE}/index.md) [here]({SITE}/reference/a.md#kept) "
        "[out](https://example.test/)",
        "```bash",
        "[b](b.md)",
        "```",
        f"- [B]({SITE}/reference/b.md): About.",
    ]


def test_no_plain_text_page_has_sphinx_syntax(made, site) -> None:
    for page in made[0]:
        text = (site / page).read_text(encoding="utf-8")
        assert "{toctree}" not in text, page
        assert not re.search(r"^\([^()\s]+\)=$", text, flags=re.M), page


def test_a_missing_plain_text_page_or_a_broken_index_line_fails(checks, made, site) -> None:
    (site / "quick-start.md").unlink()
    index = site / "llms.txt"
    index.write_text(index.read_text("utf-8") + f"- [Gone]({SITE}/gone.md): x\n", "utf-8")
    errors = checks.check_plain_text(site, made[0], SITE)
    assert "plain text: the build made no quick-start.md (docs_build.finish)." in errors
    assert f"plain text: llms.txt names {SITE}/gone.md, which the site lacks." in errors
    assert f"plain text: llms.txt names {SITE}/quick-start.md, which the site lacks." in errors


def test_a_page_that_the_index_leaves_out_fails(checks, made, site) -> None:
    index = site / "llms.txt"
    lines = index.read_text("utf-8").splitlines(keepends=True)
    index.write_text("".join(x for x in lines if f"{SITE}/security.md" not in x), "utf-8")
    errors = checks.check_plain_text(site, made[0], SITE)
    assert errors == ["plain text: llms.txt lists security.md 0 times, not once."]


def test_a_built_page_names_its_description_and_its_plain_text(site) -> None:
    head = (site / "reference" / "console.html").read_text("utf-8").partition("</head>")[0]
    assert '<meta name="description" content="The optional web view of the memory' in head
    assert '<link rel="alternate" type="text/markdown" href="console.md" />' in head


def test_a_canonical_address_is_not_a_load_but_a_stylesheet_is(checks, tmp_path) -> None:
    (tmp_path / "a.html").write_text(f'<link rel="canonical" href="{SITE}/a.html">', "utf-8")
    assert checks.check_no_loads_from_elsewhere(tmp_path) == []
    (tmp_path / "b.html").write_text(f'<link rel="stylesheet" href="{SITE}/a.css">', "utf-8")
    assert len(checks.check_no_loads_from_elsewhere(tmp_path)) == 1


# --- versions ---------------------------------------------------------------------------------


def _canonical(page: Path) -> list[str]:
    return re.findall(r'<link rel="canonical" href="([^"]*)" />', page.read_text("utf-8"))


def test_each_page_names_the_newest_version_that_has_it(versions, tmp_path) -> None:
    base, pages = "https://example.test/Strata", tmp_path / "pages"
    old, new = tmp_path / "old", tmp_path / "new"
    _stand_in(old, ["index.md", "gone.md", "reference/index.md", "search.md"], "old body")
    _stand_in(new, ["index.md", "added.md", "reference/index.md", "search.md"], "new body")
    for name in versions.ROOT_COPIES:
        (old / name).write_text(f"old {name}", "utf-8")
        (new / name).write_text(f"new {name}", "utf-8")
    versions.deploy(old, pages, "1.25.1", base)
    assert _canonical(pages / "1.25.1" / "index.html") == [f"{base}/1.25.1/"]
    versions.deploy(new, pages, "1.26.0", base)
    # an older version published later doesn't become the one to index
    versions.deploy(old, pages, "1.25.2", base)

    for version in ("1.25.1", "1.25.2", "1.26.0"):
        assert _canonical(pages / version / "index.html") == [f"{base}/1.26.0/"]
        assert _canonical(pages / version / "reference/index.html") == [f"{base}/1.26.0/reference/"]
        assert _canonical(pages / version / "search.html") == []
    assert _canonical(pages / "1.25.1" / "gone.html") == [f"{base}/1.25.2/gone.html"]
    assert _canonical(pages / "1.26.0" / "added.html") == [f"{base}/1.26.0/added.html"]
    for name in versions.ROOT_COPIES:
        assert (pages / name).read_text("utf-8") == f"new {name}"


def test_only_the_canonical_line_of_an_old_page_changes(versions, tmp_path) -> None:
    page = tmp_path / "a.html"
    before = b"<html><head>\r\n<title>\xc3\xa9</title></head>\r\n<body></head> kept</body></html>"
    page.write_bytes(before)
    versions.set_canonical(page, "https://example.test/1/a.html")
    versions.set_canonical(page, "https://example.test/2/a.html")
    after = page.read_bytes()
    line = b'<link rel="canonical" href="https://example.test/2/a.html" />\n'
    assert after.count(line) == 1 and after.replace(line, b"") == before


def _old_style_tree(folder: Path) -> Path:
    """Pages as Sphinx wrote them for 1.25.1: an indented ``</head>`` and no canonical address."""
    for path in ("index", "gone", "reference/index", "reference/console"):
        page = folder / f"{path}.html"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(
            f"<!doctype html>\n<html>\n  <head>\n    <title>{path}</title>\n"
            '    <script src="searchindex.js"></script>\n  \n  </head>\n'
            '  <body data-default-mode="">\n    <pre>  </head></pre>\n  </body>\n</html>\n',
            "utf-8",
        )
    return folder


def _lines(folder: Path) -> dict[str, list[str]]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes().decode("utf-8").splitlines(keepends=True)
        for p in folder.rglob("*")
        if p.is_file()
    }


def test_a_deploy_changes_one_line_of_each_page_of_a_published_version(versions, tmp_path) -> None:
    base, pages = "https://example.test/Strata", tmp_path / "pages"
    old = _old_style_tree(pages / "1.25.1")
    new = _old_style_tree(tmp_path / "new")
    (new / "gone.html").unlink()
    before = _lines(old)

    versions.deploy(new, pages, "1.26.0", base)
    first = _lines(old)
    assert first.keys() == before.keys()
    for path, lines in first.items():
        added = [i for i, line in enumerate(lines) if line.startswith('<link rel="canonical"')]
        assert len(added) == 1, path
        assert lines[: added[0]] + lines[added[0] + 1 :] == before[path], path
        assert lines[added[0] + 1] == "  </head>\n", path

    versions.deploy(new, pages, "1.26.0", base)
    assert _lines(old) == first

    versions.deploy(new, pages, "1.27.0", base)
    for path, lines in _lines(old).items():
        changed = [(a, b) for a, b in zip(first[path], lines, strict=True) if a != b]
        if path == "gone.html":  # no newer version has it, so it keeps naming itself
            assert changed == []
            assert _canonical(old / path) == [f"{base}/1.25.1/gone.html"]
            continue
        address = f"{base}/%s/{path.removesuffix('index.html')}"
        line = f'<link rel="canonical" href="{address}" />\n'
        assert changed == [(line % "1.26.0", line % "1.27.0")], path


@pytest.fixture
def published(versions, tmp_path):
    """A gh-pages checkout with 1.25.1 committed and the deploys of 1.26.0 and 1.27.0 staged."""
    pages = tmp_path / "pages"
    _old_style_tree(pages / "1.25.1")

    def git(*args: str) -> None:
        who = ["-c", "user.name=t", "-c", "user.email=t@example.test", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "-C", str(pages), *who, *args], check=True, capture_output=True)

    git("init", "-q")
    git("config", "core.autocrlf", "false")
    git("add", "-A")
    git("commit", "-q", "-m", "1.25.1")
    new = _old_style_tree(tmp_path / "new")
    for version in ("1.26.0", "1.27.0"):
        versions.deploy(new, pages, version, "https://example.test/Strata")
        git("add", "-A")
        assert versions.check_other_versions(pages, version) == []
        if version == "1.26.0":
            git("commit", "-q", "-m", version)
    return pages, git


def _edit(page: Path) -> None:
    page.write_text(page.read_text("utf-8").replace("  </head>", "</head>", 1), "utf-8")


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda old: _edit(old / "index.html"), "1.25.1/index.html: a line other than"),
        (lambda old: (old / "gone.html").unlink(), "1.25.1/gone.html: added, deleted"),
        (lambda old: (old / "new.html").write_text("x", "utf-8"), "1.25.1/new.html: added"),
        (lambda old: shutil.rmtree(old), "1.25.1/gone.html: added, deleted"),
    ],
    ids=["another line", "a deleted file", "a new file", "a deleted folder"],
)
def test_any_other_change_to_a_published_version_fails(
    versions, published, capsys, change, said
) -> None:
    pages, git = published
    command = ["check", "--pages", str(pages), "--version", "1.27.0"]
    assert versions.main(command) == 0
    change(pages / "1.25.1")
    git("add", "-A")
    assert versions.main(command) == 1
    assert said in capsys.readouterr().out


def test_the_publish_job_checks_published_versions_before_it_commits() -> None:
    workflow = (ROOT / ".github/workflows/docs.yml").read_text(encoding="utf-8")
    add = workflow.index("git add -A\n")
    check = workflow.index("docs_versions.py check --pages . ")
    assert add < check < workflow.index("commit -q -m")


# --- the package details ----------------------------------------------------------------------


def test_the_package_details_parse_and_link_to_the_docs() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    for key in ("keywords", "classifiers"):
        assert project[key] == sorted(set(project[key])), key
    assert all(" :: " in classifier for classifier in project["classifiers"])
    urls = project["urls"]
    assert urls["Documentation"] == _load("docs_build").SITE_URL + "/"
    assert urls["Changelog"].endswith("/CHANGELOG.md") and (ROOT / "CHANGELOG.md").is_file()
