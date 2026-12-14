"""One session with a multi-line STRATA_AGENT_SESSION_ID is one session (spec 03a).

The MCP server, the Stop hook, ``strata launch`` and the CLI resolve the id in the same way, or one
session would split in two state files.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from strata import freshness
from strata.launch import make_session_id
from strata.session_state import (
    NUDGE_MIN_READS,
    SessionStateStore,
    resolve_agent_session_id,
    session_id_is_auto,
)

from .test_freshness import _env, _hook_stdin, _make_project, _seed_reads, _session_store, _Spawns

BREAKS = ["\n", "\r", "\r\n", "\x85", "\u2028", "\x00"]


@pytest.mark.parametrize("br", BREAKS)
def test_the_server_resolver_puts_an_explicit_id_on_one_line(br):
    env = {"STRATA_AGENT_SESSION_ID": f"team{br}run"}
    assert resolve_agent_session_id(env) == "team run"
    assert not session_id_is_auto(env)


@pytest.mark.parametrize("br", BREAKS)
def test_the_stop_hook_resolves_to_the_same_id_as_the_server(tmp_path: Path, br):
    env = {"STRATA_AGENT_SESSION_ID": f"team{br}run"}
    store = SessionStateStore(tmp_path / "sessions")
    assert freshness._strata_session_id(env, store) == resolve_agent_session_id(env) == "team run"


def test_an_id_with_nothing_left_is_the_auto_id_everywhere(tmp_path: Path):
    env = {"STRATA_AGENT_SESSION_ID": "\n\x00"}
    store = SessionStateStore(tmp_path / "sessions")
    assert session_id_is_auto(env)
    auto = f"sess_auto_{os.getppid()}"
    assert resolve_agent_session_id(env) == auto
    assert freshness._strata_session_id(env, store) == auto


def test_an_ordinary_explicit_id_is_untouched():
    env = {"STRATA_AGENT_SESSION_ID": "a/b"}
    assert resolve_agent_session_id(env) == "a/b"
    assert resolve_agent_session_id(env) is env["STRATA_AGENT_SESSION_ID"]


def test_the_hook_finds_the_state_the_server_wrote_under_a_multi_line_id(tmp_path, monkeypatch):
    paths = _make_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    store = _session_store(paths)
    _seed_reads(store, NUDGE_MIN_READS, session_id="team run")  # what the server keyed it by
    env = {**_env(paths), "STRATA_AGENT_SESSION_ID": "team\nrun"}
    spawns = _Spawns()
    freshness.run_stop_hook(_hook_stdin(), env=env, spawn_fn=spawns)
    assert [call[0] for call in spawns.calls] == ["team run"]


def test_launch_makes_a_session_id_on_one_line():
    sid = make_session_id("g_be_dev", "be\ndev")
    assert "\n" not in sid
