"""Which ``.env`` is read: the working folder's when it has one, else the registered project
root's. The engine, the Stop hook and its evaluator take the same one.

Every key here is fake, and nothing is spawned: the spawn function or ``Popen`` is replaced.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from strata import config_report, config_write, file_settings, freshness
from strata.__main__ import _check_background_key, _judge_key_visible
from strata.session_state import NUDGE_MIN_READS
from strata.settings import get_settings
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
