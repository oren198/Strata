"""B1 (#301): OpenCode as an agent app.

What OpenCode 2.6.7 does, and where it was seen, is in ``strata.opencode_config``
and the ``opencode`` entry of ``strata.agent_apps.APPS``. These tests run the CLI
in a temp project with a temp HOME (like the B0 golden tests), a fake ``opencode``
on PATH where a binary is needed, real ``strata-mcp`` processes driven over stdio
for the session id, and ``node`` for the shipped plugin when it is installed.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

import strata
from strata import opencode_config
from strata.agent_apps import APPS
from strata.freshness import run_stop_hook
from strata.migrator import run_migrations
from strata.session_state import classify_harness, meta_session_id

_SRC = Path(strata.__file__).resolve().parent.parent
_PLUGIN_SRC = Path(strata.__file__).resolve().parent / "_opencode" / "plugin"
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


def _strata(root: Path, *args: str, path_prefix: Path | None = None):
    return subprocess.run(
        [sys.executable, "-m", "strata", *args],
        cwd=root / "project",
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


def _tree(project: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(project)): p.read_bytes()
        for p in sorted(project.rglob("*"))
        if p.is_file() and ".strata" not in p.relative_to(project).parts
    }


# ---------------------------------------------------------------------------
# The descriptor and the client name
# ---------------------------------------------------------------------------


def test_opencode_entry() -> None:
    app = APPS["opencode"]
    assert app.display == "OpenCode"
    assert app.binaries == ("opencode",)
    assert app.client_names == ("opencode",)
    assert app.instruction_files == ("AGENTS.md",)
    assert app.session_id_source == "tool-meta"
    assert app.session_meta_key == "ai.opencode/sessionID"
    assert app.write_back == "plugin"
    assert app.launch is not None
    assert app.doctor_checks is not None


@pytest.mark.parametrize(
    ("client_name", "expected"),
    [
        ("opencode", "opencode"),  # what OpenCode 2.6.7 sends, seen live
        ("claude-code", "claude-code"),
        ("codex-mcp-client", "codex"),
        ("some-other-client", "unknown"),
    ],
)
def test_opencode_sessions_are_counted_under_opencode(client_name: str, expected: str) -> None:
    assert classify_harness(client_name) == expected


def test_meta_session_id_only_for_opencode_and_without_an_explicit_id() -> None:
    meta = {"ai.opencode/sessionID": "ses_abc123"}
    assert meta_session_id(meta, "opencode", env={}) == "ses_abc123"
    assert meta_session_id(meta, "opencode", env={"STRATA_AGENT_SESSION_ID": "x"}) is None
    assert meta_session_id(meta, "codex", env={}) is None
    assert meta_session_id(meta, "claude-code", env={}) is None
    assert meta_session_id({}, "opencode", env={}) is None
    assert meta_session_id(None, "opencode", env={}) is None
    for unsafe in ("../x", "a/b", "", ".hidden", "x" * 200, 7):
        assert meta_session_id({"ai.opencode/sessionID": unsafe}, "opencode", env={}) is None


# ---------------------------------------------------------------------------
# register / unregister
# ---------------------------------------------------------------------------


def test_register_wires_opencode_and_nothing_else(root: Path) -> None:
    project = root / "project"
    done = _strata(root, "register", "--yes", "--harness", "opencode")
    assert done.returncode == 0, done.stderr

    data = json.loads((project / "opencode.json").read_text(encoding="utf-8"))
    assert data == {"mcp": {"servers": {"strata": {"type": "local", "command": ["strata-mcp"]}}}}
    plugin = project / ".opencode" / "plugins" / "strata"
    for name in ("index.js", "package.json"):
        assert (plugin / name).read_bytes() == (_PLUGIN_SRC / name).read_bytes()
    assert "<!-- strata:begin" in (project / "AGENTS.md").read_text(encoding="utf-8")
    assert not (project / ".mcp.json").exists()
    assert not (project / ".claude").exists()
    assert not (root / "home" / ".codex").exists()
    assert "Open OpenCode in this directory: opencode" in done.stdout

    again = _strata(root, "register", "--yes", "--harness", "opencode")
    assert again.returncode == 0, again.stderr
    assert "kept user's opencode.json" in again.stdout
    assert "kept user's .opencode/plugins/strata" in again.stdout


def test_register_keeps_the_users_opencode_json(root: Path) -> None:
    project = root / "project"
    mine = {
        "$schema": "https://opencode.ai/config.json",
        "model": "x/y",
        "mcp": {"servers": {"other": {"type": "local", "command": ["other-mcp"]}}},
    }
    (project / "opencode.json").write_text(json.dumps(mine), encoding="utf-8")

    assert _strata(root, "register", "--yes", "--harness", "opencode").returncode == 0
    data = json.loads((project / "opencode.json").read_text(encoding="utf-8"))
    assert data["model"] == "x/y"
    assert data["mcp"]["servers"]["other"] == mine["mcp"]["servers"]["other"]
    assert data["mcp"]["servers"]["strata"] == opencode_config.MCP_ENTRY

    assert _strata(root, "unregister", "--harness", "opencode").returncode == 0
    assert json.loads((project / "opencode.json").read_text(encoding="utf-8")) == mine


def test_register_refuses_an_opencode_json_it_cannot_read(root: Path) -> None:
    project = root / "project"
    jsonc = '{\n  // a comment OpenCode accepts\n  "model": "x/y",\n}\n'
    (project / "opencode.json").write_text(jsonc, encoding="utf-8")

    done = _strata(root, "register", "--yes", "--harness", "opencode")
    assert done.returncode == 1
    assert "opencode.json exists but is not plain JSON" in done.stderr
    assert "opencode.json could not be merged" in done.stderr
    assert (project / "opencode.json").read_text(encoding="utf-8") == jsonc


def test_unregister_removes_exactly_what_register_added(root: Path) -> None:
    project = root / "project"
    (project / "AGENTS.md").write_text("# Mine\n\nKeep this.\n", encoding="utf-8")
    (project / ".opencode").mkdir()
    (project / ".opencode" / "agent.md").write_text("mine\n", encoding="utf-8")
    before = _tree(project)

    assert _strata(root, "register", "--yes", "--harness", "opencode").returncode == 0
    assert _tree(project) != before
    # no flags: unregister finds OpenCode wired in this project
    dry = _strata(root, "unregister", "--dry-run")
    assert "== opencode ==" in dry.stdout
    assert "opencode.json: would remove mcp.servers.strata entry" in dry.stdout

    done = _strata(root, "unregister")
    assert done.returncode == 0, done.stderr
    assert "== opencode ==" in done.stdout
    after = _tree(project)
    after.pop(".gitignore", None)  # register appends a block; unregister leaves the file
    before.pop(".gitignore", None)
    assert after == before
    assert not (project / "opencode.json").exists()
    assert not (project / ".opencode" / "plugins").exists()


def test_unregister_leaves_edited_opencode_wiring(root: Path) -> None:
    project = root / "project"
    assert _strata(root, "register", "--yes", "--harness", "opencode").returncode == 0
    config = project / "opencode.json"
    data = json.loads(config.read_text(encoding="utf-8"))
    data["mcp"]["servers"]["strata"]["environment"] = {"STRATA_AGENT_SCOPE": "g_root"}
    config.write_text(json.dumps(data), encoding="utf-8")
    (project / ".opencode" / "plugins" / "strata" / "index.js").write_text("// mine\n")

    done = _strata(root, "unregister", "--harness", "opencode")
    assert done.returncode == 1
    assert "mcp.servers.strata entry was edited" in done.stderr
    assert ".opencode/plugins/strata: modified" in done.stderr
    assert json.loads(config.read_text(encoding="utf-8")) == data


def test_unregistering_one_app_keeps_the_agents_md_block_the_other_reads(root: Path) -> None:
    project = root / "project"
    assert (
        _strata(root, "register", "--yes", "--harness", "codex", "--harness", "opencode").returncode
        == 0
    )
    done = _strata(root, "unregister", "--harness", "opencode")
    assert done.returncode == 0, done.stderr
    assert "Strata block left in place (Codex CLI still uses it)" in done.stdout
    assert "<!-- strata:begin" in (project / "AGENTS.md").read_text(encoding="utf-8")

    both = _strata(root, "unregister", "--harness", "codex")
    assert both.returncode == 0, both.stderr
    assert "<!-- strata:begin" not in (project / "AGENTS.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------


def test_doctor_checks_opencode_when_it_is_wired(root: Path) -> None:
    project = root / "project"
    plain = _strata(root, "register", "--yes", "--harness", "claude-code")
    assert plain.returncode == 0, plain.stderr
    assert "OpenCode" not in _strata(root, "doctor").stdout

    assert _strata(root, "register", "--yes", "--harness", "opencode").returncode == 0
    out = _strata(root, "doctor").stdout
    assert "OpenCode MCP entry" in out and "present in opencode.json" in out
    assert "OpenCode plugin" in out and "matches the shipped version" in out
    assert "OpenCode AGENTS.md" in out

    (project / ".opencode" / "plugins" / "strata" / "index.js").write_text("// mine\n")
    done = _strata(root, "doctor")
    assert ".opencode/plugins/strata/ differs from the shipped version" in done.stdout + done.stderr


# ---------------------------------------------------------------------------
# launch
# ---------------------------------------------------------------------------


@_posix_only
def test_launch_runs_opencode_standalone_with_the_binding(root: Path) -> None:
    assert _strata(root, "register", "--yes", "--harness", "opencode").returncode == 0
    bin_dir = root / "bin"
    bin_dir.mkdir()
    seen = root / "seen.json"
    fake = bin_dir / "opencode"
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
        "--harness",
        "opencode",
        "--skip-refresh",
        "--skip-preflight",
        path_prefix=bin_dir,
    )
    assert done.returncode == 0, done.stderr
    got = json.loads(seen.read_text(encoding="utf-8"))
    assert got["argv"] == ["--standalone"]
    assert got["env"]["STRATA_AGENT_SCOPE"] == "g_root"
    assert got["env"]["STRATA_AGENT_SESSION_ID"]

    # the only wired app is the default
    seen.unlink()
    assert (
        _strata(
            root, "launch", "g_root", "--skip-refresh", "--skip-preflight", path_prefix=bin_dir
        ).returncode
        == 0
    )
    assert json.loads(seen.read_text(encoding="utf-8"))["argv"] == ["--standalone"]


@_posix_only
def test_launch_says_when_opencode_is_missing(root: Path) -> None:
    assert _strata(root, "register", "--yes", "--harness", "opencode").returncode == 0
    empty = root / "empty-bin"
    empty.mkdir()
    env_path = f"{empty}{os.pathsep}{Path(sys.executable).parent}"
    done = subprocess.run(
        [sys.executable, "-m", "strata", "launch", "g_root", "--harness", "opencode"]
        + ["--skip-refresh", "--skip-preflight"],
        cwd=root / "project",
        env={**_env(root), "PATH": env_path},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )
    assert done.returncode == 1
    assert "Cannot find 'opencode' on PATH" in done.stderr


# ---------------------------------------------------------------------------
# The session id from the tool call's _meta (real strata-mcp over stdio)
# ---------------------------------------------------------------------------

_HARNESS_LAUNCHER = (
    "import subprocess, sys; sys.exit(subprocess.call([sys.executable, '-m', 'strata.mcp.server']))"
)


def _store(root: Path) -> None:
    strata_dir = root / ".strata"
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
                "scopes": [{"id": "g_root", "name": "Root", "stratum_id": "L0"}],
                "edges": [],
            }
        ),
        encoding="utf-8",
    )
    (strata_dir / "summaries").mkdir(exist_ok=True)
    run_migrations(str(strata_dir / "strata.db"))


def _params(root: Path, session_id: str) -> StdioServerParameters:
    _store(root)
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(_SRC),
        "HOME": str(root),
        "STRATA_AGENT_SCOPE": "g_root",
        "STRATA_AGENT_SESSION_ID": session_id,
    }
    return StdioServerParameters(
        command=sys.executable, args=["-c", _HARNESS_LAUNCHER], env=env, cwd=str(root)
    )


async def _calls(params: StdioServerParameters, client: str, metas: list[dict | None]) -> list:
    """One read and one stats call per entry of *metas*; the stats each call saw."""
    async with (
        stdio_client(params) as (read, write),
        ClientSession(
            read, write, client_info=types.Implementation(name=client, version="2.6.7")
        ) as session,
    ):
        await session.initialize()
        seen = []
        for meta in metas:
            await session.call_tool("strata_read_perspective", {}, meta=meta)
            stats = await session.call_tool("strata_session_stats", {}, meta=meta)
            seen.append(json.loads(stats.content[0].text))  # type: ignore[union-attr]
    return seen


def _states(root: Path) -> dict[str, dict]:
    files = (root / ".strata" / "sessions").glob("*.json")
    return {
        (d := json.loads(f.read_text(encoding="utf-8")))["session_id"]: d
        for f in files
        if ".rolled-" not in f.name
    }


def test_one_server_keeps_each_opencode_session_apart(tmp_path: Path) -> None:
    a, b = {"ai.opencode/sessionID": "ses_A1"}, {"ai.opencode/sessionID": "ses_B2"}
    seen = asyncio.run(_calls(_params(tmp_path, ""), "opencode", [a, a, b]))

    assert [s["session_id"] for s in seen] == ["ses_A1", "ses_A1", "ses_B2"]
    assert [s["reads"] for s in seen] == [1, 2, 1]
    states = _states(tmp_path)
    # no record for the server's own process id: OpenCode's service is its parent
    assert set(states) == {"ses_A1", "ses_B2"}
    assert {s["harness"] for s in states.values()} == {"opencode"}
    assert states["ses_A1"]["tool_calls"] == 4


def test_an_explicit_session_id_still_wins_over_meta(tmp_path: Path) -> None:
    meta = {"ai.opencode/sessionID": "ses_A1"}
    seen = asyncio.run(_calls(_params(tmp_path, "launch-1"), "opencode", [meta]))
    assert seen[0]["session_id"] == "launch-1"
    assert set(_states(tmp_path)) == {"launch-1"}


def test_codex_and_claude_ignore_the_opencode_meta_key(tmp_path: Path) -> None:
    meta = {"ai.opencode/sessionID": "ses_A1"}
    seen = asyncio.run(_calls(_params(tmp_path, ""), "codex-mcp-client", [meta]))
    assert seen[0]["session_id"].startswith("sess_auto_")
    assert set(_states(tmp_path)) == {seen[0]["session_id"]}


def test_an_opencode_call_without_a_usable_id_uses_the_process_id(tmp_path: Path) -> None:
    seen = asyncio.run(
        _calls(_params(tmp_path, ""), "opencode", [None, {"ai.opencode/sessionID": "../x"}])
    )
    assert seen[0]["session_id"].startswith("sess_auto_")
    assert seen[1]["session_id"] == seen[0]["session_id"]
    assert set(_states(tmp_path)) == {seen[0]["session_id"]}


# ---------------------------------------------------------------------------
# The write-back reminder: the hook side and the shipped plugin
# ---------------------------------------------------------------------------


def test_the_hook_starts_no_evaluator_for_the_plugin(tmp_path: Path, monkeypatch) -> None:
    _store(tmp_path)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".strata" / "config.toml").write_text(
        (tmp_path / ".strata" / "config.toml").read_text(encoding="utf-8")
        + "\n[freshness]\nstrict = false\n",
        encoding="utf-8",
    )
    from strata.session_state import SessionStateStore, sessions_dir_for

    store = SessionStateStore(sessions_dir_for(str(tmp_path / ".strata" / "summaries")))
    for _ in range(5):
        store.record_read("ses_A1", "g_root")
    env = {"STRATA_AGENT_SESSION_ID": "ses_A1", "ANTHROPIC_API_KEY": "sk-test-not-used"}
    payload = json.dumps({"session_id": "ses_A1", "transcript_path": "", "stop_hook_active": False})

    spawned: list = []
    run_stop_hook(payload, env=env, spawn_fn=lambda *a: spawned.append(a), background=False)
    assert spawned == []
    run_stop_hook(payload, env=env, spawn_fn=lambda *a: spawned.append(a))
    assert len(spawned) == 1  # what Claude Code and Codex get, unchanged


_NODE = shutil.which("node")

_DRIVER = """
import plugin from %(plugin)s;
const calls = [];
let types;
const events = %(events)s;
const ctx = {
  event: {
    subscribe(opts) {
      types = opts.types;
      return (async function* () {
        for (const e of events) if (opts.types.includes(e.type)) yield e;
      })();
    },
  },
  session: { synthetic: async (input) => { calls.push(input); return { data: {} }; } },
};
const stop = plugin.setup(ctx);
await new Promise((r) => setTimeout(r, 3000));
stop();
console.log(JSON.stringify({ id: plugin.id, types, calls }));
"""


def _run_plugin(tmp_path: Path, events: list[dict], hook_out: str, explicit: str = "") -> dict:
    project = tmp_path / "proj"
    plugin_dir = project / ".opencode" / "plugins" / "strata"
    plugin_dir.mkdir(parents=True)
    for name in ("index.js", "package.json"):
        shutil.copy(_PLUGIN_SRC / name, plugin_dir / name)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    record = tmp_path / "hook.jsonl"
    fake = bin_dir / "strata"
    fake.write_text(
        textwrap.dedent(
            f"""\
            #!{sys.executable}
            import json, os, sys
            with open({str(record)!r}, "a") as f:
                f.write(json.dumps({{"argv": sys.argv[1:], "cwd": os.getcwd(),
                    "id": os.environ.get("STRATA_AGENT_SESSION_ID"),
                    "stdin": json.loads(sys.stdin.read())}}) + "\\n")
            sys.stdout.write({hook_out!r})
            """
        ),
        encoding="utf-8",
    )
    fake.chmod(0o755)
    driver = tmp_path / "driver.mjs"
    driver.write_text(
        _DRIVER
        % {
            "plugin": json.dumps((plugin_dir / "index.js").as_uri()),
            "events": json.dumps(events),
        },
        encoding="utf-8",
    )
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}
    if explicit:
        env["STRATA_AGENT_SESSION_ID"] = explicit
    done = subprocess.run(
        [_NODE, str(driver)], env=env, capture_output=True, encoding="utf-8", timeout=60
    )
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    result["hook"] = (
        [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()]
        if record.exists()
        else []
    )
    result["project"] = str(project)
    return result


_SUCCEEDED = {"type": "session.execution.succeeded", "data": {"sessionID": "ses_A1"}}
_INTERRUPTED = {"type": "session.execution.interrupted", "data": {"sessionID": "ses_B2"}}
_BLOCK = json.dumps({"decision": "block", "reason": "Write back before you finish."})


@_posix_only
@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_plugin_relays_a_block_into_the_session(tmp_path: Path) -> None:
    got = _run_plugin(tmp_path, [_INTERRUPTED, _SUCCEEDED], _BLOCK)

    assert got["id"] == "strata.writeback"
    assert got["types"] == ["session.execution.succeeded"]
    assert len(got["hook"]) == 1
    hook = got["hook"][0]
    assert hook["argv"] == ["freshness-hook", "--no-background"]
    assert hook["cwd"] == got["project"]
    assert hook["id"] == "ses_A1"
    assert hook["stdin"] == {
        "session_id": "ses_A1",
        "transcript_path": "",
        "stop_hook_active": False,
    }
    assert got["calls"] == [
        {
            "sessionID": "ses_A1",
            "text": "Write back before you finish.",
            "description": "Strata: write-back reminder",
            "metadata": {"source": "strata"},
        }
    ]


@_posix_only
@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_plugin_does_nothing_without_a_block(tmp_path: Path) -> None:
    for i, out in enumerate(("", '{"systemMessage": "x"}', "not json")):
        case = tmp_path / f"case{i}"
        case.mkdir()
        got = _run_plugin(case, [_SUCCEEDED], out)
        assert len(got["hook"]) == 1
        assert got["calls"] == []


@_posix_only
@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_plugin_uses_an_explicit_session_id(tmp_path: Path) -> None:
    got = _run_plugin(tmp_path, [_SUCCEEDED], _BLOCK, explicit="launch-1")
    assert got["hook"][0]["id"] == "launch-1"
    assert got["calls"][0]["sessionID"] == "ses_A1"  # the reminder goes to OpenCode's session


# ---------------------------------------------------------------------------
# Plain register only names a detected OpenCode (CEO, 12-28)
# ---------------------------------------------------------------------------


def _plain_register(root: Path, bin_dir: Path):
    """``strata register --yes`` with only *bin_dir* and the interpreter on PATH."""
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
    "OpenCode found on this machine — not wired; add it with: strata register --harness opencode"
)


@_posix_only
def test_plain_register_names_a_found_opencode_and_writes_nothing_for_it(root: Path) -> None:
    bin_dir = root / "bin"
    bin_dir.mkdir()
    (bin_dir / "opencode").write_text("#!/bin/sh\n", encoding="utf-8")
    (bin_dir / "opencode").chmod(0o755)

    done = _plain_register(root, bin_dir)
    assert done.returncode == 0, done.stderr
    assert done.stdout.count(_HINT) == 1
    assert "== opencode ==" not in done.stdout
    assert "== claude-code ==" in done.stdout  # the default, as before
    project = root / "project"
    assert not (project / "opencode.json").exists()
    assert not (project / ".opencode").exists()


@_posix_only
def test_plain_register_says_nothing_about_opencode_when_it_is_not_found(root: Path) -> None:
    bin_dir = root / "bin"
    bin_dir.mkdir()
    done = _plain_register(root, bin_dir)
    assert done.returncode == 0, done.stderr
    assert "OpenCode" not in done.stdout + done.stderr
    assert "opencode" not in done.stdout + done.stderr
    assert not (root / "project" / "opencode.json").exists()


def test_doctor_on_an_opencode_only_project_names_the_app_of_each_failed_check(
    root: Path,
) -> None:
    assert _strata(root, "register", "--yes", "--harness", "opencode").returncode == 0
    done = _strata(root, "doctor")
    out = done.stdout + done.stderr
    assert "MCP server entry (Claude Code):" in out
    assert "Skills (Claude Code):" in out
    assert "[Claude Code only — this project is wired for OpenCode, not Claude Code]" in out
    assert "OpenCode MCP entry: present in opencode.json" in out

    # wired for Claude Code too: the checks read as before
    assert _strata(root, "register", "--yes", "--harness", "claude-code").returncode == 0
    done = _strata(root, "doctor")
    assert "(Claude Code)" not in done.stdout + done.stderr
