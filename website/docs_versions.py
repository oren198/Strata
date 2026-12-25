"""Put one built version of the site into a checkout of the ``gh-pages`` branch.

    python website/docs_versions.py deploy --site website/_build/html --pages pages \\
        --version 1.25.0 --base-url https://oren198.github.io/Strata

Each version lives in its own folder (``pages/1.25.0/``). The script rewrites the files at the
root: ``versions.json`` (what the theme's version switcher lists, newest first), ``index.html``
(a redirect to the newest version), ``.nojekyll``, and the newest version's ``llms.txt``,
``llms-full.txt`` and ``sitemap.xml``. It never deletes another version's folder.

The one thing it changes inside other versions is each page's ``<link rel="canonical">`` line, which
names the newest version that has the page, so search engines don't offer an old version instead.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from pathlib import Path

_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
_CANONICAL = re.compile(r'<link rel="canonical" href="[^"]*" ?/?>')

#: Files of the newest version that are also served from the root of the site.
ROOT_COPIES = ("llms.txt", "llms-full.txt", "sitemap.xml")
#: Pages Sphinx makes that are not docs pages.
_NOT_DOCS = {"genindex.html", "search.html"}


def _key(version: str) -> tuple[int, int, int]:
    match = _VERSION.match(version)
    if not match:
        raise ValueError(f"not a release version: {version!r} (expected X.Y.Z)")
    major, minor, patch = (int(n) for n in match.groups())
    return major, minor, patch


def versions_in(pages: Path) -> list[str]:
    """The version folders under *pages*, newest first."""
    found = [p.name for p in pages.iterdir() if p.is_dir() and _VERSION.match(p.name)]
    return sorted(found, key=_key, reverse=True)


def page_address(site: str, path: str) -> str:
    """The one address of a page: a folder's ``index.html`` is served as the folder itself."""
    if path == "index.html" or path.endswith("/index.html"):
        path = path.removesuffix("index.html")
    return f"{site}/{path}"


def add_to_head(page: Path, lines: str) -> None:
    """Put *lines* at the end of the page's ``<head>``; every other byte stays."""
    text = page.read_bytes().decode("utf-8")
    page.write_bytes(text.replace("</head>", f"{lines}\n</head>", 1).encode("utf-8"))


def set_canonical(page: Path, url: str) -> None:
    """Give the page exactly one canonical address; every other byte stays."""
    link = f'<link rel="canonical" href="{html.escape(url, quote=True)}" />'
    text = page.read_bytes().decode("utf-8")
    head, end, body = text.partition("</head>")
    if not _CANONICAL.search(head):
        add_to_head(page, link)
        return
    changed = _CANONICAL.sub(lambda _: link, head, count=1) + end + body
    if changed != text:
        page.write_bytes(changed.encode("utf-8"))


def update_canonicals(pages: Path, versions: list[str], base: str) -> None:
    """Point every docs page at the newest version that has it (*versions* is newest first)."""
    newest: dict[str, str] = {}
    for version in versions:
        for page in sorted((pages / version).rglob("*.html")):
            path = page.relative_to(pages / version).as_posix()
            if path.startswith("_static/") or path in _NOT_DOCS:
                continue
            newest.setdefault(path, version)
            set_canonical(page, page_address(f"{base}/{newest[path]}", path))


def deploy(site: Path, pages: Path, version: str, base_url: str) -> list[str]:
    """Copy *site* into ``pages/<version>/`` and rewrite the root files; return all versions."""
    _key(version)
    if not (site / "index.html").is_file():
        raise SystemExit(f"{site} has no index.html: build the site first (website/docs_build.py)")
    pages.mkdir(parents=True, exist_ok=True)
    target = pages / version
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(site, target)

    base = base_url.rstrip("/")
    versions = versions_in(pages)
    latest = versions[0]
    entries = [
        {
            "name": f"{v} (latest)" if v == latest else v,
            "version": v,
            "url": f"{base}/{v}/",
            **({"preferred": True} if v == latest else {}),
        }
        for v in versions
    ]
    (pages / "versions.json").write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    url = html.escape(f"{latest}/", quote=True)
    (pages / "index.html").write_text(
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">\n'
        f'<meta http-equiv="refresh" content="0; url={url}">\n'
        f'<link rel="canonical" href="{url}">\n<title>Strata documentation</title></head>\n'
        f'<body><p><a href="{url}">Strata {html.escape(latest)} documentation</a></p></body>'
        "</html>\n",
        encoding="utf-8",
    )
    (pages / ".nojekyll").write_text("", encoding="utf-8")
    for name in ROOT_COPIES:
        if (pages / latest / name).is_file():
            shutil.copyfile(pages / latest / name, pages / name)
    update_canonicals(pages, versions, base)
    return versions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_deploy = sub.add_parser("deploy", help="add or replace one version")
    p_deploy.add_argument("--site", type=Path, required=True, help="the built HTML")
    p_deploy.add_argument("--pages", type=Path, required=True, help="a gh-pages checkout")
    p_deploy.add_argument("--version", required=True, help="X.Y.Z")
    p_deploy.add_argument("--base-url", required=True, help="where the site is served")
    args = parser.parse_args(argv)
    versions = deploy(args.site, args.pages, args.version, args.base_url)
    print(f"deployed {args.version}; versions: {', '.join(versions)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
