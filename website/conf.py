"""Sphinx configuration for the Strata docs site. Pages come from ``website/docs_build.py``."""

from __future__ import annotations

import os

project = "Strata"
author = "Strata contributors"
copyright = "Strata contributors"  # noqa: A001 (Sphinx's own name for this setting)
release = os.environ.get("STRATA_DOCS_VERSION", "dev")
version = release

extensions = ["myst_parser"]
source_suffix = {".md": "markdown"}
root_doc = "index"
language = "en"

# GitHub-style anchors on every heading level, so links written for GitHub keep working.
myst_heading_anchors = 6
myst_enable_extensions = ["deflist"]

# Strict builds fail on every warning; these two are about the sources' style, not the site:
# REFERENCE.md and CHANGELOG.md skip heading levels, and highlighting falls back to plain text
# for a block whose language Pygments can't lex.
suppress_warnings = ["myst.header", "misc.highlighting_failure"]

html_theme = "pydata_sphinx_theme"
html_title = f"Strata {release}"
html_copy_source = False
html_show_sourcelink = False
html_static_path: list[str] = []
html_last_updated_fmt = None

# Where the published site lives; the publish workflow sets it. The version switcher reads
# versions.json from the site root (website/docs_versions.py writes it).
base_url = os.environ.get("STRATA_DOCS_BASE_URL", "").rstrip("/")

html_theme_options = {
    "github_url": "https://github.com/oren198/Strata",
    "navbar_end": ["theme-switcher", "navbar-icon-links"],
    # Never fetch the switcher file at build time: builds run offline.
    "check_switcher": False,
    "primary_sidebar_end": [],
    "secondary_sidebar_items": ["page-toc"],
    "footer_start": ["copyright"],
    "footer_end": [],
    "analytics": {},
    "use_edit_page_button": False,
    "show_toc_level": 2,
}
if base_url:
    html_theme_options["navbar_end"].insert(0, "version-switcher")
    html_theme_options["switcher"] = {
        "json_url": f"{base_url}/versions.json",
        "version_match": release,
    }
    html_theme_options["show_version_warning_banner"] = True
