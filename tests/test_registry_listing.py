"""The MCP registry listing (server.json) matches the package it points at (spec 09).

A client that runs the listing's command (``uvx strata-mem``) needs a command of that name, and the
listing's versions must be the version the package carries.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import strata

ROOT = Path(__file__).resolve().parent.parent
LISTING = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_both_listing_versions_equal_the_package_version():
    version = PYPROJECT["project"]["version"]
    assert version == strata.__version__
    assert LISTING["version"] == version
    assert [p["version"] for p in LISTING["packages"]] == [version]


def test_the_listings_package_name_is_a_command_the_package_installs():
    package = LISTING["packages"][0]["identifier"]
    assert package == PYPROJECT["project"]["name"]
    scripts = PYPROJECT["project"]["scripts"]
    assert package in scripts
    assert scripts[package] == scripts["strata-mcp"]


def test_the_listing_asks_for_uvx():
    assert LISTING["packages"][0]["runtimeHint"] == "uvx"


def test_the_listing_does_not_ask_for_a_session_id():
    names = [e["name"] for e in LISTING["packages"][0]["environmentVariables"]]
    assert "STRATA_AGENT_SESSION_ID" not in names
    assert {"STRATA_AGENT_SCOPE", "STRATA_AGENT_SKILL"} <= set(names)


def test_the_readme_carries_the_listings_name():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    marker = re.search(r"<!-- mcp-name: (\S+) -->", readme)
    assert marker is not None
    assert marker.group(1) == LISTING["name"]


def test_the_release_steps_list_server_json_among_the_files_that_carry_the_version():
    steps = (ROOT / "docs" / "releasing.md").read_text(encoding="utf-8")
    bump = steps.split("2. **Bump the version.**")[1].split("3. **PR")[0]
    assert "server.json" in bump
