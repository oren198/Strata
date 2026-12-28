"""Which ``.env`` is read: the working folder's, except that the registered project root's is
read when the working folder has none and the environment names no judge key or judge address.
The engine, the Stop hook and its evaluator take the same one.

Every key here is fake, and nothing is spawned: the spawn function or ``Popen`` is replaced.
"""

from __future__ import annotations

import os
import re
from collections import UserDict
from pathlib import Path

import pytest

from strata import config_report, config_write, file_settings, freshness
from strata.__main__ import _check_background_key, _judge_key_visible
from strata.session_state import NUDGE_MIN_READS
from strata.settings import Settings, construct_judge_client, get_settings, resolve_judge_from_env
from tests.test_freshness import (
    _SESSION_ID,
    _hook_stdin,
    _make_project,
    _seed_reads,
    _session_store,
    _Spawns,
)

ROOT_KEY = "sk-or-fake-root"
SUB_KEY = "sk-or-fake-sub"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch):
    for var in (
        "JUDGE_API_KEY",
        "STRATA_JUDGE_API_KEY",
        "ANTHROPIC_API_KEY",
        "STRATA_ANTHROPIC_API_KEY",
        "JUDGE_BASE_URL",
        "STRATA_JUDGE_BASE_URL",
        "JUDGE_MODEL",
        "STRATA_MANAGER_MODEL",
        "JUDGE_PROVIDER",
        "STRATA_JUDGE_PROVIDER",
        "STRATA_EVALUATOR_MODEL",
        "STRATA_FRESHNESS_STRICT",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_CUSTOM_HEADERS",
    ):
        monkeypatch.delenv(var, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A background-mode project with a stale session, the working folder a subfolder of it."""
    root = tmp_path  # the root conftest.py looks for the project from tmp_path
    paths = _make_project(root)
    monkeypatch.setenv("STRATA_AGENT_SCOPE", "g_root")
    monkeypatch.setenv("STRATA_AGENT_SESSION_ID", _SESSION_ID)
    monkeypatch.setenv("STRATA_FRESHNESS_STRICT", "0")
    _seed_reads(_session_store(paths), NUDGE_MIN_READS)
    (root / "sub").mkdir()
    monkeypatch.chdir(root / "sub")
    return root


def _dotenv(folder: Path, key: str) -> None:
    (folder / ".env").write_text(f"JUDGE_API_KEY={key}\n")


def _engine_key() -> str | None:
    get_settings.cache_clear()
    return get_settings().resolved_judge.api_key


def _hook_key() -> str | None:
    return freshness._resolved_judge(os.environ).api_key


def _hook_spawns() -> int:
    spawns = _Spawns()
    assert freshness.run_stop_hook(_hook_stdin(), spawn_fn=spawns) == 0
    return len(spawns.calls)


def _assert_both_use(key: str) -> None:
    engine, hook = _engine_key(), _hook_key()
    assert engine == hook
    assert engine == key
    assert freshness._resolve_draft_fn(os.environ, None).keywords["api_key"] == key
    assert _hook_spawns() == 1


def test_subfolder_without_dotenv_uses_the_roots(project: Path) -> None:
    _dotenv(project, ROOT_KEY)
    _assert_both_use(ROOT_KEY)


def test_subfolder_with_its_own_dotenv_uses_it(project: Path) -> None:
    _dotenv(project / "sub", SUB_KEY)
    _assert_both_use(SUB_KEY)


def test_the_subfolders_dotenv_wins_over_the_roots(project: Path) -> None:
    _dotenv(project, ROOT_KEY)
    _dotenv(project / "sub", SUB_KEY)
    _assert_both_use(SUB_KEY)


def test_no_project_the_engine_reads_the_working_folders_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STRATA_AGENT_SCOPE", "g_root")
    monkeypatch.setenv("STRATA_FRESHNESS_STRICT", "0")
    _dotenv(tmp_path, SUB_KEY)
    monkeypatch.chdir(tmp_path)
    assert _engine_key() == SUB_KEY
    # no project: the hook has no session to look at, so it starts no evaluator
    assert freshness.resolve_session_store(os.environ) is None
    assert _hook_spawns() == 0


# -- a judge the environment already names keeps 1.26.0's answer --------------------------------

ENV_KEY = "sk-ant-fake-env"
ENV_OR_KEY = "sk-or-fake-env"
GATEWAY = "http://127.0.0.1:9/api"
_ROOT_EVERYTHING = (
    f"JUDGE_API_KEY={ROOT_KEY}\nJUDGE_BASE_URL=https://gw.example/api\n"
    "JUDGE_MODEL=root/model\nJUDGE_PROVIDER=RootCo\nSTRATA_SUMMARY_MAX_WORDS=77\n"
)


def _agreed_judge(monkeypatch: pytest.MonkeyPatch) -> tuple[tuple, int, object]:
    """``((key, provider pin, model, address), spawns, the evaluator's start folder)``, after
    checking that the engine, the hook and the evaluator it starts agree."""
    get_settings.cache_clear()
    engine = get_settings().resolved_judge
    assert freshness._resolved_judge(os.environ) == engine
    launched: list[dict] = []
    monkeypatch.setattr(freshness.subprocess, "Popen", lambda argv, **kw: launched.append(kw))
    assert freshness.run_stop_hook(_hook_stdin()) == 0
    cwd = launched[0]["cwd"] if launched else None
    with monkeypatch.context() as evaluator:  # the judge as the spawned evaluator resolves it
        if cwd is not None:
            evaluator.chdir(cwd)
        assert freshness._resolved_judge(os.environ) == engine
        drafter = freshness._resolve_draft_fn(os.environ, None).keywords
    assert (drafter["api_key"], drafter["provider"], drafter["base_url"]) == (
        engine.api_key,
        engine.provider,
        engine.base_url,
    )
    return (engine.api_key, engine.provider, engine.model, engine.base_url), len(launched), cwd


# The expected values are what 1.26.0 resolves with no .env in the working folder.
@pytest.mark.parametrize(
    ("name", "key", "model", "address"),
    [
        ("ANTHROPIC_API_KEY", ENV_KEY, "claude-haiku-4-5", None),
        ("JUDGE_API_KEY", ENV_OR_KEY, "qwen/qwen3-235b-a22b-2507", "https://openrouter.ai/api"),
    ],
)
def test_an_exported_key_keeps_the_roots_dotenv_unread(
    project: Path, monkeypatch: pytest.MonkeyPatch, name: str, key: str, model: str, address: str
) -> None:
    (project / ".env").write_text(_ROOT_EVERYTHING)
    monkeypatch.setenv(name, key)
    assert _agreed_judge(monkeypatch) == ((key, None, model, address), 1, None)
    assert get_settings().summary_max_words == 500


def test_an_exported_address_alone_gets_no_fallback(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The root's key is never paired with an address the environment names."""
    (project / ".env").write_text(f"JUDGE_API_KEY={ROOT_KEY}\n")
    monkeypatch.setenv("JUDGE_BASE_URL", GATEWAY)
    assert _agreed_judge(monkeypatch) == (
        (None, None, "qwen/qwen3-235b-a22b-2507", GATEWAY),
        0,
        None,
    )


def test_with_no_judge_in_the_environment_the_whole_root_file_applies(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".env").write_text(_ROOT_EVERYTHING)
    monkeypatch.setenv("JUDGE_MODEL", "env/model")  # a model alone names no judge
    judge, spawns, cwd = _agreed_judge(monkeypatch)
    assert judge == (ROOT_KEY, "RootCo", "env/model", "https://gw.example/api")
    assert spawns == 1
    assert Path(cwd) == project.resolve()
    assert get_settings().summary_max_words == 77


# -- the client's own variables: a token or an address the SDK reads -----------------------------

ROOT_ANT_KEY = "sk-ant-fake-root"


def _client() -> tuple[str, str | None, str | None]:
    """Where the engine's judge client sends, and with what."""
    client = get_settings().build_judge_client()
    return str(client.base_url), client.api_key, client.auth_token


# The expected values are what 1.26.0 builds in a subfolder with no .env.
@pytest.mark.parametrize(
    ("name", "value"),
    [("ANTHROPIC_AUTH_TOKEN", "fake-token"), ("ANTHROPIC_BASE_URL", GATEWAY)],
)
def test_an_exported_client_variable_keeps_the_roots_key_unread(
    project: Path, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    (project / ".env").write_text(f"JUDGE_API_KEY={ROOT_ANT_KEY}\n")
    monkeypatch.setenv(name, value)
    assert _agreed_judge(monkeypatch) == (
        (None, None, "qwen/qwen3-235b-a22b-2507", "https://openrouter.ai/api"),
        0,
        None,
    )
    assert _client() == ("https://openrouter.ai/api/", None, None)


def test_an_exported_token_still_goes_to_the_project_files_address(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = project / ".strata" / "config.toml"
    config.write_text(config.read_text() + f'\n[judge]\nbase_url = "{GATEWAY}"\n')
    (project / ".env").write_text(f"JUDGE_API_KEY={ROOT_ANT_KEY}\n")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "fake-token")
    judge, spawns, _ = _agreed_judge(monkeypatch)
    assert (judge, spawns) == ((None, None, "qwen/qwen3-235b-a22b-2507", GATEWAY), 0)
    assert _client() == (f"{GATEWAY}/", None, "fake-token")


def test_exported_auth_headers_keep_the_roots_key_unread(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """1.26.0 judges with the header alone: the client takes it for its credential."""
    (project / ".env").write_text(f"JUDGE_API_KEY={ROOT_ANT_KEY}\n")
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "Authorization: Bearer fake-header")
    assert _agreed_judge(monkeypatch) == (
        (None, None, "qwen/qwen3-235b-a22b-2507", "https://openrouter.ai/api"),
        0,
        None,
    )
    assert _client() == ("https://openrouter.ai/api/", None, None)
    headers = get_settings().build_judge_client().default_headers
    assert headers["Authorization"] == "Bearer fake-header"
    assert "X-Api-Key" not in headers


class _Recorder(UserDict):
    """A mapping that notes every name asked of it."""

    def __init__(self, data: dict[str, str]) -> None:
        super().__init__(data)
        self.asked: set[str] = set()

    def get(self, key, default=None):  # noqa: ANN001, ANN201
        self.asked.add(key)
        return super().get(key, default)


def test_every_name_the_judge_is_read_from_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _Recorder({})
    resolve_judge_from_env(env)
    resolver = {n for n in env.asked if not n.endswith(("_MODEL", "_PROVIDER"))}
    settings = {
        str(choice)
        for field in ("judge_api_key", "anthropic_api_key", "judge_base_url")
        for choice in Settings.model_fields[field].validation_alias.choices
    }
    assert resolver == settings
    assert settings == set(file_settings.KEY_ENV_NAMES + file_settings.JUDGE_BASE_URL_NAMES)

    # and what the client reads for itself, so an SDK that starts reading another is noticed
    seen = _Recorder(dict(os.environ))
    with monkeypatch.context() as m:
        m.setattr(os, "environ", seen)
        construct_judge_client(api_key=None, base_url=None)
        construct_judge_client(api_key="sk-ant-fake", base_url=None)
    client = {
        n
        for n in seen.asked
        if re.fullmatch(r"ANTHROPIC_\w*(API_KEY|AUTH_TOKEN|BASE_URL|HEADERS)", n)
    }
    assert set(file_settings.CLIENT_ENV_NAMES) <= client
    assert client <= settings | set(file_settings.CLIENT_ENV_NAMES)

    for name in settings | client:
        assert file_settings.environment_names_a_judge({name: "x"}), name
        assert file_settings.environment_names_a_judge({name.lower(): "x"}), name
        assert not file_settings.environment_names_a_judge({name: ""}), name


# -- the other readers of .env -------------------------------------------------------------------


@pytest.mark.parametrize("own", [False, True])
def test_config_readers_take_the_same_dotenv(project: Path, own: bool) -> None:
    (project / ".env").write_text(f"JUDGE_API_KEY={ROOT_KEY}\nJUDGE_MODEL=root/model\n")
    if own:
        (project / "sub" / ".env").write_text(f"JUDGE_API_KEY={SUB_KEY}\nJUDGE_MODEL=sub/model\n")
    model = "sub/model" if own else "root/model"

    assert config_report.is_key_like(SUB_KEY if own else ROOT_KEY)
    rows = {r["key"]: r for r in config_report.rows()}
    assert rows["judge API key"]["source"] == ".env JUDGE_API_KEY"
    assert rows["[judge] model"]["value"] == model
    config_write.copy_from_environment("judge.model")
    assert file_settings.config_value("manager_model") == (True, model)


def test_evaluator_overlay_sees_the_roots_key(project: Path) -> None:
    """With a key in the root's ``.env``, the file's address is ignored from a subfolder too."""
    config = project / ".strata" / "config.toml"
    config.write_text(config.read_text() + '\n[judge]\nbase_url = "https://gw.example/api"\n')
    _dotenv(project, ROOT_KEY)
    assert "STRATA_JUDGE_BASE_URL" not in file_settings.overlay_env({})


@pytest.mark.parametrize("own", [False, True])
def test_spawned_evaluator_reads_the_hooks_dotenv(
    project: Path, monkeypatch: pytest.MonkeyPatch, own: bool
) -> None:
    _dotenv(project, ROOT_KEY)
    if own:
        _dotenv(project / "sub", SUB_KEY)
    launched: list[dict] = []
    monkeypatch.setattr(freshness.subprocess, "Popen", lambda argv, **kw: launched.append(kw))
    assert freshness.run_stop_hook(_hook_stdin()) == 0
    (kwargs,) = launched
    assert Path(kwargs["cwd"]) == (project / "sub" if own else project).resolve()


def test_doctor_from_a_subfolder_sees_that_folders_dotenv(project: Path) -> None:
    _dotenv(project / "sub", SUB_KEY)
    assert _judge_key_visible(project) is True
    assert _check_background_key(project).passed


def test_a_named_project_ignores_the_dotenv_of_an_outside_folder(
    project: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``register``/``doctor`` on a project the working folder isn't in: only its root's."""
    outside = tmp_path_factory.mktemp("outside")
    _dotenv(outside, SUB_KEY)
    monkeypatch.chdir(outside)
    assert _judge_key_visible(project) is False
    _dotenv(project, ROOT_KEY)
    assert _judge_key_visible(project) is True
