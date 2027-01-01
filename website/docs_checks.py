"""The docs checks CI runs, so the site and REFERENCE.md can't fall behind the code.

    python website/docs_checks.py             # every check, the strict build included
    python website/docs_checks.py --no-build  # only the checks that need no Sphinx

1. Coverage: every CLI command, MCP tool, registered setting and environment variable, read from
   the code, appears in REFERENCE.md. Known gaps are listed in website/known-gaps.txt.
2. Version: the pyproject.toml version has a CHANGELOG.md section and a release notes page
   ("Unreleased" is enough between releases).
3. Site: the strict build passes, every link inside the site lands, no page carries text from a
   file that must stay off the site, and no page loads anything from another host.
4. Agents and search: every page has a description and a plain-text version, and every address in
   llms.txt, the plain-text pages and sitemap.xml is a file of the site.

Each failure names what is missing and where to add it.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

import docs_build as build  # noqa: E402  (next to this file)
import docs_generate as gen  # noqa: E402  (next to this file)

ROOT = build.ROOT
KNOWN_GAPS = build.WEBSITE / "known-gaps.txt"


@dataclass(frozen=True)
class Item:
    kind: str  # "cli", "tool", "setting" or "env"
    name: str

    def __str__(self) -> str:
        return f"{self.kind}: {self.name}"


WHERE = {
    "cli": "src/strata/__main__.py (_build_parser)",
    "tool": "src/strata/mcp/server.py (@mcp.tool)",
    "setting": "src/strata/memory_settings.py (register)",
}
HOW = {
    "cli": "Name it as `strata {name}` in the REFERENCE.md section for its command group"
    ' ("More commands" when there is none)',
    "tool": "Name it as `{name}` in the REFERENCE.md section that describes what it does",
    "setting": 'Add a row for `{name}` to the settings table under "Memory settings"'
    ' in REFERENCE.md\'s "Configuration" section',
    "env": 'Add a row for `{name}` to the table under "Environment variables"'
    ' in REFERENCE.md\'s "Configuration" section',
}


# ---------------------------------------------------------------------------
# 1. Coverage
# ---------------------------------------------------------------------------


def cli_commands() -> list[list[str]]:
    """Every visible command path of the `strata` CLI, from its parser."""
    import argparse as ap  # noqa: PLC0415

    from strata.__main__ import _build_parser  # noqa: PLC0415

    def walk(parser: ap.ArgumentParser, prefix: list[str]):
        for action in parser._actions:
            if not isinstance(action, ap._SubParsersAction):
                continue
            visible = {c.dest for c in action._choices_actions if c.help != ap.SUPPRESS}
            for name, sub in action.choices.items():
                if name in visible:
                    yield [*prefix, name]
                    yield from walk(sub, [*prefix, name])

    return list(walk(_build_parser(), []))


def mcp_tools() -> list[str]:
    import asyncio  # noqa: PLC0415

    from strata.mcp.server import mcp  # noqa: PLC0415

    return [tool.name for tool in asyncio.run(mcp.list_tools())]


def settings() -> list[str]:
    from strata.memory_settings import REGISTRY  # noqa: PLC0415

    return list(REGISTRY)


def _settings_env_names() -> set[str]:
    """The names pydantic reads for `Settings`: a field's aliases, or the prefix plus its name."""
    from strata.settings import Settings  # noqa: PLC0415

    prefix = Settings.model_config.get("env_prefix", "")
    names: set[str] = set()
    for field_name, field in Settings.model_fields.items():
        alias = field.validation_alias
        if alias is None:
            names.add((prefix + field_name).upper())
        else:
            names.update(getattr(alias, "choices", [alias]))
    return names


def _env_reads(tree: ast.AST, constants: dict[str, str]) -> set[str]:
    """The names a module looks up in `os.environ` or in a mapping called `env`."""

    def is_env(node: ast.AST) -> bool:
        name = node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")
        return name in ("env", "environ")

    keys: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and node.args:
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in ("get", "pop"):
                if is_env(func.value):
                    keys.append(node.args[0])
            elif "getenv" in (getattr(func, "attr", ""), getattr(func, "id", "")):
                keys.append(node.args[0])
        elif isinstance(node, ast.Subscript) and is_env(node.value):
            keys.append(node.slice)
        elif isinstance(node, ast.Compare) and is_env(node.comparators[0]):
            keys.append(node.left)
    names = set()
    for key in keys:
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            names.add(key.value)
        elif isinstance(key, ast.Name | ast.Attribute):
            names.add(constants.get(key.id if isinstance(key, ast.Name) else key.attr, ""))
    return names - {""}


def environment_names(package: Path = ROOT / "src" / "strata") -> dict[str, str]:
    """Every environment variable the engine uses, and the file that names it.

    Three sources: the `Settings` fields, every lookup in the environment (a key held in a
    module constant included), and every other string in the code that is a STRATA_ name.
    A name without the prefix that is looked up through a loop variable is not seen.
    """
    found = {name: "src/strata/settings.py" for name in _settings_env_names()}
    trees = {
        path: ast.parse(path.read_text(encoding="utf-8")) for path in sorted(package.rglob("*.py"))
    }
    constants = {
        target.id: node.value.value
        for tree in trees.values()
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    for path, tree in trees.items():
        names = _env_reads(tree, constants) | {
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and re.fullmatch(r"STRATA_[A-Z0-9_]*[A-Z0-9]", node.value)
        }
        for name in names:
            found.setdefault(name, f"src/strata/{path.relative_to(package).as_posix()}")
    return dict(sorted(found.items()))


def _code_spans(paragraph: str) -> list[str]:
    fenced = re.findall(r"^\s*```.*?^\s*```", paragraph, flags=re.M | re.S)
    rest = re.sub(r"^\s*```.*?^\s*```", "", paragraph, flags=re.M | re.S)
    return fenced + re.findall(r"`([^`\n]+)`", rest)


def _word(name: str) -> re.Pattern[str]:
    return re.compile(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])")


def command_documented(path: list[str], reference: str) -> bool:
    """`strata a b` appears, or `b` sits in a code span of a paragraph that names `strata a`.

    The second form covers REFERENCE.md's lists, like "`strata fleet add-scope`, `reparent`".
    """
    if _word("strata " + " ".join(path)).search(reference):
        return True
    if len(path) < 2:
        return False
    parent = "strata " + " ".join(path[:-1])
    leaf = _word(path[-1])
    for paragraph in re.split(r"\n\s*\n", reference):
        spans = _code_spans(paragraph)
        if any(_word(parent).search(s) for s in spans) and any(leaf.search(s) for s in spans):
            return True
    return False


def missing_from_reference(
    reference: str,
    commands: list[list[str]],
    tools: list[str],
    setting_names: list[str],
) -> list[Item]:
    missing = [Item("cli", " ".join(p)) for p in commands if not command_documented(p, reference)]
    spans = " ".join(_code_spans(reference))
    missing += [Item("tool", t) for t in tools if not _word(t).search(spans)]
    missing += [Item("setting", s) for s in setting_names if not _word(s).search(spans)]
    return missing


def read_known_gaps(path: Path = KNOWN_GAPS) -> set[Item]:
    gaps = set()
    if not path.exists():
        return gaps
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            kind, _, name = line.partition(":")
            gaps.add(Item(kind.strip(), name.strip()))
    return gaps


def check_coverage(
    reference: str | None = None,
    commands: list[list[str]] | None = None,
    tools: list[str] | None = None,
    setting_names: list[str] | None = None,
    known: set[Item] | None = None,
) -> list[str]:
    reference = reference if reference is not None else _source("reference")
    missing = missing_from_reference(
        reference,
        commands if commands is not None else cli_commands(),
        tools if tools is not None else mcp_tools(),
        setting_names if setting_names is not None else settings(),
    )
    if known is None:
        known = {gap for gap in read_known_gaps() if gap.kind != "env"}
    return _gap_errors({item: WHERE[item.kind] for item in missing}, known)


def check_environment(
    reference: str | None = None,
    names: dict[str, str] | None = None,
    known: set[Item] | None = None,
) -> list[str]:
    """Coverage for environment variables. *names* maps each one to the file that names it."""
    reference = reference if reference is not None else _source("reference")
    names = names if names is not None else environment_names()
    if known is None:
        known = {gap for gap in read_known_gaps() if gap.kind == "env"}
    spans = " ".join(_code_spans(reference))
    missing = {Item("env", n): where for n, where in names.items() if not _word(n).search(spans)}
    return _gap_errors(missing, known)


def all_setting_names() -> list[str]:
    """Every operator setting name: memory_settings, file_settings, Settings, scope overrides."""
    from strata.file_settings import FILE_KEYS  # noqa: PLC0415
    from strata.memory_settings import REGISTRY  # noqa: PLC0415
    from strata.scope_settings import OVERRIDABLE  # noqa: PLC0415
    from strata.settings import Settings  # noqa: PLC0415

    names: list[str] = []
    seen: set[str] = set()

    def add(name: str) -> None:
        if name not in seen:
            seen.add(name)
            names.append(name)

    for fk in FILE_KEYS:
        add(fk.key)
    for name in REGISTRY:
        add(name)
    fk_fields = {fk.name for fk in FILE_KEYS if fk.field}
    # Top-level file keys are shown by their config.toml name (settings_view), not the field.
    shown_as = {"db_path": "db", "fleet_yaml_path": "fleet_yaml"}
    for field_name in Settings.model_fields:
        if field_name not in fk_fields:
            add(shown_as.get(field_name, field_name))
    for name in OVERRIDABLE:
        add(name)
    return names


def scope_override_names() -> list[str]:
    from strata.scope_settings import OVERRIDABLE  # noqa: PLC0415

    return list(OVERRIDABLE)


def check_generated_pages(
    pages: dict[str, str],
    *,
    commands: list[list[str]] | None = None,
    tools: list[str] | None = None,
    setting_names: list[str] | None = None,
    scope_overrides: list[str] | None = None,
) -> list[str]:
    """Every CLI command, MCP tool and operator setting in the code is on its generated page."""
    errors: list[str] = []
    for path in gen.GENERATED_PAGES:
        if path not in pages:
            errors.append(f"generated: {path} was not produced by website/docs_build.py.")

    if gen.CLI_PAGE in pages:
        cli_spans = " ".join(_code_spans(pages[gen.CLI_PAGE]))
        for cmd in commands if commands is not None else cli_commands():
            full = "strata " + " ".join(cmd)
            if not _word(full).search(cli_spans):
                errors.append(
                    f"generated: CLI command `{full}` (defined in {WHERE['cli']}) "
                    f"is missing from {gen.CLI_PAGE}. Regenerate the docs pages."
                )

    if gen.MCP_PAGE in pages:
        mcp_spans = " ".join(_code_spans(pages[gen.MCP_PAGE]))
        for tool in tools if tools is not None else mcp_tools():
            if not _word(tool).search(mcp_spans):
                errors.append(
                    f"generated: MCP tool `{tool}` (defined in {WHERE['tool']}) "
                    f"is missing from {gen.MCP_PAGE}. Regenerate the docs pages."
                )

    if gen.SETTINGS_PAGE in pages:
        settings_text = pages[gen.SETTINGS_PAGE]
        settings_spans = " ".join(_code_spans(settings_text))
        for name in setting_names if setting_names is not None else all_setting_names():
            if not _word(name).search(settings_spans):
                errors.append(
                    f"generated: setting `{name}` is missing from {gen.SETTINGS_PAGE}. "
                    "Regenerate the docs pages."
                )
        _, _, overrides_section = settings_text.partition("## Per-scope overrides")
        override_spans = " ".join(_code_spans(overrides_section))
        for name in scope_overrides if scope_overrides is not None else scope_override_names():
            if not _word(name).search(override_spans):
                errors.append(
                    f"generated: per-scope setting `{name}` (defined in "
                    f"src/strata/scope_settings.py) is missing from {gen.SETTINGS_PAGE}. "
                    "Regenerate the docs pages."
                )

    return errors


def _gap_errors(missing: dict[Item, str], known: set[Item]) -> list[str]:
    """What to fix for *missing* (item to the file that defines it), given the *known* gaps."""
    errors = []
    for item, where in missing.items():
        if item in known:
            continue
        name = f"strata {item.name}" if item.kind == "cli" else item.name
        errors.append(
            f"coverage: {item.kind} `{name}` (defined in {where}) is not in "
            f"REFERENCE.md. {HOW[item.kind].format(name=item.name)}."
        )
    for item in sorted(known - set(missing), key=str):
        errors.append(
            f"coverage: `{item}` is listed in website/known-gaps.txt but REFERENCE.md covers it "
            "now (or the code no longer has it). Delete that line from website/known-gaps.txt."
        )
    return errors


# ---------------------------------------------------------------------------
# 2. Version
# ---------------------------------------------------------------------------


def check_version(
    version: str | None = None,
    changelog: str | None = None,
    pages: dict[str, str] | None = None,
) -> list[str]:
    version = version or build.project_version()
    changelog = changelog if changelog is not None else _source("changelog")
    names = {release.name for release in build.releases(changelog)}
    if version in build.changelog_versions(changelog):
        wanted = version
    elif "Unreleased" in names:
        wanted = "Unreleased"
    else:
        return [
            f"version: pyproject.toml says {version}, but CHANGELOG.md has no "
            f'"## {version} (YYYY-MM-DD)" section and no "## Unreleased" section. Add one of '
            "them near the top of CHANGELOG.md, above the newest release."
        ]
    slug = "unreleased" if wanted == "Unreleased" else wanted
    if pages is not None and f"release-notes/{slug}.md" not in pages:
        return [
            f"version: CHANGELOG.md has a {wanted!r} section but the site has no "
            f"release-notes/{slug} page. Only versions from "
            f"{'.'.join(map(str, build.FIRST_RELEASE_NOTES))} get a page: check the heading "
            'reads like "## 1.2.3 (2026-01-31)" or "## Unreleased".'
        ]
    return []


# ---------------------------------------------------------------------------
# 3. Site: links, files kept off the site, nothing loaded from elsewhere
# ---------------------------------------------------------------------------


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: set[str] = set()
        self.links: list[str] = []
        self.loads: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {k: v or "" for k, v in attrs}
        if "id" in values:
            self.ids.add(values["id"])
        if tag == "a" and "name" in values:
            self.ids.add(values["name"])
        if tag == "a" and "href" in values:
            self.links.append(values["href"])
        if tag in ("script", "img", "iframe", "source", "audio", "video") and values.get("src"):
            self.loads.append(values["src"])
        # A canonical or alternate link names an address; the browser fetches nothing for it.
        named = values.get("rel") in ("canonical", "alternate")
        if tag == "link" and values.get("href") and not named:
            self.loads.append(values["href"])


def _parse(path: Path) -> _Page:
    page = _Page()
    page.feed(path.read_text(encoding="utf-8"))
    return page


def _external(url: str) -> bool:
    """A URL fetched from another host (``data:`` and ``#`` stay on the page)."""
    return url.startswith("//") or urlsplit(url).scheme in ("http", "https", "ftp", "ws", "wss")


def check_links(html: Path) -> list[str]:
    """Every link from one site page to another lands on a page and an id that exist."""
    pages = {p: _parse(p) for p in html.rglob("*.html")}
    errors = []
    for path, page in sorted(pages.items()):
        for href in page.links:
            if _external(href) or urlsplit(href).scheme:
                continue
            parts = urlsplit(href)
            target = (path.parent / unquote(parts.path)).resolve() if parts.path else path
            if target.is_dir():
                target = target / "index.html"
            rel = path.relative_to(html)
            if not target.exists():
                errors.append(f"links: {rel} links to {href}, which is not a page of the site.")
                continue
            if parts.fragment and target.suffix == ".html":
                ids = pages[target].ids if target in pages else _parse(target).ids
                if unquote(parts.fragment) not in ids:
                    errors.append(
                        f"links: {rel} links to {href}, but that page has no "
                        f"#{parts.fragment}. Fix the anchor in the source the page is built from."
                    )
    return errors


def check_no_loads_from_elsewhere(html: Path) -> list[str]:
    """No script, style, font, image or frame comes from another host, and no analytics."""
    errors = []
    for path in sorted(html.rglob("*.html")):
        for url in _parse(path).loads:
            if _external(url):
                errors.append(
                    f"loads: {path.relative_to(html)} loads {url} from another host. The site "
                    "loads nothing from elsewhere: vendor the file or drop it (website/conf.py)."
                )
    for path in sorted(html.rglob("*.css")):
        for url in re.findall(r"url\(\s*['\"]?([^'\")]+)", path.read_text(encoding="utf-8")):
            if _external(url):
                errors.append(f"loads: {path.relative_to(html)} loads {url} from another host.")
    tracker = re.compile(r"google-analytics|googletagmanager|gtag\(|plausible\.io|matomo")
    for path in sorted([*html.rglob("*.html"), *html.rglob("*.js")]):
        if tracker.search(path.read_text(encoding="utf-8", errors="replace")):
            errors.append(f"loads: {path.relative_to(html)} has analytics code. Remove it.")
    return errors


def _normalise(line: str) -> str:
    return " ".join(line.split())


def never_published_files(root: Path = ROOT) -> list[Path]:
    files = []
    for entry in build.NEVER_PUBLISHED:
        path = root / entry
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files += [p for p in path.rglob("*") if p.is_file()]
    return files


def check_kept_off_the_site(
    pages: dict[str, str],
    sources: dict[str, str] | None = None,
    root: Path = ROOT,
    html: Path | None = None,
) -> list[str]:
    """None of NEVER_PUBLISHED is a source, and no page carries a line of text from one of them."""
    sources = sources if sources is not None else build.SOURCES
    errors = []
    published = []
    for source in sources.values():
        entry = next(
            (e for e in build.NEVER_PUBLISHED if source == e or source.startswith(e + "/")), None
        )
        if entry:
            errors.append(
                f"kept off: {source} is in SOURCES (website/docs_build.py) but under {entry}, "
                "which must never reach the site. Remove it from SOURCES."
            )
        else:
            published.append(source)
    # A line that a published source has itself is that source's text, not a leak: REFERENCE.md
    # quotes ADR 0019's list of what stays open, for example.
    allowed = set()
    for source in published:
        path = root / source
        if path.exists():
            allowed |= {_normalise(x) for x in path.read_text(encoding="utf-8").splitlines()}
    private: dict[str, str] = {}
    for path in never_published_files(root):
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for line in text.splitlines():
            key = _normalise(line)
            if len(key) >= 60 and key not in allowed:
                private.setdefault(key, str(path.relative_to(root)))
    for page, text in sorted(pages.items()):
        for line in text.splitlines():
            origin = private.get(_normalise(line))
            if origin:
                errors.append(
                    f"kept off: website page {page} has a line from {origin}, which must never "
                    f"reach the site: {_normalise(line)[:80]!r}. Remove it from that page's source."
                )
    if html is not None:
        expected = {str(Path(p).with_suffix(".html")) for p in pages} | {
            "genindex.html",
            "search.html",
        }
        built = {
            str(p.relative_to(html))
            for p in html.rglob("*.html")
            if p.relative_to(html).parts[0] != "_static"
        }
        for extra in sorted(built - expected):
            errors.append(
                f"kept off: the build made {extra}, which is not in the page list. Every page "
                "must come from website/docs_build.py's SOURCES."
            )
        cache = sorted(
            str(p.relative_to(html))
            for p in html.rglob("*")
            if p.name == ".doctrees" or p.suffix in {".doctree", ".pickle"}
        )
        if cache:
            errors.append(
                f"kept off: the site folder has Sphinx's cache ({cache[0]}). Build with "
                "-d website/_build/doctrees (docs_build.DOCTREES) so it stays out of the site."
            )
    return errors


# ---------------------------------------------------------------------------
# 4. Agents and search: descriptions, plain text, llms.txt, the sitemap
# ---------------------------------------------------------------------------


def check_descriptions(pages: dict[str, str], descriptions: dict[str, str]) -> list[str]:
    """Every page has a description, and no two pages share one."""
    errors = []
    seen: dict[str, str] = {}
    for page in pages:
        text = descriptions.get(page, "")
        if not text:
            errors.append(
                f"description: {page} has none. Add a line `<!-- description: ... -->` under the "
                "heading the page is cut from (README.md, REFERENCE.md or .github/SECURITY.md)."
            )
        elif text in seen:
            errors.append(f"description: {page} and {seen[text]} have the same one: {text!r}.")
        else:
            seen[text] = page
    return errors


def check_plain_text(html: Path, pages: dict[str, str], site: str) -> list[str]:
    """Every page has its plain text and its line in the index, and no address there is broken."""
    errors = []

    def addresses(name: str) -> list[str]:
        """The site addresses a text file names, without anchors; a broken one is an error."""
        path = html / name
        if not path.is_file():
            errors.append(f"plain text: the build made no {name} (docs_build.finish).")
            return []
        text = path.read_text(encoding="utf-8")
        found = []
        for url in re.findall(re.escape(site) + r"/([^\s)<>\"`]*)", text):
            file = url.partition("#")[0]
            target = html / file
            if not (target / "index.html" if target.is_dir() else target).is_file():
                errors.append(f"plain text: {name} names {site}/{url}, which the site lacks.")
            found.append(file)
        return found

    for page in pages:
        addresses(page)
        path = html / page
        if path.is_file() and not path.read_text(encoding="utf-8").strip():
            errors.append(f"plain text: {page} is empty.")
        built = path.with_suffix(".html")
        head = built.read_text(encoding="utf-8").partition("</head>")[0] if built.exists() else ""
        if '<meta name="description" content="' not in head:
            errors.append(f"description: {built.relative_to(html)} has no description in its head.")
    listed = addresses("llms.txt")
    in_full = addresses("llms-full.txt")
    in_sitemap = addresses("sitemap.xml")
    for page in pages:
        if listed.count(page) != 1:
            errors.append(
                f"plain text: llms.txt lists {page} {listed.count(page)} times, not once."
            )
        if page not in in_full:
            errors.append(f"plain text: llms-full.txt lacks {page}.")
        address = build.page_address("", str(Path(page).with_suffix(".html").as_posix()))[1:]
        if address not in in_sitemap:
            errors.append(f"sitemap: sitemap.xml lacks {page}.")
    return errors


def _source(key: str) -> str:
    return (ROOT / build.SOURCES[key]).read_text(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-build", action="store_true", help="skip the Sphinx build checks")
    parser.add_argument(
        "--pages-dir",
        type=Path,
        default=None,
        help="check already-generated Markdown pages in this directory instead of regenerating",
    )
    args = parser.parse_args(argv)

    errors = check_coverage() + check_environment()
    if args.pages_dir is not None:
        pages = {
            p.relative_to(args.pages_dir).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(args.pages_dir.rglob("*.md"))
        }
        errors += check_generated_pages(pages)
        descriptions = None
    else:
        try:
            pages = build.generate()
            _, descriptions = build.make_pages()
        except build.UnknownAnchor as exc:
            print(
                f"FAIL links: {exc}. Fix the link in that source file, or the heading it points to."
            )
            return 1
        errors += check_generated_pages(pages)
    errors += check_version(pages=pages)
    errors += check_kept_off_the_site(pages)
    if descriptions is not None:
        errors += check_descriptions(pages, descriptions)
    if not args.no_build:
        if build.build() != 0:
            errors.append(
                "build: the strict Sphinx build failed (warnings above). Fix the source file the "
                "warning names; pages under website/_build/src are cut from README.md, "
                "REFERENCE.md, CHANGELOG.md and .github/SECURITY.md."
            )
        else:
            errors += check_links(build.HTML)
            errors += check_no_loads_from_elsewhere(build.HTML)
            errors += check_kept_off_the_site(pages, html=build.HTML)
            errors += check_plain_text(build.HTML, pages, build.site_address())
    for error in dict.fromkeys(errors):
        print(f"FAIL {error}")
    if errors:
        print(f"\n{len(dict.fromkeys(errors))} docs check(s) failed.")
        return 1
    print("docs checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
