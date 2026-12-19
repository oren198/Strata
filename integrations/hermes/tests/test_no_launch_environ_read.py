"""Maintainer review 6426257205 (hermes-agent #170279): the plugin never reads the launch
process's ``os.environ`` for a PROFILE setting. A named profile's values live in Hermes's secret
scope; ``os.environ`` is another profile's. So (1) ``_warn_old_setup`` is gone (it read
``os.environ`` and could warn for a different profile), and (2) ``_read`` has no ``os.environ``
fallback when ``agent.secret_scope`` cannot be imported: it returns "" and says so once.

Every value is a dummy. Settings are injected through a fake ``agent.secret_scope``, never through
the environment."""

from __future__ import annotations

import logging
import os
import sys
import types
from pathlib import Path

import pytest
from agent import secret_scope as ss
from plugin_loader import load_plugin

OTHER_PROFILE = {
    "STRATA_AGENT_SCOPE": "g_other_profile",
    "JUDGE_API_KEY": "dummy-other-judge-key-1111",
    "ANTHROPIC_AUTH_TOKEN": "dummy-other-auth-token-2222",
    "ANTHROPIC_BASE_URL": "https://dummy-other-base.invalid",
}


@pytest.fixture
def plugin(monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    for name in list(os.environ):
        if name.startswith(("STRATA_", "JUDGE_", "ANTHROPIC_", "OPENROUTER_", "CLAUDE_CODE_")):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    return load_plugin()


@pytest.fixture
def provider_module(plugin):  # noqa: ANN001, ANN201
    module = plugin.provider_module
    module._SCOPE_UNAVAILABLE_LOGGED = False  # noqa: SLF001 - the once-flag, reset per test
    return module


def _other_profile_in_environ(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in OTHER_PROFILE.items():
        monkeypatch.setenv(name, value)


def test_the_scoped_value_is_returned(provider_module, monkeypatch) -> None:  # noqa: ANN001
    _other_profile_in_environ(monkeypatch)
    with ss.scoped({"STRATA_AGENT_SCOPE": "g_mine"}):
        assert provider_module._read("STRATA_AGENT_SCOPE") == "g_mine"  # noqa: SLF001


def test_an_unscoped_secret_error_gives_unset(provider_module, monkeypatch) -> None:  # noqa: ANN001
    _other_profile_in_environ(monkeypatch)

    def refuse(name, default=None):  # noqa: ANN001, ANN202
        raise ss.UnscopedSecretError(name)

    monkeypatch.setattr(ss, "get_secret", refuse)
    assert provider_module._read("STRATA_AGENT_SCOPE") == ""  # noqa: SLF001


def test_without_the_secret_scope_the_launch_environment_is_never_read(
    provider_module, monkeypatch, caplog
) -> None:  # noqa: ANN001
    _other_profile_in_environ(monkeypatch)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", None)  # the import raises ImportError
    caplog.set_level(logging.INFO)
    for name in OTHER_PROFILE:
        assert provider_module._read(name) == ""  # noqa: SLF001
    unavailable = [m for m in caplog.messages if "secret scope" in m and "unavailable" in m]
    assert len(unavailable) == 1  # once, not once per read
    for value in OTHER_PROFILE.values():
        assert value not in caplog.text


def test_an_unavailable_secret_scope_is_logged_again_only_after_a_reset(
    provider_module, monkeypatch, caplog
) -> None:  # noqa: ANN001
    monkeypatch.setitem(sys.modules, "agent.secret_scope", None)
    caplog.set_level(logging.INFO)
    provider_module._read("STRATA_AGENT_SCOPE")  # noqa: SLF001
    provider_module._read("STRATA_AGENT_SKILL")  # noqa: SLF001
    assert sum("unavailable" in m for m in caplog.messages) == 1


def test_a_missing_secret_scope_module_object_is_not_a_fallback(
    provider_module, monkeypatch
) -> None:  # noqa: ANN001
    _other_profile_in_environ(monkeypatch)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", types.ModuleType("agent.secret_scope"))
    assert provider_module._read("STRATA_AGENT_SCOPE") == ""  # noqa: SLF001


def test_the_old_setup_warning_no_longer_exists(plugin) -> None:  # noqa: ANN001
    assert not hasattr(plugin.StrataMemoryProvider, "_warn_old_setup")


@pytest.fixture
def init(plugin, monkeypatch, tmp_path):  # noqa: ANN001, ANN201
    exe = tmp_path / "strata-mcp"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    made: list[dict] = []

    class FakeClient:
        def __init__(self, command, env, *, cwd=None, **_):  # noqa: ANN001, ANN003
            made.append(env)

        def start(self) -> None: ...
        def close(self) -> None: ...
        def is_up(self) -> bool:
            return True

        def call_tool(self, name, args=None, **_):  # noqa: ANN001, ANN003, ANN202
            return {"scope_id": "g_x", "layers": []}

    monkeypatch.setattr(plugin.provider_module, "StrataClient", FakeClient)

    def run(profile: dict[str, str]) -> dict:
        provider = plugin.StrataMemoryProvider()
        with ss.scoped(
            {"STRATA_AGENT_SCOPE": "g_x", "STRATA_MCP_COMMAND": str(exe), **profile}, routed=True
        ):
            provider.initialize("sess", hermes_home=str(home))
        return made[-1]

    return run


def test_another_profiles_environment_neither_leaks_nor_warns(init, monkeypatch, caplog) -> None:  # noqa: ANN001
    _other_profile_in_environ(monkeypatch)
    caplog.set_level(logging.DEBUG)
    env = init({})
    assert env["STRATA_AGENT_SCOPE"] == "g_x"  # the scoped profile, not g_other_profile
    assert not set(OTHER_PROFILE.values()) & set(env.values())
    for value in OTHER_PROFILE.values():
        assert value not in caplog.text
    assert not [m for m in caplog.messages if "no longer passes" in m]
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
