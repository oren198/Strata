"""Generate the docs site's pages from the repository's own Markdown, then build it with Sphinx.

    python website/docs_build.py                 # generate pages and build HTML strictly
    python website/docs_build.py --generate-only # write the Markdown pages only

The site never has text of its own about Strata: every page is cut from a file listed in
``SOURCES``. That list is the whole page list; a file that isn't in it never reaches the site
(``NEVER_PUBLISHED`` is checked by ``website/docs_checks.py``). Output goes to ``website/_build/``,
which is git-ignored.

Beside the HTML, ``finish`` writes the same pages for agents and search engines: each page as plain
Markdown at its own address with ``.md``, ``llms.txt`` (one line per page), ``llms-full.txt`` (every
page in one file) and ``sitemap.xml``. A page's description is the ``<!-- description: ... -->``
comment under its heading in the source file, which GitHub and PyPI don't show.
There is no ``robots.txt``: a crawler reads one only at a domain's root, and this is a project site
under ``/Strata/``, so one here would never be read.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from posixpath import dirname, join, normpath

sys.path.insert(0, str(Path(__file__).resolve().parent))

from docs_generate import (  # noqa: E402  (next to this file)
    CLI_PAGE,
    GENERATED_PAGES,
    MCP_PAGE,
    SETTINGS_PAGE,
    generated_pages,
)
from docs_versions import add_to_head, page_address  # noqa: E402  (next to this file)

ROOT = Path(__file__).resolve().parent.parent
WEBSITE = ROOT / "website"
BUILD = WEBSITE / "_build"
SRC = BUILD / "src"
HTML = BUILD / "html"
# Sphinx's cache lives beside the site, never inside it, so it can never be published.
DOCTREES = BUILD / "doctrees"

REPO_URL = "https://github.com/oren198/Strata"
BLOB = f"{REPO_URL}/blob/main/"
#: Where the published site lives; STRATA_DOCS_BASE_URL (set by the publish workflow) overrides it.
SITE_URL = "https://oren198.github.io/Strata"

#: The explicit page list: the only repository files the site reads.
SOURCES = {
    "readme": "README.md",
    "reference": "REFERENCE.md",
    "changelog": "CHANGELOG.md",
    "security": ".github/SECURITY.md",
}

#: Paths that must never reach the site, whatever links to them.
NEVER_PUBLISHED = (
    "docs/plans",
    "docs/evidence",
    "docs/adr",
    "docs/releasing.md",
    "AGENTS.md",
    ".claude",
)

#: The README section that is a page of its own, and that page's path.
FIT_SECTION = "Is Strata right for you?"
FIT_PAGE = "is-strata-right-for-you.md"

#: The README sections that make the quick start page; the rest of the README is the home page.
QUICK_START_SECTIONS = (
    "Install and run",
    "Quick start: two agents, one memory",
    "Troubleshooting",
)

#: The first version with its own release notes page; older ones link to CHANGELOG.md.
FIRST_RELEASE_NOTES = (1, 25, 0)

_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^(#{1,6}) (.+?)\s*$")
_RAW_ANCHOR = re.compile(r'^<a id="([^"]+)"></a>\s*$')
_TARGET = re.compile(r"^\(([^()\s]+)\)=$")
_DESCRIPTION = re.compile(r"^<!-- description: (.+?) -->\s*$")
_LINK = re.compile(r"\]\(([^)\s]+)\)")
#: A picture the README loads from the repository on GitHub. The site serves its own copy: it
#: loads nothing from another host.
RAW = "https://raw.githubusercontent.com/oren198/Strata"
_REPO_IMAGE = re.compile(re.escape(RAW) + r"/[^/\s)]+/docs/img/([^/\s)]+)")
#: Where a page names its own copy (``img/<file>``, under the site's source folder).
_SITE_IMAGE = re.compile(r"\]\((?:\.\./)*img/([^/\s)]+)\)")
_VERSION_HEADING = re.compile(r"^(\d+)\.(\d+)\.(\d+)\b")


# ---------------------------------------------------------------------------
# Markdown helpers
# ---------------------------------------------------------------------------


def outside_fences(lines: list[str]) -> list[bool]:
    """For each line, whether it is outside a fenced code block (fence lines count as inside)."""
    result = []
    fence: str | None = None
    for line in lines:
        match = _FENCE.match(line)
        if fence is None and match:
            fence = match.group(1)
            result.append(False)
        elif fence is not None:
            result.append(False)
            if match and match.group(1) == fence and line.strip() == fence:
                fence = None
        else:
            result.append(True)
    return result


def slugify(title: str) -> str:
    """GitHub's heading anchor, as MyST's ``github`` preset computes it from the rendered title."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", title)  # a link renders as its text
    text = text.replace("`", "")
    return re.sub(r"[^\w\u4e00-\u9fff\- ]", "", text.lower().replace(" ", "-"))


def unique(slug: str, seen: set[str]) -> str:
    """GitHub's and MyST's duplicate rule: the second ``x`` is ``x-1``, the third ``x-2``."""
    candidate, i = slug, 1
    while candidate in seen:
        candidate, i = f"{slug}-{i}", i + 1
    seen.add(candidate)
    return candidate


@dataclass
class Section:
    title: str
    lines: list[str] = field(default_factory=list)


def split_sections(text: str, level: int) -> tuple[list[str], list[Section]]:
    """Split *text* at headings of exactly *level*, outside code blocks."""
    lines = text.splitlines()
    preamble: list[str] = []
    sections: list[Section] = []
    for line, prose in zip(lines, outside_fences(lines), strict=True):
        match = _HEADING.match(line) if prose else None
        if match and len(match.group(1)) == level:
            sections.append(Section(match.group(2)))
        elif sections:
            sections[-1].lines.append(line)
        else:
            preamble.append(line)
    return preamble, sections


def shift_headings(lines: list[str], by: int) -> list[str]:
    """Raise every heading outside code blocks by *by* levels (``###`` becomes ``##``)."""
    out = []
    for line, prose in zip(lines, outside_fences(lines), strict=True):
        match = _HEADING.match(line) if prose else None
        if match:
            level = max(1, len(match.group(1)) - by)
            line = f"{'#' * level} {match.group(2)}"
        out.append(line)
    return out


def raw_anchors_to_targets(lines: list[str]) -> list[str]:
    """``<a id="x"></a>`` becomes a MyST target ``(x)=``, so links to it are checked."""
    out = []
    for line, prose in zip(lines, outside_fences(lines), strict=True):
        match = _RAW_ANCHOR.match(line) if prose else None
        out.append(f"({match.group(1)})=" if match else line)
    return out


def rewrite_links(lines: list[str], rewrite) -> list[str]:
    """Apply *rewrite* to every Markdown link target outside code blocks."""
    out = []
    for line, prose in zip(lines, outside_fences(lines), strict=True):
        if prose:
            line = _LINK.sub(lambda m: f"]({rewrite(m.group(1))})", line)
        out.append(line)
    return out


# ---------------------------------------------------------------------------
# The reference split
# ---------------------------------------------------------------------------


@dataclass
class ReferencePage:
    slug: str  # file name without .md
    title: str
    lines: list[str]


@dataclass
class Reference:
    intro: list[str]
    pages: list[ReferencePage]
    #: GitHub anchor in REFERENCE.md -> (page slug, or "" for the index; anchor on that page)
    anchors: dict[str, tuple[str, str]]


def split_reference(text: str) -> Reference:
    """One page per ``## `` section; every GitHub anchor of the file mapped to its new place."""
    intro, sections = split_sections(text, 2)
    pages: list[ReferencePage] = []
    used: set[str] = set()
    for section in sections:
        pages.append(ReferencePage(unique(slugify(section.title), used), section.title, []))

    anchors: dict[str, tuple[str, str]] = {}
    github_seen: set[str] = set()

    def walk(page: str, lines: list[str], page_seen: set[str]) -> None:
        for line, prose in zip(lines, outside_fences(lines), strict=True):
            if not prose:
                continue
            raw = _RAW_ANCHOR.match(line)
            if raw:
                anchors[raw.group(1)] = (page, raw.group(1))
                continue
            match = _HEADING.match(line)
            if match:
                slug = slugify(match.group(2))
                anchors[unique(slug, github_seen)] = (page, unique(slug, page_seen))

    # GitHub numbers duplicates across the whole file, in document order; each page numbers its own.
    index_seen: set[str] = set()
    walk("", [line for line in intro if not line.startswith("# ")], index_seen)
    title_line = next((line for line in intro if line.startswith("# ")), None)
    if title_line:
        anchors[unique(slugify(title_line[2:]), github_seen)] = ("", "")
    for page, section in zip(pages, sections, strict=True):
        page_seen: set[str] = set()
        anchors[unique(slugify(section.title), github_seen)] = (page.slug, "")
        unique(slugify(section.title), page_seen)
        walk(page.slug, section.lines, page_seen)
        page.lines = section.lines
    return Reference(intro, pages, anchors)


# ---------------------------------------------------------------------------
# Links
# ---------------------------------------------------------------------------


class UnknownAnchor(ValueError):
    pass


def readme_page(section_title: str) -> str:
    """The site page that a ``## `` section of the README is on."""
    if section_title == FIT_SECTION:
        return FIT_PAGE
    return "quick-start.md" if section_title in QUICK_START_SECTIONS else "index.md"


def readme_anchors(sections: list[Section]) -> dict[str, str]:
    """GitHub anchor of a README section -> its place on the site (``quick-start.md#...``)."""
    places = {}
    for section in sections:
        page, slug = readme_page(section.title), slugify(section.title)
        places[slug] = page if page == FIT_PAGE else f"{page}#{slug}"
    return places


def link_rewriter(reference: Reference, here: str, readme: dict[str, str] | None = None):
    """Rewrite a link for a page at *here* (a path under the site, like ``reference/x.md``).

    Links to REFERENCE.md, README.md and SECURITY.md become site links. Any other link into the
    repository becomes an absolute GitHub link, so files outside the page list stay off the site.
    """
    depth = here.count("/")
    up = "../" * depth

    def to_reference(anchor: str) -> str:
        if not anchor:
            return f"{up}reference/index.md"
        if anchor not in reference.anchors:
            raise UnknownAnchor(f"{here}: no heading in REFERENCE.md has the anchor #{anchor}")
        page, local = reference.anchors[anchor]
        target = f"{up}reference/{page or 'index'}.md"
        return f"{target}#{local}" if local else target

    def rewrite(target: str) -> str:
        if image := _REPO_IMAGE.fullmatch(target):
            return f"{up}img/{image.group(1)}"
        if target.startswith(BLOB):
            target = target[len(BLOB) :]
        elif re.match(r"^[a-z][a-z0-9+.-]*:", target):
            return target  # an outside link (https:, mailto:)
        elif target.startswith("#"):
            if here.startswith("reference/"):
                return to_reference(target[1:])
            return target
        path, _, anchor = target.partition("#")
        path = path.removeprefix("./")
        if path == "REFERENCE.md":
            return to_reference(anchor)
        if path == "README.md" and not anchor:
            return f"{up}index.md"
        if path == "README.md" and readme is not None:
            if anchor not in readme:
                raise UnknownAnchor(f"{here}: no section of README.md has the anchor #{anchor}")
            return f"{up}{readme[anchor]}"
        if path == ".github/SECURITY.md":
            return f"{up}security.md"
        return BLOB + target.removeprefix("./")

    return rewrite


# ---------------------------------------------------------------------------
# Release notes
# ---------------------------------------------------------------------------


@dataclass
class Release:
    name: str  # "1.25.0" or "Unreleased"
    heading: str  # the CHANGELOG heading, as written
    lines: list[str]

    @property
    def slug(self) -> str:
        return "unreleased" if self.name == "Unreleased" else self.name


def releases(changelog: str) -> list[Release]:
    """The CHANGELOG sections that get a page: "Unreleased" and every version from 1.25.0."""
    _, sections = split_sections(changelog, 2)
    out = []
    for section in sections:
        if section.title.strip().lower() == "unreleased":
            out.append(Release("Unreleased", section.title, section.lines))
            continue
        match = _VERSION_HEADING.match(section.title)
        if match and tuple(int(n) for n in match.groups()) >= FIRST_RELEASE_NOTES:
            out.append(Release(".".join(match.groups()), section.title, section.lines))
    return out


def changelog_versions(changelog: str) -> set[str]:
    _, sections = split_sections(changelog, 2)
    return {
        ".".join(m.groups()) for s in sections if (m := _VERSION_HEADING.match(s.title)) is not None
    }


def project_version() -> str:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------


def _read(key: str) -> str:
    return (ROOT / SOURCES[key]).read_text(encoding="utf-8")


def _toctree(entries: list[str], caption: str | None = None, maxdepth: int = 1) -> list[str]:
    head = ["```{toctree}", f":maxdepth: {maxdepth}"]
    if caption:
        head.append(f":caption: {caption}")
    return [*head, "", *entries, "```", ""]


def _page(lines: list[str]) -> str:
    """Join a page, dropping the rule that separated it from the next section in its source."""
    lines = list(lines)
    while lines and lines[-1].strip() in ("", "---", "***", "___"):
        lines.pop()
    return "\n".join(lines).strip("\n") + "\n"


def take_description(lines: list[str]) -> tuple[list[str], str]:
    """*lines* without their description comment, and the description ("" when there is none)."""
    kept, found = [], []
    for line, prose in zip(lines, outside_fences(lines), strict=True):
        match = _DESCRIPTION.match(line) if prose else None
        if match:
            found.append(match.group(1).strip())
            if kept and not kept[-1].strip():
                kept.pop()  # the blank line before the comment goes with it
        else:
            kept.append(line)
    if len(found) > 1:
        raise SystemExit(f"one page has {len(found)} description comments: {found}. Keep one.")
    return kept, found[0] if found else ""


def make_pages() -> tuple[dict[str, str], dict[str, str]]:
    """Every page of the site: {site path: Markdown text} and {site path: description}."""
    reference = split_reference(_read("reference"))
    readme_intro, readme_sections = split_sections(_read("readme"), 2)
    anchors = readme_anchors(readme_sections)
    pages: dict[str, str] = {}
    descriptions: dict[str, str] = {}

    def add(path: str, lines: list[str]) -> None:
        lines, descriptions[path] = take_description(lines)
        rewrite = link_rewriter(reference, path, anchors)
        pages[path] = _page(rewrite_links(raw_anchors_to_targets(lines), rewrite))

    # Home, quick start and "Is Strata right for you?", from the README.
    readme_intro = [line for line in readme_intro if not line.startswith("<!-- mcp-name:")]
    home = list(readme_intro)
    quick = ["# Quick start", ""]
    fit: list[str] = []
    for section in readme_sections:
        page = readme_page(section.title)
        if page == FIT_PAGE:
            fit = [f"# {section.title}", *shift_headings(section.lines, 1)]
            continue
        target = quick if page == "quick-start.md" else home
        target += [f"## {section.title}", *section.lines]
    wanted = (FIT_SECTION, *QUICK_START_SECTIONS)
    missing = [t for t in wanted if t not in {s.title for s in readme_sections}]
    if missing:
        raise SystemExit(
            f"README.md has no section {missing!r}; update FIT_SECTION or QUICK_START_SECTIONS"
        )
    home += [
        "",
        *_toctree(
            [
                FIT_PAGE.removesuffix(".md"),
                "quick-start",
                "reference/index",
                CLI_PAGE.removesuffix(".md"),
                MCP_PAGE.removesuffix(".md"),
                SETTINGS_PAGE.removesuffix(".md"),
                "release-notes/index",
                "security",
            ],
            maxdepth=1,
        ),
    ]
    add("index.md", home)
    add(FIT_PAGE, fit)
    add("quick-start.md", quick)

    # The reference, one page per section.
    intro = [*reference.intro, "", "## Sections", ""]
    intro += _toctree([page.slug for page in reference.pages], maxdepth=1)
    add("reference/index.md", intro)
    for page in reference.pages:
        add(f"reference/{page.slug}.md", [f"# {page.title}", *shift_headings(page.lines, 1)])

    # Reference pages generated directly from the code (CLI, MCP tools, settings).
    for path, lines in generated_pages().items():
        add(path, lines)

    # Release notes, one page per version from FIRST_RELEASE_NOTES.
    found = releases(_read("changelog"))
    first = ".".join(str(n) for n in FIRST_RELEASE_NOTES)
    notes_index = [
        "# Release notes",
        "",
        f"<!-- description: What changed in each Strata release from {first}. -->",
        "",
        f"One page per release from {first}. Versions before {first} are in "
        f"[CHANGELOG.md]({BLOB}CHANGELOG.md) on GitHub.",
        "",
        *_toctree([release.slug for release in found], maxdepth=1),
    ]
    add("release-notes/index.md", notes_index)
    for release in found:
        title = release.heading if release.name != "Unreleased" else "Unreleased"
        what = f"What changed in Strata {title}."
        if release.name == "Unreleased":
            what = "What the next release of Strata changes."
        description = f"<!-- description: {what} -->"
        lines = [f"# {title}", "", description, *shift_headings(release.lines, 1)]
        add(f"release-notes/{release.slug}.md", lines)

    # Security, from the repository's security policy.
    security = _read("security").splitlines()
    add("security.md", security)
    return pages, descriptions


def generate(dest: Path = SRC) -> dict[str, str]:
    """Write every page under *dest*; return {site path: Markdown text}."""
    pages, _ = make_pages()
    if dest.exists():
        shutil.rmtree(dest)
    for path, text in pages.items():
        target = dest / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    for name in sorted({n for text in pages.values() for n in _SITE_IMAGE.findall(text)}):
        source = ROOT / "docs" / "img" / name
        if not source.is_file():
            raise SystemExit(f"a page shows docs/img/{name}, which the repository lacks")
        (dest / "img").mkdir(exist_ok=True)
        shutil.copyfile(source, dest / "img" / name)
    return pages


# ---------------------------------------------------------------------------
# Plain text, the index and the sitemap
# ---------------------------------------------------------------------------


def site_address() -> str:
    """The absolute address of this version's folder on the published site, without a final /."""
    base = os.environ.get("STRATA_DOCS_BASE_URL", "").rstrip("/") or SITE_URL
    return f"{base}/{project_version()}"


def page_title(text: str) -> str:
    return text.splitlines()[0].removeprefix("# ")


def index_line(path: str, pages: dict[str, str], descriptions: dict[str, str], site: str) -> str:
    """One line of llms.txt: the page's title, its plain-text address and its description."""
    return f"- [{page_title(pages[path])}]({site}/{path}): {descriptions[path]}"


def plain_text(path: str, pages: dict[str, str], descriptions: dict[str, str], site: str) -> str:
    """A page as ordinary Markdown: no Sphinx syntax, and every link absolute."""
    here = dirname(path)

    def absolute(target: str) -> str:
        if re.match(r"^[a-z][a-z0-9+.-]*:", target):
            return target
        file, _, anchor = target.partition("#")
        file = normpath(join(here, file)) if file else path
        if file.startswith("img/"):  # a picture: the README's own address, as on GitHub
            return f"{RAW}/v{project_version()}/docs/{file}"
        full = f"{site}/{file}"
        return f"{full}#{anchor}" if anchor else full

    lines = rewrite_links(pages[path].splitlines(), absolute)
    out: list[str] = []
    in_toctree = False
    for line, prose in zip(lines, outside_fences(lines), strict=True):
        if line == "```{toctree}":
            in_toctree = True
        elif in_toctree and line == "```":
            in_toctree = False
        elif in_toctree:
            if line and not line.startswith(":"):
                entry = normpath(join(here, f"{line}.md"))
                out.append(index_line(entry, pages, descriptions, site))
        elif prose and (match := _TARGET.match(line)):
            out.append(f'<a id="{match.group(1)}"></a>')
        else:
            out.append(line)
    return "\n".join(out).strip("\n") + "\n"


def llms_txt(pages: dict[str, str], descriptions: dict[str, str], site: str) -> str:
    """The index for agents (the llms.txt format): one line for each page."""

    def lines(paths: list[str]) -> list[str]:
        return [index_line(path, pages, descriptions, site) for path in paths]

    reference = [p for p in pages if p.startswith("reference/") or p in GENERATED_PAGES]
    notes = [p for p in pages if p.startswith("release-notes/")]
    first = [p for p in pages if p not in {*reference, *notes}]
    return "\n".join(
        [
            "# Strata",
            "",
            f"> {descriptions['index.md']}",
            "",
            f"These are the docs of Strata {project_version()}. Every address below is a page as "
            "plain Markdown; the same address with `.html` instead of `.md` is the page for a "
            f"browser. All pages in one file: {site}/llms-full.txt",
            "",
            "To install Strata and connect an agent app, follow the Quick start.",
            "",
            "## Start here",
            "",
            *lines(first),
            "",
            "## Reference",
            "",
            *lines(reference),
            "",
            "## Release notes",
            "",
            *lines(notes),
            "",
        ]
    )


def sitemap(pages: dict[str, str], site: str) -> str:
    urls = [page_address(site, str(Path(p).with_suffix(".html").as_posix())) for p in pages]
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"  <url><loc>{escape(url)}</loc></url>\n" for url in urls)
        + "</urlset>\n"
    )


def finish(
    html: Path, pages: dict[str, str], descriptions: dict[str, str], site: str | None = None
) -> None:
    """Add to the built site: plain text, llms.txt, llms-full.txt, sitemap.xml, descriptions."""
    site = site or site_address()
    full = []
    for path in pages:
        text = plain_text(path, pages, descriptions, site)
        target = html / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        full.append(f"<!-- page: {site}/{path} -->\n\n{text}")
        page = target.with_suffix(".html")
        if page.is_file():
            head = f'<link rel="alternate" type="text/markdown" href="{target.name}" />'
            if descriptions[path]:
                content = escape(descriptions[path], quote=True)
                head = f'<meta name="description" content="{content}" />\n{head}'
            add_to_head(page, head)
    (html / "llms.txt").write_text(llms_txt(pages, descriptions, site), encoding="utf-8")
    (html / "llms-full.txt").write_text("\n".join(full), encoding="utf-8")
    (html / "sitemap.xml").write_text(sitemap(pages, site), encoding="utf-8")


def build(strict: bool = True) -> int:
    """Generate the pages, run Sphinx and finish the site; *strict* fails on any warning."""
    generate()
    if HTML.exists():
        shutil.rmtree(HTML)
    cmd = [sys.executable, "-m", "sphinx", "-q", "-b", "html", "-c", str(WEBSITE), "--fresh-env"]
    cmd += ["-d", str(DOCTREES)]
    if strict:
        cmd += ["-W", "--keep-going"]
    cmd += [str(SRC), str(HTML)]
    env = {**os.environ, "STRATA_DOCS_VERSION": project_version()}
    code = subprocess.run(cmd, env=env, check=False).returncode
    if code == 0:
        finish(HTML, *make_pages())
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--generate-only", action="store_true", help="write the pages, no HTML")
    args = parser.parse_args(argv)
    if args.generate_only:
        generate()
        print(f"pages written to {SRC.relative_to(ROOT)}")
        return 0
    return build()


if __name__ == "__main__":
    sys.exit(main())
