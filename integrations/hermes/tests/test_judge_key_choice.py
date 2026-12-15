"""1.23.1: how the judge-key choice is declared and asked.

Hermes never walks our config schema (``post_setup`` takes over ``hermes memory setup strata``), so
the choice is asked in ``post_setup``, on a TTY, and written through Hermes's own env writer. The
dashboard DOES walk the schema and writes every field's env var, so Hermes's own model keys must
never be declared there; they are ``optional_env`` in the manifest instead.
"""

from __future__ import annotations

import builtins
import sys
import types
from pathlib import Path

import pytest
import yaml
from plugin_loader import load_plugin

PLUGIN_DIR = Path(__file__).parents[1] / "plugin" / "strata"


def _manifest() -> dict:
    return yaml.safe_load((PLUGIN_DIR / "plugin.yaml").read_text(encoding="utf-8"))


# -- declarations -----------------------------------------------------------------------------


def test_requires_env_still_holds_exactly_the_four_install_questions() -> None:
    assert [spec["name"] for spec in _manifest()["requires_env"]] == [
        "STRATA_AGENT_SCOPE",
        "STRATA_PROJECT_DIR",
        "STRATA_AGENT_SKILL",
        "STRATA_JUDGE_API_KEY",
    ]


def test_optional_env_declares_exactly_the_two_provider_keys_as_secret() -> None:
    specs = {spec["name"]: spec for spec in _manifest()["optional_env"]}
    assert set(specs) == {"ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"}
    assert all(spec.get("secret") is True for spec in specs.values())
    for name, spec in specs.items():
        assert "STRATA_JUDGE_KEY_FROM" in spec["description"]
        assert "JUDGE_API_KEY" in spec["description"], name


def test_the_schema_declares_the_choice_and_the_model_and_no_provider_key() -> None:
    schema = {f["key"]: f for f in load_plugin().StrataMemoryProvider().get_config_schema()}
    assert schema["judge_key_from"]["env_var"] == "STRATA_JUDGE_KEY_FROM"
    assert schema["judge_key_from"]["choices"] == ["project", "key", "anthropic", "openrouter"]
    assert schema["judge_model"]["env_var"] == "STRATA_JUDGE_MODEL"
    env_vars = {f.get("env_var") for f in schema.values()}
    # Hermes's dashboard writes every declared env var: its own model keys must never be on it
    assert not env_vars & {"ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"}
    assert not any(f.get("secret") for f in schema.values())


# -- the choice, asked in post_setup -----------------------------------------------------------


class _Hermes:
    """Fake ``hermes_cli.config`` / ``hermes_constants`` that record what is written."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.written: list[tuple[str, str, str | None]] = []
        self.home: str | None = None
        config = types.ModuleType("hermes_cli.config")
        config.save_config = lambda cfg, *a, **k: None  # type: ignore[attr-defined]
        config.save_env_value = lambda k, v: self.written.append((k, v, self.home))  # type: ignore[attr-defined]
        constants = types.ModuleType("hermes_constants")

        def _set(home):  # noqa: ANN001, ANN202
            self.home = str(home)
            return "token"

        constants.set_hermes_home_override = _set  # type: ignore[attr-defined]
        constants.reset_hermes_home_override = lambda token: setattr(self, "home", None)  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "hermes_cli", types.ModuleType("hermes_cli"))
        monkeypatch.setitem(sys.modules, "hermes_cli.config", config)
        monkeypatch.setitem(sys.modules, "hermes_constants", constants)


@pytest.fixture
def setup(monkeypatch, tmp_path):  # noqa: ANN001, ANN201
    for name in (
        "STRATA_AGENT_SCOPE",
        "STRATA_PROJECT_DIR",
        "STRATA_JUDGE_API_KEY",
        "STRATA_JUDGE_KEY_FROM",
        "STRATA_JUDGE_MODEL",
        "JUDGE_MODEL",
        "STRATA_MCP_COMMAND",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("STRATA_AGENT_SCOPE", "g_x")
    monkeypatch.setenv("STRATA_PROJECT_DIR", str(tmp_path))
    plugin = load_plugin()
    monkeypatch.setattr(plugin.engine, "ensure_engine", lambda *a, **k: tmp_path / "strata-mcp")
    hermes = _Hermes(monkeypatch)

    def run(*, tty: bool, answers: list[str], secret: str = "") -> _Hermes:
        queue = list(answers)
        monkeypatch.setattr(builtins, "input", lambda *a: queue.pop(0))
        monkeypatch.setattr(plugin.provider_module.getpass, "getpass", lambda *a: secret)
        monkeypatch.setattr(sys.stdin, "isatty", lambda: tty, raising=False)
        monkeypatch.setattr(sys.stdout, "isatty", lambda: tty, raising=False)
        plugin.StrataMemoryProvider().post_setup(str(tmp_path / "profiles" / "work"), {})
        return hermes

    return run


def test_without_a_tty_it_prints_one_line_and_never_prompts(setup, capsys) -> None:  # noqa: ANN001
    hermes = setup(tty=False, answers=[])  # a prompt would pop from an empty list
    out = capsys.readouterr().out
    assert "hermes -p work config set STRATA_JUDGE_KEY_FROM openrouter" in out
    assert hermes.written == []


@pytest.mark.parametrize(("answer", "word"), [("4", "openrouter")])
def test_the_value_written_is_exactly_the_provider_word_never_a_key(
    setup, answer, word, tmp_path
) -> None:  # noqa: ANN001
    hermes = setup(tty=True, answers=[answer])
    assert hermes.written == [("STRATA_JUDGE_KEY_FROM", word, str(tmp_path / "profiles" / "work"))]


def test_choosing_anthropic_also_asks_for_the_model_id(setup, tmp_path) -> None:  # noqa: ANN001
    hermes = setup(tty=True, answers=["3", "claude-dummy-model"])
    assert [(k, v) for k, v, _ in hermes.written] == [
        ("STRATA_JUDGE_KEY_FROM", "anthropic"),
        ("STRATA_JUDGE_MODEL", "claude-dummy-model"),
    ]


@pytest.mark.parametrize("answer", ["1", ""])
def test_choosing_project_writes_nothing(setup, answer) -> None:  # noqa: ANN001
    assert setup(tty=True, answers=[answer]).written == []


def test_entering_a_strata_key_writes_only_the_judge_key_setting(setup) -> None:  # noqa: ANN001
    hermes = setup(tty=True, answers=["2"], secret="dummy-typed-key")
    assert [(k, v) for k, v, _ in hermes.written] == [("STRATA_JUDGE_API_KEY", "dummy-typed-key")]


@pytest.mark.parametrize("name", ["STRATA_JUDGE_API_KEY", "STRATA_JUDGE_KEY_FROM"])
def test_nothing_is_asked_when_the_judge_is_already_chosen(setup, monkeypatch, name) -> None:  # noqa: ANN001
    monkeypatch.setenv(name, "openrouter")
    hermes = setup(tty=True, answers=[])  # a prompt would pop from an empty list
    assert hermes.written == []


def test_a_name_hermes_rejects_is_reported_and_setup_goes_on(setup, monkeypatch, capsys) -> None:  # noqa: ANN001
    def reject(name, value):  # noqa: ANN001, ANN202
        raise ValueError("denylisted")

    monkeypatch.setattr(sys.modules["hermes_cli.config"], "save_env_value", reject, raising=False)
    setup(tty=True, answers=["4"])
    out = capsys.readouterr().out
    assert "Skipping STRATA_JUDGE_KEY_FROM: denylisted" in out
    assert "Memory provider: strata" in out


@pytest.mark.parametrize("answer", ["7", "x", "0"])
def test_an_answer_outside_one_to_four_writes_nothing_and_says_so(setup, answer, capsys) -> None:  # noqa: ANN001
    assert setup(tty=True, answers=[answer]).written == []
    out = capsys.readouterr().out
    assert "Not chosen; run memory setup again or use `hermes -p work config set" in out


def test_the_commands_name_the_profile_only_for_a_named_profile(setup, capsys) -> None:  # noqa: ANN001
    setup(tty=False, answers=[])
    assert "`hermes -p work config set STRATA_JUDGE_KEY_FROM openrouter`" in capsys.readouterr().out
