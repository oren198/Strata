"""B0 (#301, #333): one description per agent app, in ``strata.agent_apps``."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from strata import install
from strata.agent_apps import APPS, DEFAULT_APP, AgentApp
from strata.session_state import classify_harness

# Read before conftest's autouse guard replaces detection with ``[]``.
_detect_harnesses = install.detect_harnesses


def test_every_entry_has_every_field() -> None:
    fields = [f.name for f in dataclasses.fields(AgentApp)]
    for name, app in APPS.items():
        assert app.name == name
        for field in fields:
            assert hasattr(app, field), (name, field)
        for field in ("display", "binaries", "home_dirs", "client_names"):
            assert getattr(app, field), (name, field)
        assert app.session_id_source in {"env", "hook-parent", "tool-meta"}
        assert app.write_back in {"stop-hook", "plugin", "none"}


def test_known_harnesses_are_the_apps_in_order() -> None:
    assert install.KNOWN_HARNESSES == tuple(APPS) == ("claude-code", "codex")
    assert DEFAULT_APP == "claude-code"


@pytest.mark.parametrize(
    ("claude_on_path", "codex_home", "expected"),
    [
        (False, False, []),
        (True, False, ["claude-code"]),
        (False, True, ["codex"]),
        (True, True, ["claude-code", "codex"]),
    ],
)
def test_detect_harnesses(
    claude_on_path: bool, codex_home: bool, expected: list[str], tmp_path: Path
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if claude_on_path:
        binary = bin_dir / "claude"
        binary.write_text("#!/bin/sh\n", encoding="utf-8")
        binary.chmod(0o755)
        (bin_dir / "claude.exe").write_bytes(b"")
    if codex_home:
        (tmp_path / "home" / ".codex").mkdir(parents=True)
    assert _detect_harnesses(home=tmp_path / "home", path_env=str(bin_dir)) == expected


# What 1.26.0 answered (client names from the tests, docs and live runs, and near misses).
@pytest.mark.parametrize(
    ("client_name", "expected"),
    [
        ("claude-code", "claude-code"),
        ("Claude Code", "claude-code"),
        ("claude-ai", "claude-code"),
        ("CLAUDE", "claude-code"),
        ("codex-mcp-client", "codex"),
        ("Codex CLI", "codex"),
        ("claude-codex-bridge", "codex"),
        ("some-other-client", "unknown"),
        ("opencode", "unknown"),
        ("test", "unknown"),
        ("", "unknown"),
        (None, "unknown"),
    ],
)
def test_classify_harness_matches_1260(client_name: str | None, expected: str) -> None:
    assert classify_harness(client_name) == expected
