"""Put one built version of the site into a checkout of the ``gh-pages`` branch.

    python website/docs_versions.py deploy --site website/_build/html --pages pages \\
        --version 1.25.0 --base-url https://oren198.github.io/Strata

Each version lives in its own folder (``pages/1.25.0/``). The script rewrites three files at the
root: ``versions.json`` (what the theme's version switcher lists, newest first), ``index.html``
(a redirect to the newest version) and ``.nojekyll``. It never deletes another version's folder.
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
