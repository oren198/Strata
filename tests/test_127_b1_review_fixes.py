"""Regression tests for the B1 review fixes."""

from __future__ import annotations

import json
from pathlib import Path

from strata import binding_persist as bp
from strata import opencode_config
from strata.agent_wiring import (
    RegisterContext,
    register_opencode,
)
from strata.mcp import server


def _register_context(root: Path) -> RegisterContext:
    return RegisterContext(
        project_root=root,
        diff_mode=False,
        adopted_store=None,
        config_toml_already_registered=False,
        glyph=lambda text: text,
        rel=lambda path: path,
        emit_action_line=lambda text: None,
        act=lambda *args, **kwargs: None,
        report_self_update=lambda *args, **kwargs: None,
        seeded_binding_hint=lambda: (True, "g_a"),
        mcp_entry_is_migratable=lambda *args: False,
    )


def _explicit_id_server(tmp_path, monkeypatch, *, shared: bool) -> None:
    monkeypatch.setattr(server, "_sessions_dir", str(tmp_path))
    monkeypatch.setattr(server, "_AGENT_SESSION_ID", "launch-1")
    monkeypatch.setenv("STRATA_AGENT_SESSION_ID", "launch-1")
    monkeypatch.setattr(server, "_HARNESS_TOKEN", "")
    monkeypatch.setattr(server, "_HARNESS", None)  # unknown until the first request
    monkeypatch.setattr(server, "_SESSIONS_NAMED", shared)
    monkeypatch.setattr(server, "_REBINDS", [("g_a", None)] if shared else [])
    monkeypatch.setattr(server, "_UNRESOLVED", False)
    monkeypatch.setattr(server, "_STARTUP_ERRORS_CONFIG", [])


def test_a_shared_server_with_an_explicit_id_restores_the_rebind_after_reconnect(
    tmp_path, monkeypatch
) -> None:
    _explicit_id_server(tmp_path, monkeypatch, shared=True)
    monkeypatch.setattr(server, "_AGENT_SCOPE", "g_b")
    monkeypatch.setattr(server, "_AGENT_SKILL", None)
    monkeypatch.setattr(server, "_SESSIONS_SEEN", {"ses_A", "ses_B"})
    monkeypatch.setattr(server, "_REBINDS_CONFIRMED", {"ses_A": 1})  # ses_B still owes
    server._persist_binding()
    body = json.loads(bp.binding_path(tmp_path, "launch-1").read_text(encoding="utf-8"))
    assert body["harness_token"] == bp.harness_token()
    assert body["scope_id"] == "g_b"

    # the reconnect: a new process starts on the launch scope, nothing known yet
    monkeypatch.setattr(server, "_AGENT_SCOPE", "g_a")
    monkeypatch.setattr(server, "_SESSIONS_NAMED", False)
    monkeypatch.setattr(server, "_REBINDS", [])
    monkeypatch.setattr(server, "_resolve_bind", lambda fleet, scope, skill: (skill, []))
    server._restore_persisted_binding(object())
    assert server._AGENT_SCOPE == "g_b"
    assert server._REBINDS, "every session must be asked after the reconnect"
    assert server._SESSIONS_NAMED is True


def test_a_server_one_session_owns_with_an_explicit_id_persists_nothing(
    tmp_path, monkeypatch
) -> None:
    _explicit_id_server(tmp_path, monkeypatch, shared=False)
    monkeypatch.setattr(server, "_AGENT_SCOPE", "g_b")
    monkeypatch.setattr(server, "_AGENT_SKILL", None)
    server._persist_binding()
    assert not bp.binding_path(tmp_path, "launch-1").exists()


def _persisted_rebound_from(tmp_path):
    body = json.loads(bp.binding_path(tmp_path, "launch-1").read_text(encoding="utf-8"))
    return body.get("rebound_from")


def test_a_reconnect_keeps_the_stop_only_while_a_session_still_owes_a_confirmation(
    tmp_path, monkeypatch
) -> None:
    _explicit_id_server(tmp_path, monkeypatch, shared=True)
    monkeypatch.setattr(server, "_AGENT_SCOPE", "g_b")
    monkeypatch.setattr(server, "_AGENT_SKILL", None)
    monkeypatch.setattr(server, "_SESSIONS_SEEN", {"ses_A", "ses_B"})
    monkeypatch.setattr(server, "_NO_ID_SEEN", False)
    monkeypatch.setattr(server, "_REBINDS_CONFIRMED", {"ses_A": 1, "ses_B": 0})
    server._persist_binding()
    assert _persisted_rebound_from(tmp_path), "ses_B has not confirmed: the stop is kept"

    monkeypatch.setattr(server, "_REBINDS_CONFIRMED", {"ses_A": 1, "ses_B": 1})
    server._persist_binding()
    assert not _persisted_rebound_from(tmp_path), "everyone confirmed: no stop after reconnect"

    monkeypatch.setattr(server, "_NO_ID_SEEN", True)
    server._persist_binding()
    assert _persisted_rebound_from(tmp_path), "a no-id caller has not confirmed"
    assert server._REBINDS, "the in-memory guard is never cleared by this"


def test_a_jsonc_config_is_left_byte_identical_and_the_exact_entry_is_printed(
    tmp_path, capsys, monkeypatch
) -> None:
    config = tmp_path / "opencode.jsonc"
    original = '{\n  // keep this comment\n  "model": "x/y",\n}\n'
    config.write_text(original, encoding="utf-8")
    monkeypatch.setattr("strata.agent_wiring._seed_agents_md", lambda ctx: None)

    context = _register_context(tmp_path)
    context.unreadable = []
    register_opencode(context)

    error = capsys.readouterr().err
    assert config.read_text(encoding="utf-8") == original
    assert f"mcp.servers.strata = {json.dumps(opencode_config.MCP_ENTRY)}" in error
