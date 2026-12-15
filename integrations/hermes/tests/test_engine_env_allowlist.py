"""1.23.1: the engine subprocess gets an allowlisted environment, never the Hermes process's.

The catalog reviewer's rule: build a minimal allowlist of runtime variables and explicitly scoped
engine settings, and show with a dummy credential that an unrelated one is absent. Every value here
is a dummy. The last group starts a REAL child and asserts on its actual environment.
"""

from __future__ import annotations

import logging
import os
import shlex
import sys
from pathlib import Path

import pytest
from agent import secret_scope as ss
from plugin_loader import load_plugin

TESTS = Path(__file__).parent
PROBE = TESTS / "env_probe_server.py"

NOISE = {
    "FAKE_PROVIDER_API_KEY": "dummy-fake-provider-1111",
    "OPENAI_API_KEY": "dummy-openai-2222",
    "ANTHROPIC_API_KEY": "dummy-anthropic-3333",
    "ANTHROPIC_AUTH_TOKEN": "dummy-auth-token-4444",
    "ANTHROPIC_BASE_URL": "https://dummy-anthropic-base.invalid",
    "OPENROUTER_API_KEY": "dummy-openrouter-5555",
    "AWS_SECRET_ACCESS_KEY": "dummy-aws-6666",
    "STRATA_JUDGE_API_KEY": "dummy-launch-judge-7777",
    "STRATA_DB_PATH": "/dummy/launch/strata.db",
    "PYTHONPATH": "/dummy/hermes/checkout",
    "VIRTUAL_ENV": "/dummy/hermes/venv",
}
ALLOWLIST_VALUES = {
    "PATH": "/dummy/bin:/usr/bin",
    "HOME": "/dummy/home",
    "USER": "dummy-user",
    "LOGNAME": "dummy-user",
    "SHELL": "/dummy/sh",
    "TERM": "dummy-term",
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    "LC_CTYPE": "C.UTF-8",
    "TMPDIR": "/dummy/tmp",
    "HTTP_PROXY": "http://dummy-proxy.invalid:1",
    "HTTPS_PROXY": "http://dummy-proxy.invalid:2",
    "ALL_PROXY": "http://dummy-proxy.invalid:3",
    "NO_PROXY": "dummy.invalid",
    "http_proxy": "http://dummy-proxy.invalid:4",
    "https_proxy": "http://dummy-proxy.invalid:5",
    "all_proxy": "http://dummy-proxy.invalid:6",
    "no_proxy": "dummy2.invalid",
    "SSL_CERT_FILE": "/dummy/ca.pem",
    "SSL_CERT_DIR": "/dummy/ca-dir",
}
OPENROUTER_URL = "https://openrouter.ai/api"
ANTHROPIC_URL = "https://api.anthropic.com"


class Captured:
    env: dict[str, str]


@pytest.fixture
def plugin(monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    for name in list(os.environ):
        if name.startswith(("STRATA_", "JUDGE_", "ANTHROPIC_", "OPENROUTER_", "CLAUDE_CODE_")):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    return load_plugin()


@pytest.fixture
def init(plugin, monkeypatch, tmp_path, hermes_home):  # noqa: ANN001, ANN201
    """Initialize a provider with a recording client; return what the engine would have received."""
    exe = tmp_path / "strata-mcp"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    command = str(exe)
    made: list[object] = []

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

    def run(profile: dict[str, str], *, routed: bool = True, home: Path | None = None):  # noqa: ANN202
        provider = plugin.StrataMemoryProvider()
        with ss.scoped(
            {"STRATA_AGENT_SCOPE": "g_x", "STRATA_MCP_COMMAND": command, **profile}, routed=routed
        ):
            provider.initialize("sess", hermes_home=str(home or hermes_home))
        assert made, "the engine client was never built"
        return made[-1]

    return run


def _no_value_in_logs(caplog: pytest.LogCaptureFixture, *values: str) -> None:
    for value in values:
        assert value not in caplog.text


# 1 ----------------------------------------------------------------------------------------------


def test_unrelated_credentials_and_hermes_python_settings_never_reach_the_child(
    init, monkeypatch
) -> None:  # noqa: ANN001
    for name, value in NOISE.items():
        monkeypatch.setenv(name, value)
    env = init({})
    for name in NOISE:
        assert name not in env, name
    assert not set(NOISE.values()) & set(env.values())


# 2 ----------------------------------------------------------------------------------------------


def test_each_allowlisted_name_set_in_the_parent_is_passed_with_its_value(
    init, monkeypatch
) -> None:  # noqa: ANN001
    for name, value in ALLOWLIST_VALUES.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("XDG_CONFIG_HOME", "/dummy/xdg")
    monkeypatch.setenv("TZ", "Dummy/Zone")
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "/dummy/requests-ca")
    monkeypatch.setenv("CURL_CA_BUNDLE", "/dummy/curl-ca")
    env = init({})
    for name, value in ALLOWLIST_VALUES.items():
        assert env[name] == value
    for name in ("XDG_CONFIG_HOME", "TZ", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        assert name not in env


def test_the_allowlist_constant_is_exactly_the_documented_set(plugin) -> None:  # noqa: ANN001
    assert frozenset(ALLOWLIST_VALUES) == plugin.provider_module._RUNTIME_ENV_NAMES  # noqa: SLF001


# 3 ----------------------------------------------------------------------------------------------


def test_the_scoped_settings_reach_the_child_under_the_engine_names(init) -> None:  # noqa: ANN001
    env = init(
        {
            "STRATA_AGENT_SKILL": "sk",
            "STRATA_JUDGE_API_KEY": "dummy-profile-key",
            "JUDGE_MODEL": "plain-model",
            "JUDGE_BASE_URL": "https://plain.invalid",
            "JUDGE_PROVIDER": "plain-provider",
        }
    )
    assert env["STRATA_AGENT_SCOPE"] == "g_x" and env["STRATA_AGENT_SKILL"] == "sk"
    assert env["JUDGE_API_KEY"] == "dummy-profile-key"
    assert "STRATA_JUDGE_API_KEY" not in env
    assert env["JUDGE_MODEL"] == "plain-model"
    assert env["JUDGE_BASE_URL"] == "https://plain.invalid"
    assert env["JUDGE_PROVIDER"] == "plain-provider"
    assert "STRATA_AGENT_SESSION_ID" not in env


def test_the_strata_spelling_wins_over_the_plain_one(init) -> None:  # noqa: ANN001
    env = init(
        {
            "JUDGE_MODEL": "plain-model",
            "STRATA_JUDGE_MODEL": "strata-model",
            "JUDGE_BASE_URL": "https://plain.invalid",
            "STRATA_JUDGE_BASE_URL": "https://strata.invalid",
            "JUDGE_PROVIDER": "plain-provider",
            "STRATA_JUDGE_PROVIDER": "strata-provider",
        }
    )
    assert env["JUDGE_MODEL"] == "strata-model"
    assert env["JUDGE_BASE_URL"] == "https://strata.invalid"
    assert env["JUDGE_PROVIDER"] == "strata-provider"


def test_unset_optional_settings_are_absent(init) -> None:  # noqa: ANN001
    env = init({})
    for name in ("STRATA_AGENT_SKILL", "JUDGE_API_KEY", "JUDGE_MODEL", "JUDGE_BASE_URL"):
        assert name not in env
    assert "JUDGE_PROVIDER" not in env


def test_a_default_profile_reads_the_launch_environment_for_the_judge_settings(
    init, monkeypatch
) -> None:  # noqa: ANN001
    monkeypatch.setenv("JUDGE_MODEL", "launch-model")
    env = init({}, routed=False)
    assert env["JUDGE_MODEL"] == "launch-model"  # the README's documented non-gateway setup


# 4 ----------------------------------------------------------------------------------------------


def test_a_routed_profile_never_gets_the_launch_environments_judge_settings(
    init, monkeypatch
) -> None:  # noqa: ANN001
    monkeypatch.setenv("JUDGE_MODEL", "launch-model")
    monkeypatch.setenv("JUDGE_API_KEY", "dummy-launch-key")
    monkeypatch.setenv("JUDGE_BASE_URL", "https://launch.invalid")
    monkeypatch.setenv("STRATA_JUDGE_PROVIDER", "launch-provider")
    env = init({})
    for name in ("JUDGE_MODEL", "JUDGE_API_KEY", "JUDGE_BASE_URL", "JUDGE_PROVIDER"):
        assert name not in env


# 5 ----------------------------------------------------------------------------------------------


def test_key_from_openrouter_shares_the_profiles_openrouter_key(init) -> None:  # noqa: ANN001
    env = init(
        {
            "STRATA_JUDGE_KEY_FROM": "openrouter",
            "OPENROUTER_API_KEY": "dummy-or-key-9999",
            "JUDGE_BASE_URL": "https://elsewhere.invalid",
        }
    )
    assert env["JUDGE_API_KEY"] == "dummy-or-key-9999"
    assert env["JUDGE_BASE_URL"] == OPENROUTER_URL  # the profile's other address is overridden
    assert "OPENROUTER_API_KEY" not in env and "ANTHROPIC_API_KEY" not in env
    assert "STRATA_JUDGE_KEY_FROM" not in env
    assert "JUDGE_MODEL" not in env  # the engine default is already an OpenRouter id


def test_key_from_openrouter_passes_a_model_when_one_is_set(init) -> None:  # noqa: ANN001
    env = init(
        {
            "STRATA_JUDGE_KEY_FROM": "openrouter",
            "OPENROUTER_API_KEY": "dummy-or-key-9999",
            "STRATA_JUDGE_MODEL": "some/model",
        }
    )
    assert env["JUDGE_MODEL"] == "some/model"


def test_key_from_anthropic_shares_the_key_the_address_and_the_model(init) -> None:  # noqa: ANN001
    env = init(
        {
            "STRATA_JUDGE_KEY_FROM": "anthropic",
            "ANTHROPIC_API_KEY": "dummy-ant-key-8888",
            "STRATA_JUDGE_MODEL": "claude-dummy-model",
            "JUDGE_BASE_URL": "https://elsewhere.invalid",
        }
    )
    assert env["JUDGE_API_KEY"] == "dummy-ant-key-8888"
    assert env["JUDGE_BASE_URL"] == ANTHROPIC_URL
    assert env["JUDGE_MODEL"] == "claude-dummy-model"
    assert "ANTHROPIC_API_KEY" not in env and "OPENROUTER_API_KEY" not in env


def test_blank_key_from_changes_nothing(init) -> None:  # noqa: ANN001
    env = init({"STRATA_JUDGE_KEY_FROM": "", "OPENROUTER_API_KEY": "dummy-or-key-9999"})
    assert "JUDGE_API_KEY" not in env and "OPENROUTER_API_KEY" not in env


# 6 ----------------------------------------------------------------------------------------------


def _shared(env: dict[str, str]) -> bool:
    return "JUDGE_API_KEY" in env


def test_anthropic_without_a_model_is_refused_with_its_message(init, caplog) -> None:  # noqa: ANN001
    caplog.set_level(logging.INFO)
    env = init({"STRATA_JUDGE_KEY_FROM": "anthropic", "ANTHROPIC_API_KEY": "dummy-ant-key-8888"})
    assert not _shared(env) and "JUDGE_BASE_URL" not in env
    assert (
        "Sharing the Anthropic key needs STRATA_JUDGE_MODEL (an Anthropic model id) "
        "for this profile." in caplog.messages
    )
    _no_value_in_logs(caplog, "dummy-ant-key-8888")


def test_anthropic_with_only_a_login_gets_the_login_message_and_the_token_is_never_used(
    init, caplog
) -> None:  # noqa: ANN001
    caplog.set_level(logging.INFO)
    env = init(
        {
            "STRATA_JUDGE_KEY_FROM": "anthropic",
            "STRATA_JUDGE_MODEL": "claude-dummy-model",
            "ANTHROPIC_TOKEN": "dummy-login-token-1212",
            "CLAUDE_CODE_OAUTH_TOKEN": "dummy-oauth-token-3434",
        }
    )
    assert not _shared(env)
    assert (
        "This profile signs in to Anthropic with a login, which Strata doesn't share with the "
        "judge. Add an Anthropic API key with `hermes model`, or set "
        "STRATA_JUDGE_API_KEY." in caplog.messages
    )
    _no_value_in_logs(caplog, "dummy-login-token-1212", "dummy-oauth-token-3434")
    assert "dummy-login-token-1212" not in env.values()
    assert "dummy-oauth-token-3434" not in env.values()


def test_an_unknown_key_from_value_shares_nothing_and_is_never_read_as_a_name(init, caplog) -> None:  # noqa: ANN001
    caplog.set_level(logging.INFO)
    env = init(
        {
            "STRATA_JUDGE_KEY_FROM": "AWS_SECRET_ACCESS_KEY",
            "AWS_SECRET_ACCESS_KEY": "dummy-aws-6666",
        }
    )
    assert not _shared(env) and "dummy-aws-6666" not in env.values()
    assert (
        "STRATA_JUDGE_KEY_FROM has a value that is not 'anthropic' or 'openrouter'; "
        "no key is shared." in caplog.messages
    )
    _no_value_in_logs(caplog, "dummy-aws-6666", "AWS_SECRET_ACCESS_KEY")


@pytest.mark.parametrize("provider", ["anthropic", "openrouter"])
def test_an_empty_provider_key_starts_no_judge(init, caplog, provider) -> None:  # noqa: ANN001
    caplog.set_level(logging.INFO)
    profile = {"STRATA_JUDGE_KEY_FROM": provider, "STRATA_JUDGE_MODEL": "m"}
    env = init(profile)
    assert not _shared(env) and "JUDGE_BASE_URL" not in env
    assert (
        f"STRATA_JUDGE_KEY_FROM={provider}, but this profile has no {provider} key. Add it with "
        "`hermes model`, or set STRATA_JUDGE_API_KEY." in caplog.messages
    )


def test_the_profile_name_is_in_the_message_for_a_named_profile(init, caplog, tmp_path) -> None:  # noqa: ANN001
    caplog.set_level(logging.INFO)
    home = tmp_path / "profiles" / "work"
    home.mkdir(parents=True)
    init({"STRATA_JUDGE_KEY_FROM": "openrouter"}, home=home)
    assert any("`hermes -p work model`" in m for m in caplog.messages)


def test_an_explicit_judge_key_wins_over_key_from(init, caplog) -> None:  # noqa: ANN001
    caplog.set_level(logging.INFO)
    env = init(
        {
            "STRATA_JUDGE_API_KEY": "dummy-explicit-key-0000",
            "STRATA_JUDGE_KEY_FROM": "openrouter",
            "OPENROUTER_API_KEY": "dummy-or-key-9999",
        }
    )
    assert env["JUDGE_API_KEY"] == "dummy-explicit-key-0000"
    assert "JUDGE_BASE_URL" not in env
    assert any("explicit key is used" in m for m in caplog.messages)
    _no_value_in_logs(caplog, "dummy-explicit-key-0000", "dummy-or-key-9999")


# 7 ----------------------------------------------------------------------------------------------

OLD_WARNING = (
    "Strata 1.23.1 no longer passes ANTHROPIC_AUTH_TOKEN/ANTHROPIC_BASE_URL to the judge. "
    "Run `hermes memory setup strata` and choose a judge key."
)


@pytest.mark.parametrize("name", ["ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"])
def test_an_old_setup_gets_the_warning_without_a_value(init, caplog, monkeypatch, name) -> None:  # noqa: ANN001
    caplog.set_level(logging.INFO)
    monkeypatch.setenv(name, NOISE[name])
    init({})
    assert OLD_WARNING in caplog.messages
    _no_value_in_logs(caplog, NOISE[name])


@pytest.mark.parametrize(
    "profile",
    [
        {"STRATA_JUDGE_API_KEY": "dummy-explicit-key-0000"},
        {"STRATA_JUDGE_KEY_FROM": "openrouter", "OPENROUTER_API_KEY": "dummy-or-key-9999"},
        {"JUDGE_BASE_URL": "https://somewhere.invalid"},
    ],
)
def test_no_warning_when_the_profile_chose_a_judge(init, caplog, monkeypatch, profile) -> None:  # noqa: ANN001
    caplog.set_level(logging.INFO)
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", NOISE["ANTHROPIC_AUTH_TOKEN"])
    init(profile)
    assert OLD_WARNING not in caplog.messages


def test_no_warning_when_the_launch_environment_has_neither_name(init, caplog) -> None:  # noqa: ANN001
    caplog.set_level(logging.INFO)
    init({})
    assert OLD_WARNING not in caplog.messages


# 8: a real child process ------------------------------------------------------------------------

#: What the child's environment may hold: the allowlist, our scoped names, mcp's default set, and
#: the names the interpreter itself adds. Listed one by one.
MCP_DEFAULTS = {"HOME", "LOGNAME", "PATH", "SHELL", "TERM", "USER"}
SCOPED_NAMES = {
    "STRATA_AGENT_SCOPE",
    "STRATA_AGENT_SKILL",
    "JUDGE_API_KEY",
    "JUDGE_MODEL",
    "JUDGE_BASE_URL",
    "JUDGE_PROVIDER",
}


def _real_child_env(plugin, monkeypatch, tmp_path, hermes_home, profile) -> dict[str, str]:  # noqa: ANN001
    command = f"{shlex.quote(sys.executable)} {shlex.quote(str(PROBE))}"
    project = tmp_path / "project"
    project.mkdir()
    provider = plugin.StrataMemoryProvider()
    values = {
        "STRATA_AGENT_SCOPE": "g_x",
        "STRATA_PROJECT_DIR": str(project),
        "STRATA_MCP_COMMAND": command,
        **profile,
    }
    try:
        with ss.scoped(values, routed=True):
            provider.initialize("sess", hermes_home=str(hermes_home))
        assert provider._client is not None, provider._init_error  # noqa: SLF001
        return provider._client.call_tool("env_probe", {})["environ"]  # noqa: SLF001
    finally:
        provider.shutdown()


def test_a_real_child_process_has_exactly_the_allowed_environment(
    plugin, monkeypatch, tmp_path, hermes_home
) -> None:  # noqa: ANN001
    for name, value in {**NOISE, **ALLOWLIST_VALUES}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("XDG_CONFIG_HOME", "/dummy/xdg")
    profile = {
        "STRATA_AGENT_SKILL": "sk",
        "STRATA_JUDGE_KEY_FROM": "openrouter",
        "OPENROUTER_API_KEY": "dummy-or-key-9999",
        "STRATA_JUDGE_MODEL": "some/model",
        "STRATA_JUDGE_PROVIDER": "some-provider",
    }
    child = _real_child_env(plugin, monkeypatch, tmp_path, hermes_home, profile)
    # absent: the noise, by name and by value
    for name, value in NOISE.items():
        assert name not in child, name
        assert value not in child.values(), name
    assert "PYTHONPATH" not in child
    assert "XDG_CONFIG_HOME" not in child
    assert "OPENROUTER_API_KEY" not in child and "STRATA_JUDGE_KEY_FROM" not in child
    # present: the allowlist (values the interpreter or mcp did not change) and the scoped values
    for name in set(ALLOWLIST_VALUES) - MCP_DEFAULTS - {"LC_CTYPE", "LC_ALL", "LANG"}:
        assert child[name] == ALLOWLIST_VALUES[name], name
    assert child["STRATA_AGENT_SCOPE"] == "g_x" and child["STRATA_AGENT_SKILL"] == "sk"
    assert child["JUDGE_API_KEY"] == "dummy-or-key-9999"
    assert child["JUDGE_BASE_URL"] == OPENROUTER_URL
    assert child["JUDGE_MODEL"] == "some/model" and child["JUDGE_PROVIDER"] == "some-provider"
    # extras: nothing beyond these sets
    allowed = set(ALLOWLIST_VALUES) | SCOPED_NAMES | MCP_DEFAULTS
    assert set(child) - allowed == set(), sorted(set(child) - allowed)


def test_a_real_child_of_a_profile_with_no_judge_settings_gets_no_judge_names(
    plugin, monkeypatch, tmp_path, hermes_home
) -> None:  # noqa: ANN001
    for name, value in NOISE.items():
        monkeypatch.setenv(name, value)
    child = _real_child_env(plugin, monkeypatch, tmp_path, hermes_home, {})
    assert not {n for n in child if n.startswith(("JUDGE_", "ANTHROPIC_", "OPENROUTER_"))}
    assert child["STRATA_AGENT_SCOPE"] == "g_x"


# the schema's own choices and spelling ----------------------------------------------------------


@pytest.mark.parametrize("choice", ["project", "key", "Project", "KEY", ""])
def test_project_key_and_blank_share_nothing_and_warn_about_nothing(init, caplog, choice) -> None:  # noqa: ANN001
    caplog.set_level(logging.INFO)
    env = init({"STRATA_JUDGE_KEY_FROM": choice, "OPENROUTER_API_KEY": "dummy-or-key-9999"})
    assert not _shared(env) and "JUDGE_BASE_URL" not in env
    assert [m for m in caplog.messages if "STRATA_JUDGE_KEY_FROM" in m] == []
    assert "OPENROUTER_API_KEY" not in env


@pytest.mark.parametrize("spelling", ["OpenRouter", " OPENROUTER ", "openrouter"])
def test_the_choice_is_matched_without_regard_to_case_or_spaces(init, spelling) -> None:  # noqa: ANN001
    env = init({"STRATA_JUDGE_KEY_FROM": spelling, "OPENROUTER_API_KEY": "dummy-or-key-9999"})
    assert env["JUDGE_API_KEY"] == "dummy-or-key-9999" and env["JUDGE_BASE_URL"] == OPENROUTER_URL


def test_the_default_profile_is_told_the_commands_without_dash_p(init, caplog) -> None:  # noqa: ANN001
    caplog.set_level(logging.INFO)
    init({"STRATA_JUDGE_KEY_FROM": "openrouter"})
    assert any("`hermes model`" in m and "-p" not in m for m in caplog.messages)
