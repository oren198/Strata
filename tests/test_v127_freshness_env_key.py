"""#315: the background freshness check finds a judge key that is only in the project's ``.env``,
and ``strata doctor`` says so when a background-mode project has no key at all.

Every key here is fake, and nothing is spawned: the spawn function or ``Popen`` is replaced.
"""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path

import pytest

from strata import freshness
from strata.__main__ import cmd_doctor, cmd_register
from strata.migrator import run_migrations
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

FAKE_KEY = "sk-or-fake-315"

_KEY_VARS = (
    "JUDGE_API_KEY",
    "STRATA_JUDGE_API_KEY",
    "ANTHROPIC_API_KEY",
    "STRATA_ANTHROPIC_API_KEY",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch):
    for var in (
        *_KEY_VARS,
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
def stale_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A background-mode project whose session has read memory and written nothing back."""
    paths = _make_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_AGENT_SCOPE", "g_root")
    monkeypatch.setenv("STRATA_AGENT_SESSION_ID", _SESSION_ID)
    monkeypatch.setenv("STRATA_FRESHNESS_STRICT", "0")
    _seed_reads(_session_store(paths), NUDGE_MIN_READS)
    return tmp_path


def _run_hook() -> list[tuple[str, str]]:
    """The hook as the harness runs it: on the process environment, the spawn replaced."""
    spawns = _Spawns()
    assert freshness.run_stop_hook(_hook_stdin(), spawn_fn=spawns) == 0
    return spawns.calls


# -- the hook ------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", _KEY_VARS)
def test_hook_spawns_with_a_key_only_in_dotenv(stale_session: Path, name: str) -> None:
    (stale_session / ".env").write_text(f"{name}={FAKE_KEY}\n")
    assert len(_run_hook()) == 1


def test_hook_spawns_with_a_key_in_the_environment(
    stale_session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JUDGE_API_KEY", FAKE_KEY)
    assert len(_run_hook()) == 1


def test_hook_does_not_spawn_with_no_key(stale_session: Path) -> None:
    assert _run_hook() == []


def test_hook_reads_the_projects_dotenv_from_a_subfolder(
    stale_session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (stale_session / ".env").write_text(f"JUDGE_API_KEY={FAKE_KEY}\n")
    (stale_session / "sub").mkdir()
    monkeypatch.chdir(stale_session / "sub")
    assert len(_run_hook()) == 1


def test_hook_ignores_the_dotenv_of_another_folder(
    stale_session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (stale_session / "sub").mkdir()
    (stale_session / "sub" / ".env").write_text(f"JUDGE_API_KEY={FAKE_KEY}\n")
    monkeypatch.chdir(stale_session / "sub")
    assert _run_hook() == []


def test_hook_stays_silent_when_the_settings_cannot_be_read(stale_session: Path) -> None:
    (stale_session / ".env").write_text(
        f"JUDGE_API_KEY={FAKE_KEY}\nSTRATA_SUMMARY_MAX_WORDS=many\n"
    )
    assert _run_hook() == []


# -- the evaluator it starts ---------------------------------------------------------------------


def test_evaluator_drafter_takes_key_and_judge_from_the_projects_dotenv(
    stale_session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (stale_session / ".env").write_text(
        f"JUDGE_API_KEY={FAKE_KEY}\nJUDGE_BASE_URL=https://gw.example/api\n"
        "JUDGE_MODEL=my/model\nJUDGE_PROVIDER=SomeCo\n"
    )
    (stale_session / "sub").mkdir()
    monkeypatch.chdir(stale_session / "sub")
    drafter = freshness._resolve_draft_fn(os.environ, None)
    assert drafter.keywords == {
        "api_key": FAKE_KEY,
        "base_url": "https://gw.example/api",
        "model": "my/model",
        "provider": "SomeCo",
    }


def test_spawned_evaluator_starts_in_the_project_and_is_handed_no_key(
    stale_session: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    (stale_session / ".env").write_text(f"JUDGE_API_KEY={FAKE_KEY}\n")
    (stale_session / "sub").mkdir()
    monkeypatch.chdir(stale_session / "sub")
    launched: list[tuple[list[str], dict]] = []
    monkeypatch.setattr(
        freshness.subprocess, "Popen", lambda argv, **kw: launched.append((argv, kw))
    )

    with caplog.at_level(logging.DEBUG):
        assert freshness.run_stop_hook(_hook_stdin()) == 0

    ((argv, kwargs),) = launched
    assert Path(kwargs["cwd"]) == stale_session.resolve()  # so it reads this project's .env
    assert FAKE_KEY not in " ".join(argv)
    assert FAKE_KEY not in kwargs["env"].values()
    assert FAKE_KEY not in caplog.text
    for written in (stale_session / ".strata").rglob("*"):
        if written.is_file():
            assert FAKE_KEY.encode() not in written.read_bytes(), written


# -- doctor --------------------------------------------------------------------------------------


def _register(root: Path, monkeypatch: pytest.MonkeyPatch, *, no_strict: bool) -> None:
    (root / ".git").mkdir()
    monkeypatch.chdir(root)
    assert (
        cmd_register(
            argparse.Namespace(
                path=str(root),
                diff=False,
                bootstrap_venv=False,
                harness=None,
                yes=True,
                no_strict=no_strict,
            )
        )
        == 0
    )
    run_migrations(str(root / ".strata" / "strata.db"))
    monkeypatch.setenv("STRATA_AGENT_SCOPE", "g_root")
    monkeypatch.setenv("STRATA_AGENT_SKILL", "strata-worker")


def _doctor(capsys: pytest.CaptureFixture) -> tuple[int, str]:
    capsys.readouterr()
    rc = cmd_doctor(argparse.Namespace())
    captured = capsys.readouterr()
    return rc, captured.out + captured.err


_CANT_START = "the background check can't start: no judge key found"


@pytest.mark.parametrize("where", ["dotenv", "environment"])
def test_doctor_background_check_passes_with_a_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, where: str
) -> None:
    _register(tmp_path, monkeypatch, no_strict=True)
    if where == "dotenv":
        (tmp_path / ".env").write_text(f"JUDGE_API_KEY={FAKE_KEY}\n")
    else:
        monkeypatch.setenv("JUDGE_API_KEY", FAKE_KEY)
    rc, out = _doctor(capsys)
    assert rc == 0
    assert "Background check: judge key found" in out
    assert _CANT_START not in out
    assert FAKE_KEY not in out


def test_doctor_says_the_background_check_cannot_start_with_no_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    _register(tmp_path, monkeypatch, no_strict=True)
    rc, out = _doctor(capsys)
    assert rc == 0  # soft, like the judge key check
    assert f"Background check: {_CANT_START}" in out


def test_doctor_background_check_with_a_refused_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    _register(tmp_path, monkeypatch, no_strict=True)
    (tmp_path / ".env").write_text(
        "JUDGE_API_KEY=sk-ant-fake-315\nJUDGE_BASE_URL=https://openrouter.ai/api\n"
    )
    rc, out = _doctor(capsys)
    assert rc == 0
    assert "Background check: the background check can't start: JUDGE_BASE_URL points at" in out
    assert "sk-ant-fake-315" not in out


def test_doctor_has_no_background_check_in_strict_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    _register(tmp_path, monkeypatch, no_strict=False)
    rc, out = _doctor(capsys)
    assert rc == 0
    assert "Background check" not in out
