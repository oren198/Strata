"""B2 (#333): Antigravity CLI (``agy``) as an agent app.

What Antigravity CLI 1.6.4 does, and where it was verified, is documented in
``strata.agy_config`` and the ``agy`` entry of ``strata.agent_apps.APPS``.
These tests run the CLI in a temp project with a temp HOME, a fake ``agy`` on
PATH where a binary is needed, real ``strata-mcp`` processes driven over stdio
for client classification, and both unit and CLI invocations of
``strata freshness-hook --agy``.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

import strata
from strata import agy_config
from strata.agent_apps import APPS
from strata.freshness import (
    STRICT_BLOCK_REASON,
    STRICT_LAST_REMINDER_REASON,
    run_agy_stop_hook,
)
from strata.migrator import run_migrations
from strata.session_state import (
    SessionStateStore,
    classify_harness,
    compute_writeback_report,
    sessions_dir_for,
)

_SRC = Path(strata.__file__).resolve().parent.parent
_posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell fakes")


def _env(root: Path, path_prefix: Path | None = None) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("STRATA_", "JUDGE_", "ANTHROPIC_", "CODEX_", "XDG_"))
    }
    env.update(
        HOME=str(root / "home"),
        CODEX_HOME=str(root / "home" / ".codex"),
        XDG_CONFIG_HOME=str(root / "home" / ".config"),
        PYTHONPATH=str(_SRC),
        PYTHONIOENCODING="utf-8",
        COLUMNS="80",
        NO_COLOR="1",
    )
    if path_prefix is not None:
        env["PATH"] = f"{path_prefix}{os.pathsep}{env.get('PATH', '')}"
    return env


def _strata(root: Path, *args: str, path_prefix: Path | None = None, cwd: Path | None = None):
    return subprocess.run(
        [sys.executable, "-m", "strata", *args],
        cwd=cwd or (root / "project"),
        env=_env(root, path_prefix),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )


@pytest.fixture
def root(tmp_path: Path) -> Path:
    base = tmp_path.resolve()
    (base / "home").mkdir()
    (base / "project" / ".git").mkdir(parents=True)
    return base


def _tree(directory: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(directory)): p.read_bytes()
        for p in sorted(directory.rglob("*"))
        if p.is_file() and ".strata" not in p.relative_to(directory).parts
    }


def _store(project: Path) -> None:
    strata_dir = project / ".strata"
    strata_dir.mkdir(parents=True, exist_ok=True)
    (strata_dir / "config.toml").write_text(
        'db = ".strata/strata.db"\n'
        'fleet_yaml = ".strata/fleet.yaml"\n'
        'summaries_dir = ".strata/summaries"\n',
        encoding="utf-8",
    )
    (strata_dir / "fleet.yaml").write_text(
        yaml.dump(
            {
                "strata": [{"id": "L0", "name": "root", "ordinal": 0}],
                "scopes": [
                    {
                        "id": "g_root",
                        "name": "Root",
                        "stratum_id": "L0",
                        "permitted_skills": ["dev", "review"],
                        "default_skill": "dev",
                    }
                ],
                "edges": [],
            }
        ),
        encoding="utf-8",
    )
    (strata_dir / "summaries").mkdir(exist_ok=True)
    run_migrations(str(strata_dir / "strata.db"))


# ---------------------------------------------------------------------------
# Descriptor and client classification
# ---------------------------------------------------------------------------


def test_agy_entry() -> None:
    app = APPS["agy"]
    assert app.display == "Antigravity CLI"
    assert app.binaries == ("agy",)
    assert app.home_dirs == (".gemini/antigravity-cli",)
    assert app.client_names == ("antigravity",)
    assert app.instruction_files == ("AGENTS.md",)
    assert app.session_id_source == "hook-parent"
    assert app.write_back == "stop-hook"
    assert app.skills_dir is None
    assert app.wired_when_detected is False
    assert app.detected_hint is not None
    assert "strata register --harness agy" in app.detected_hint
    assert app.launch is not None
    assert app.doctor_checks is not None


@pytest.mark.parametrize(
    ("client_name", "expected"),
    [
        ("antigravity-client", "agy"),  # what agy 1.6.4 sends, verified live
        ("Antigravity", "agy"),
        ("claude-code", "claude-code"),
        ("codex-mcp-client", "codex"),
        ("opencode", "opencode"),
        ("some-other-client", "unknown"),
    ],
)
def test_agy_sessions_classify_under_agy(client_name: str, expected: str) -> None:
    assert classify_harness(client_name) == expected


_HARNESS_LAUNCHER = (
    "import subprocess, sys; sys.exit(subprocess.call([sys.executable, '-m', 'strata.mcp.server']))"
)


async def _connect_and_read(params: StdioServerParameters, client_name: str) -> dict:
    async with (
        stdio_client(params) as (read, write),
        ClientSession(
            read, write, client_info=types.Implementation(name=client_name, version="v1.0.0")
        ) as session,
    ):
        await session.initialize()
        await session.call_tool("strata_read_perspective", {})
        stats = await session.call_tool("strata_session_stats", {})
        return json.loads(stats.content[0].text)  # type: ignore[union-attr]


def test_real_mcp_server_records_agy_client_name(tmp_path: Path) -> None:
    _store(tmp_path)
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(_SRC),
        "HOME": str(tmp_path),
        "STRATA_AGENT_SCOPE": "g_root",
        "STRATA_AGENT_SKILL": "dev",
        "STRATA_AGENT_SESSION_ID": "sess-agy-1",
    }
    params = StdioServerParameters(
        command=sys.executable, args=["-c", _HARNESS_LAUNCHER], env=env, cwd=str(tmp_path)
    )
    asyncio.run(_connect_and_read(params, "antigravity-client"))

    store = SessionStateStore(sessions_dir_for(tmp_path / ".strata" / "summaries"))
    state = store.read("sess-agy-1")
    assert state is not None
    assert state.harness == "agy"

    report = compute_writeback_report(store, include_open=True)
    agy_row = next(r for r in report.rows if r.harness == "agy")
    assert agy_row.n == 1


# ---------------------------------------------------------------------------
# register / unregister
# ---------------------------------------------------------------------------


def test_register_wires_agy_clean_home_and_is_idempotent(root: Path) -> None:
    project = root / "project"
    home = root / "home"
    done = _strata(root, "register", "--yes", "--harness", "agy")
    assert done.returncode == 0, done.stderr

    mcp_path = project / ".agents" / "mcp_config.json"
    hooks_path = project / ".agents" / "hooks.json"
    assert json.loads(mcp_path.read_text(encoding="utf-8")) == {
        "mcpServers": {"strata": {"command": "strata-mcp"}}
    }
    assert json.loads(hooks_path.read_text(encoding="utf-8")) == {
        "strata-freshness": {
            "Stop": [
                {
                    "type": "command",
                    "command": "strata freshness-hook --agy",
                    "timeout": 30,
                }
            ]
        }
    }
    assert "<!-- strata:begin" in (project / "AGENTS.md").read_text(encoding="utf-8")

    # Never touches ~/.gemini/* or other harnesses
    assert not (home / ".gemini").exists()
    assert not (project / ".mcp.json").exists()
    assert not (project / ".claude").exists()
    assert not (project / "opencode.json").exists()
    assert not (home / ".codex").exists()
    assert "Open Antigravity CLI in this directory: agy" in done.stdout

    # Second register changes nothing
    before_second = _tree(project)
    again = _strata(root, "register", "--yes", "--harness", "agy")
    assert again.returncode == 0, again.stderr
    assert _tree(project) == before_second
    assert "kept user's .agents/mcp_config.json" in again.stdout
    assert "kept user's .agents/hooks.json" in again.stdout


def test_register_keeps_existing_home_and_project_settings_and_unregister_restores_bytes(
    root: Path,
) -> None:
    project = root / "project"
    home = root / "home"

    # Existing user settings under HOME (~/.gemini/*) — must stay byte-identical throughout.
    (home / ".gemini" / "antigravity-cli").mkdir(parents=True)
    (home / ".gemini" / "config").mkdir(parents=True)
    user_settings_bytes = b'{\n  "model": "gemini-4-neon-high",\n  "notifications": true\n}\n'
    user_global_mcp_bytes = (
        b'{\n  "mcpServers": {\n    "global-db": {"command": "db-mcp"}\n  }\n}\n'
    )
    user_global_hooks_bytes = b'{\n  "global-lint": {"PostToolUse": []}\n}\n'
    (home / ".gemini" / "antigravity-cli" / "settings.json").write_bytes(user_settings_bytes)
    (home / ".gemini" / "config" / "mcp_config.json").write_bytes(user_global_mcp_bytes)
    (home / ".gemini" / "config" / "hooks.json").write_bytes(user_global_hooks_bytes)

    # Existing project .agents configs and AGENTS.md
    (project / ".agents").mkdir()
    user_mcp = {
        "otherTopKey": True,
        "mcpServers": {"other": {"command": "other-mcp", "args": ["--flag"]}},
    }
    user_hooks = {
        "my-lint": {
            "PostToolUse": [
                {"matcher": "run_command", "hooks": [{"type": "command", "command": "./lint.sh"}]}
            ]
        }
    }
    user_mcp_bytes = (json.dumps(user_mcp, indent=2) + "\n").encode("utf-8")
    user_hooks_bytes = (json.dumps(user_hooks, indent=2) + "\n").encode("utf-8")
    user_agents_bytes = b"# Project instructions\n\nKeep this section.\n"
    (project / ".agents" / "mcp_config.json").write_bytes(user_mcp_bytes)
    (project / ".agents" / "hooks.json").write_bytes(user_hooks_bytes)
    (project / "AGENTS.md").write_bytes(user_agents_bytes)

    home_before = _tree(home)

    done = _strata(root, "register", "--yes", "--harness", "agy")
    assert done.returncode == 0, done.stderr

    # HOME untouched byte-for-byte
    assert _tree(home) == home_before

    # Project configs keep user keys/entries alongside Strata's
    mcp_after = json.loads((project / ".agents" / "mcp_config.json").read_text(encoding="utf-8"))
    assert mcp_after["otherTopKey"] is True
    assert mcp_after["mcpServers"]["other"] == user_mcp["mcpServers"]["other"]
    assert mcp_after["mcpServers"]["strata"] == agy_config.MCP_ENTRY

    hooks_after = json.loads((project / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    assert hooks_after["my-lint"] == user_hooks["my-lint"]
    assert hooks_after["strata-freshness"] == agy_config.HOOK_ENTRY

    # Unregister restores project configs & AGENTS.md byte-for-byte, HOME untouched
    undone = _strata(root, "unregister", "--harness", "agy")
    assert undone.returncode == 0, undone.stderr
    assert _tree(home) == home_before
    assert (project / ".agents" / "mcp_config.json").read_bytes() == user_mcp_bytes
    assert (project / ".agents" / "hooks.json").read_bytes() == user_hooks_bytes
    assert (project / "AGENTS.md").read_bytes() == user_agents_bytes


def test_unregister_removes_files_register_created_on_clean_project(root: Path) -> None:
    project = root / "project"
    (project / "AGENTS.md").write_text("# Mine\n\nKeep this.\n", encoding="utf-8")
    before = _tree(project)

    assert _strata(root, "register", "--yes", "--harness", "agy").returncode == 0
    assert _tree(project) != before

    # Auto-detects wired agy on unregister with no flags
    dry = _strata(root, "unregister", "--dry-run")
    assert "== agy ==" in dry.stdout
    assert ".agents/mcp_config.json: would remove mcpServers.strata entry" in dry.stdout
    assert ".agents/hooks.json: would remove strata-freshness Stop hook" in dry.stdout

    done = _strata(root, "unregister")
    assert done.returncode == 0, done.stderr
    assert "== agy ==" in done.stdout
    after = _tree(project)
    after.pop(".gitignore", None)
    before.pop(".gitignore", None)
    assert after == before
    assert not (project / ".agents").exists()


def test_unregister_preserves_preexisting_empty_mcp_config_and_hooks_json(root: Path) -> None:
    project = root / "project"
    (project / ".agents").mkdir()
    mcp_path = project / ".agents" / "mcp_config.json"
    hooks_path = project / ".agents" / "hooks.json"
    mcp_path.write_bytes(b"{}\n")
    hooks_path.write_bytes(b"{}\n")

    assert _strata(root, "register", "--yes", "--harness", "agy").returncode == 0
    assert "strata" in json.loads(mcp_path.read_text(encoding="utf-8"))["mcpServers"]
    assert "strata-freshness" in json.loads(hooks_path.read_text(encoding="utf-8"))

    done = _strata(root, "unregister", "--harness", "agy")
    assert done.returncode == 0, done.stderr
    # Must NOT delete files the user already had — restore to empty object
    assert mcp_path.exists()
    assert mcp_path.read_bytes() == b"{}\n"
    assert hooks_path.exists()
    assert hooks_path.read_bytes() == b"{}\n"


def test_register_refuses_unreadable_agy_configs(root: Path) -> None:
    project = root / "project"
    (project / ".agents").mkdir()
    bad_mcp = "{not valid json\n"
    bad_hooks = "[]\n"
    (project / ".agents" / "mcp_config.json").write_text(bad_mcp, encoding="utf-8")
    (project / ".agents" / "hooks.json").write_text(bad_hooks, encoding="utf-8")

    done = _strata(root, "register", "--yes", "--harness", "agy")
    assert done.returncode == 1
    assert ".agents/mcp_config.json" in done.stderr
    assert ".agents/hooks.json" in done.stderr
    assert (project / ".agents" / "mcp_config.json").read_text(encoding="utf-8") == bad_mcp
    assert (project / ".agents" / "hooks.json").read_text(encoding="utf-8") == bad_hooks


def test_unregister_leaves_edited_agy_wiring(root: Path) -> None:
    project = root / "project"
    assert _strata(root, "register", "--yes", "--harness", "agy").returncode == 0

    mcp_path = project / ".agents" / "mcp_config.json"
    mcp_data = json.loads(mcp_path.read_text(encoding="utf-8"))
    mcp_data["mcpServers"]["strata"]["env"] = {"STRATA_AGENT_SCOPE": "g_root"}
    mcp_path.write_text(json.dumps(mcp_data, indent=2) + "\n", encoding="utf-8")

    hooks_path = project / ".agents" / "hooks.json"
    hooks_data = json.loads(hooks_path.read_text(encoding="utf-8"))
    hooks_data["strata-freshness"]["Stop"][0]["timeout"] = 60
    hooks_path.write_text(json.dumps(hooks_data, indent=2) + "\n", encoding="utf-8")

    done = _strata(root, "unregister", "--harness", "agy")
    assert done.returncode == 1
    assert "mcpServers.strata entry was edited" in done.stderr
    assert "strata-freshness Stop hook was edited" in done.stderr
    assert json.loads(mcp_path.read_text(encoding="utf-8")) == mcp_data
    assert json.loads(hooks_path.read_text(encoding="utf-8")) == hooks_data


def test_unregistering_agy_keeps_agents_md_while_other_app_is_wired(root: Path) -> None:
    project = root / "project"
    assert (
        _strata(root, "register", "--yes", "--harness", "codex", "--harness", "agy").returncode == 0
    )
    done = _strata(root, "unregister", "--harness", "agy")
    assert done.returncode == 0, done.stderr
    assert "Strata block left in place (Codex CLI still uses it)" in done.stdout
    assert "<!-- strata:begin" in (project / "AGENTS.md").read_text(encoding="utf-8")

    both = _strata(root, "unregister", "--harness", "codex")
    assert both.returncode == 0, both.stderr
    assert "<!-- strata:begin" not in (project / "AGENTS.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Plain register detection hint
# ---------------------------------------------------------------------------


def _plain_register(root: Path, bin_dir: Path):
    return subprocess.run(
        [sys.executable, "-m", "strata", "register", "--yes"],
        cwd=root / "project",
        env={**_env(root), "PATH": f"{bin_dir}{os.pathsep}{Path(sys.executable).parent}"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )


_HINT = (
    "Antigravity CLI found on this machine — not wired; add it with: strata register --harness agy"
)


@_posix_only
def test_plain_register_names_found_agy_and_writes_nothing_for_it(root: Path) -> None:
    bin_dir = root / "bin"
    bin_dir.mkdir()
    (bin_dir / "agy").write_text("#!/bin/sh\n", encoding="utf-8")
    (bin_dir / "agy").chmod(0o755)

    done = _plain_register(root, bin_dir)
    assert done.returncode == 0, done.stderr
    assert done.stdout.count(_HINT) == 1
    assert "== agy ==" not in done.stdout
    assert "== claude-code ==" in done.stdout
    assert not (root / "project" / ".agents").exists()


@_posix_only
def test_plain_register_says_nothing_about_agy_when_not_found(root: Path) -> None:
    bin_dir = root / "bin"
    bin_dir.mkdir()
    done = _plain_register(root, bin_dir)
    assert done.returncode == 0, done.stderr
    assert "Antigravity CLI" not in done.stdout + done.stderr
    assert not (root / "project" / ".agents").exists()


# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------


def test_doctor_checks_agy_good_and_broken(root: Path) -> None:
    assert _strata(root, "register", "--yes", "--harness", "claude-code").returncode == 0
    assert "Antigravity CLI" not in _strata(root, "doctor").stdout

    # Separate clean project wired ONLY for agy
    project2 = root / "project2"
    (project2 / ".git").mkdir(parents=True)
    assert _strata(root, "register", "--yes", "--harness", "agy", cwd=project2).returncode == 0
    good = _strata(root, "doctor", cwd=project2)
    out = good.stdout + good.stderr
    assert "Antigravity CLI MCP entry: present in .agents/mcp_config.json" in out
    assert "Antigravity CLI Stop hook: present in .agents/hooks.json" in out
    assert "Antigravity CLI AGENTS.md: AGENTS.md carries the Strata block" in out
    assert "[Claude Code only — this project is wired for Antigravity CLI, not Claude Code]" in out

    # Break the setup: remove Stop hook entry and corrupt mcp_config.json
    (project2 / ".agents" / "hooks.json").write_text("{}\n", encoding="utf-8")
    (project2 / ".agents" / "mcp_config.json").write_text("{broken\n", encoding="utf-8")
    # Keep AGENTS.md wired? Wait: wired() needs at least one of mcp/hooks; leave a valid
    # edited hook so agy is still considered wired while mcp_config.json is broken!
    (project2 / ".agents" / "hooks.json").write_text(
        json.dumps({"strata-freshness": {"Stop": []}}) + "\n", encoding="utf-8"
    )
    broken = _strata(root, "doctor", cwd=project2)
    broken_out = broken.stdout + broken.stderr
    assert "Antigravity CLI MCP entry:" in broken_out
    assert "not valid JSON" in broken_out
    assert "Antigravity CLI Stop hook:" in broken_out
    assert "differs from the shipped version" in broken_out


# ---------------------------------------------------------------------------
# launch
# ---------------------------------------------------------------------------


@_posix_only
def test_launch_runs_agy_no_server_with_scope_and_skill(root: Path) -> None:
    project = root / "project"
    assert _strata(root, "register", "--yes", "--harness", "agy").returncode == 0
    # Configure a scope with permitted_skills so --skill is validated and exported
    fleet_path = project / ".strata" / "fleet.yaml"
    fleet_data = yaml.safe_load(fleet_path.read_text(encoding="utf-8"))
    fleet_data["scopes"][0]["permitted_skills"] = ["dev", "review"]
    fleet_data["scopes"][0]["default_skill"] = "dev"
    fleet_path.write_text(yaml.dump(fleet_data), encoding="utf-8")

    bin_dir = root / "bin"
    bin_dir.mkdir()
    seen = root / "seen.json"
    fake = bin_dir / "agy"
    fake.write_text(
        textwrap.dedent(
            f"""\
            #!{sys.executable}
            import json, os, sys
            keys = ("STRATA_AGENT_SCOPE", "STRATA_AGENT_SKILL", "STRATA_AGENT_SESSION_ID")
            env = {{k: os.environ.get(k) for k in keys}}
            json.dump({{"argv": sys.argv[1:], "env": env}}, open({str(seen)!r}, "w"))
            """
        ),
        encoding="utf-8",
    )
    fake.chmod(0o755)

    done = _strata(
        root,
        "launch",
        "g_root",
        "--skill",
        "review",
        "--harness",
        "agy",
        "--skip-refresh",
        "--skip-preflight",
        path_prefix=bin_dir,
    )
    assert done.returncode == 0, done.stderr
    got = json.loads(seen.read_text(encoding="utf-8"))
    assert got["argv"] == ["--no-server"]
    assert got["env"]["STRATA_AGENT_SCOPE"] == "g_root"
    assert got["env"]["STRATA_AGENT_SKILL"] == "review"
    assert got["env"]["STRATA_AGENT_SESSION_ID"]

    # When agy is the only wired app, launch picks it without --harness
    seen.unlink()
    auto = _strata(
        root, "launch", "g_root", "--skip-refresh", "--skip-preflight", path_prefix=bin_dir
    )
    assert auto.returncode == 0, auto.stderr
    got2 = json.loads(seen.read_text(encoding="utf-8"))
    assert got2["argv"] == ["--no-server"]
    assert got2["env"]["STRATA_AGENT_SCOPE"] == "g_root"
    assert got2["env"]["STRATA_AGENT_SKILL"] == "dev"


@_posix_only
def test_launch_says_when_agy_is_missing(root: Path) -> None:
    assert _strata(root, "register", "--yes", "--harness", "agy").returncode == 0
    empty = root / "empty-bin"
    empty.mkdir()
    env_path = f"{empty}{os.pathsep}{Path(sys.executable).parent}"
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "strata",
            "launch",
            "g_root",
            "--harness",
            "agy",
            "--skip-refresh",
            "--skip-preflight",
        ],
        cwd=root / "project",
        env={**_env(root), "PATH": env_path},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )
    assert done.returncode == 1
    assert "Cannot find 'agy' on PATH" in done.stderr


# ---------------------------------------------------------------------------
# Write-back reminder Stop hook (`strata freshness-hook --agy`)
# ---------------------------------------------------------------------------


def _agy_stop_payload(**overrides: object) -> str:
    base: dict[str, object] = {
        "hookEventName": "Stop",
        "conversationId": "conv-root-1",
        "rootConversationId": "conv-root-1",
        "terminationReason": "NO_TOOL_CALL",
        "fullyIdle": True,
        "continuationActive": False,
        "transcriptPath": "",
        "cwd": "/tmp/proj",
        "executionNum": 0,
    }
    base.update(overrides)
    return json.dumps(base)


def test_agy_stop_hook_reminds_on_finished_session_skips_continuation_and_caps_at_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _store(tmp_path)
    monkeypatch.chdir(tmp_path)
    store = SessionStateStore(sessions_dir_for(tmp_path / ".strata" / "summaries"))
    store.record_read("sess-agy-cap", "g_root", harness="agy")
    store.record_tool_call("sess-agy-cap")
    env = {"STRATA_AGENT_SESSION_ID": "sess-agy-cap"}

    # Turn 1 finished: first reminder -> decision "continue"
    out1 = io.StringIO()
    assert run_agy_stop_hook(_agy_stop_payload(), env=env, out=out1) == 0
    assert json.loads(out1.getvalue()) == {"decision": "continue", "reason": STRICT_BLOCK_REASON}

    # Continuation of Turn 1: continuationActive=True -> must skip so our own continue never loops
    out_cont = io.StringIO()
    assert run_agy_stop_hook(_agy_stop_payload(continuationActive=True), env=env, out=out_cont) == 0
    assert json.loads(out_cont.getvalue()) == {}

    # Turn 2 finished (continuationActive reset to False, still no strata tool calls since block 1):
    # second (last) reminder -> decision "continue"
    out2 = io.StringIO()
    assert run_agy_stop_hook(_agy_stop_payload(), env=env, out=out2) == 0
    assert json.loads(out2.getvalue()) == {
        "decision": "continue",
        "reason": STRICT_LAST_REMINDER_REASON,
    }

    # Turn 3 finished: capped at 2 reminders per session -> "{}"
    out3 = io.StringIO()
    assert run_agy_stop_hook(_agy_stop_payload(), env=env, out=out3) == 0
    assert json.loads(out3.getvalue()) == {}


@pytest.mark.parametrize(
    "reason",
    [
        "USER_CANCELED",
        "ERROR",
        "MAX_INVOCATIONS",
        "MAX_FORCED_INVOCATIONS",
        "MAX_TOKEN_BUDGET_EXCEEDED",
        "TERMINAL_STEP_TYPE",
        "TERMINAL_CUSTOM_HOOK",
        "INJECTED_RESPONSE",
        "",
    ],
)
def test_agy_stop_hook_never_fires_after_interrupt_or_non_finished_reason(
    reason: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _store(tmp_path)
    monkeypatch.chdir(tmp_path)
    store = SessionStateStore(sessions_dir_for(tmp_path / ".strata" / "summaries"))
    store.record_read("sess-agy-int", "g_root", harness="agy")
    env = {"STRATA_AGENT_SESSION_ID": "sess-agy-int"}

    out = io.StringIO()
    assert run_agy_stop_hook(_agy_stop_payload(terminationReason=reason), env=env, out=out) == 0
    assert json.loads(out.getvalue()) == {}
    state = store.read("sess-agy-int")
    assert state is not None
    assert state.strict_blocks == 0


def test_agy_stop_hook_skips_when_not_fully_idle_or_subagent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _store(tmp_path)
    monkeypatch.chdir(tmp_path)
    store = SessionStateStore(sessions_dir_for(tmp_path / ".strata" / "summaries"))
    store.record_read("sess-agy-guard", "g_root", harness="agy")
    env = {"STRATA_AGENT_SESSION_ID": "sess-agy-guard"}

    out_busy = io.StringIO()
    assert run_agy_stop_hook(_agy_stop_payload(fullyIdle=False), env=env, out=out_busy) == 0
    assert json.loads(out_busy.getvalue()) == {}

    out_sub = io.StringIO()
    assert (
        run_agy_stop_hook(
            _agy_stop_payload(conversationId="sub-1", rootConversationId="root-1"),
            env=env,
            out=out_sub,
        )
        == 0
    )
    assert json.loads(out_sub.getvalue()) == {}


def test_agy_stop_hook_silent_after_writeback_or_closeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _store(tmp_path)
    monkeypatch.chdir(tmp_path)
    store = SessionStateStore(sessions_dir_for(tmp_path / ".strata" / "summaries"))
    store.record_read("sess-agy-done", "g_root", harness="agy")
    store.record_decline("sess-agy-done", harness="agy")
    env = {"STRATA_AGENT_SESSION_ID": "sess-agy-done"}

    out = io.StringIO()
    assert run_agy_stop_hook(_agy_stop_payload(), env=env, out=out) == 0
    assert json.loads(out.getvalue()) == {}


@pytest.mark.parametrize("bad_stdin", ["", "not json", "{broken", "[]", "123", "null"])
def test_agy_stop_hook_malformed_stdin_outputs_empty_json_and_exits_zero(
    bad_stdin: str, root: Path
) -> None:
    out = io.StringIO()
    assert run_agy_stop_hook(bad_stdin, env={}, out=out) == 0
    assert json.loads(out.getvalue()) == {}

    # Also verify through the real CLI entrypoint
    done = subprocess.run(
        [sys.executable, "-m", "strata", "freshness-hook", "--agy"],
        cwd=root / "project",
        env=_env(root),
        input=bad_stdin,
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )
    assert done.returncode == 0
    assert json.loads(done.stdout) == {}


def test_agy_stop_hook_cli_works_from_dot_agents_cwd(root: Path) -> None:
    project = root / "project"
    assert _strata(root, "register", "--yes", "--harness", "agy").returncode == 0
    store = SessionStateStore(sessions_dir_for(project / ".strata" / "summaries"))
    store.record_read("sess-agy-cli", "g_root", harness="agy")

    env = {**_env(root), "STRATA_AGENT_SESSION_ID": "sess-agy-cli"}
    # agy executes hooks with cwd set to the directory containing hooks.json (<project>/.agents)
    done = subprocess.run(
        [sys.executable, "-m", "strata", "freshness-hook", "--agy"],
        cwd=project / ".agents",
        env=env,
        input=_agy_stop_payload(),
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"decision": "continue", "reason": STRICT_BLOCK_REASON}


def test_agy_stop_hook_does_not_forward_transcript_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _store(tmp_path)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".strata" / "config.toml").write_text(
        (tmp_path / ".strata" / "config.toml").read_text(encoding="utf-8")
        + "\n[freshness]\nstrict = false\n",
        encoding="utf-8",
    )
    store = SessionStateStore(sessions_dir_for(tmp_path / ".strata" / "summaries"))
    store.record_read("sess-agy-bg", "g_root", harness="agy")
    env = {
        "STRATA_AGENT_SESSION_ID": "sess-agy-bg",
        "ANTHROPIC_API_KEY": "sk-test-not-used",
    }
    spawned: list[tuple[str, str, dict[str, str]]] = []
    out = io.StringIO()
    payload = _agy_stop_payload(transcriptPath="/tmp/agy/brain/conv-1/transcript_full.jsonl")

    assert (
        run_agy_stop_hook(
            payload,
            env=env,
            out=out,
            spawn_fn=lambda sid, tp, e: spawned.append((sid, tp, e)),
        )
        == 0
    )
    assert json.loads(out.getvalue()) == {}
    assert len(spawned) == 1
    assert spawned[0][0] == "sess-agy-bg"
    assert spawned[0][1] == ""
