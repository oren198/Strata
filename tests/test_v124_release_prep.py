"""1.24.0 release prep (#259): ``strata-cli`` is an alias of ``strata`` (the name ``strata`` can
clash with another tool). Both resolve to the same callable, per pyproject and per the installed
entry points; ``strata-mcp`` and ``strata-mem`` are unchanged."""

from __future__ import annotations

import tomllib
from importlib import metadata
from pathlib import Path

import pytest

_ROOT = Path(__file__).parent.parent
_SCRIPTS = tomllib.loads((_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
    "scripts"
]


def test_pyproject_names_strata_cli_as_the_same_callable_as_strata() -> None:
    assert _SCRIPTS["strata-cli"] == _SCRIPTS["strata"] == "strata.__main__:main"


def test_the_other_scripts_are_unchanged() -> None:
    assert _SCRIPTS["strata-mcp"] == "strata.mcp.server:main"
    assert _SCRIPTS["strata-mem"] == "strata.mcp.server:main"
    assert set(_SCRIPTS) == {"strata", "strata-cli", "strata-mcp", "strata-mem"}


def test_the_installed_entry_points_resolve_both_names_to_one_callable() -> None:
    try:
        dist = metadata.distribution("strata-mem")
    except metadata.PackageNotFoundError:
        pytest.skip("strata-mem is not installed in this environment")
    tree_version = tomllib.loads((_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    if dist.version != tree_version:
        pytest.skip(
            f"installed strata-mem {dist.version} is not this tree ({tree_version}); reinstall"
        )
    points = {e.name: e for e in dist.entry_points if e.group == "console_scripts"}
    assert {"strata", "strata-cli"} <= set(points), "reinstall to pick up the new entry point"
    assert points["strata"].load() is points["strata-cli"].load()
    assert points["strata-cli"].value == "strata.__main__:main"


def test_the_docs_name_strata_cli_as_the_alternative() -> None:
    reference = " ".join((_ROOT / "REFERENCE.md").read_text(encoding="utf-8").split())
    assert "`strata-cli`" in reference and "clashes" in reference
    readme = " ".join((_ROOT / "README.md").read_text(encoding="utf-8").split())
    assert "`strata-cli`" in readme
    changelog = (_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "Closes #259" in changelog
