"""Tests for issue #307 — a smooth first setup for a new user (v1.26.0).

Covers items 1–7 from issue #307, plus an end-to-end clean-folder
``strata register`` -> ``strata doctor`` run:
1. ``strata doctor`` straight after ``strata register`` passes on an unopened DB.
2. ``strata start`` in an unregistered folder prints a clear notice before
   creating root files, while keeping the env-var-driven flow working unchanged.
3. ``strata start`` missing-key warning labels ``JUDGE_API_KEY`` and names the
   default provider (OpenRouter), derived from ``strata.settings``.
4. ``strata doctor`` does not warn when ``STRATA_AGENT_SESSION_ID`` is unset,
   and warns only when it IS set in the shell.
5. ``REFERENCE.md`` walkthrough asks for the same OpenRouter key throughout.
6. ``strata doctor`` before registering prints one line saying to run
   ``strata register``, and skipped checks are never shown as passed.
7. ``strata register`` prints each line once; ``strata status`` outside a
   project gives user-facing advice; ``README.md`` notes virtualenv ``PATH``.

Each test runs in a temporary folder with a temporary ``HOME`` and no judge key.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent

_STRIPPED_ENV_KEYS = (
    "JUDGE_API_KEY",
    "STRATA_JUDGE_API_KEY",
    "ANTHROPIC_API_KEY",
    "STRATA_ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "JUDGE_BASE_URL",
    "STRATA_JUDGE_BASE_URL",
    "JUDGE_MODEL",
    "STRATA_MANAGER_MODEL",
    "JUDGE_PROVIDER",
    "STRATA_JUDGE_PROVIDER",
    "STRATA_AGENT_SCOPE",
    "STRATA_AGENT_SKILL",
    "STRATA_AGENT_SESSION_ID",
    "STRATA_DB_PATH",
    "STRATA_FLEET_CONFIG",
    "STRATA_SUMMARIES_DIR",
)


def _strata_bin() -> str:
    candidate = Path(sys.executable).parent / "strata"
    assert candidate.exists(), f"strata CLI executable not found at {candidate}"
    return str(candidate)


def _clean_env(tmp_path: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Environment with a fresh temporary HOME, venv bin first on PATH, and no judge key."""
    home = tmp_path / "temp_home"
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in _STRIPPED_ENV_KEYS}
    bin_dir = str(Path(sys.executable).parent)
    env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    env["HOME"] = str(home)
    env["CODEX_HOME"] = str(home / ".codex")
    env["XDG_STATE_HOME"] = str(home / ".local" / "state")
    env["XDG_CONFIG_HOME"] = str(home / ".config")
    if extra:
        env.update(extra)
    return env


def _run_cli(
    args: list[str],
    *,
    cwd: Path,
    tmp_path: Path,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [_strata_bin(), *args],
        cwd=cwd,
        env=_clean_env(tmp_path, extra_env),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _prepare_in_process_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cwd: Path) -> None:
    from strata.settings import get_settings

    home = tmp_path / "temp_home"
    home.mkdir(exist_ok=True)
    for key in _STRIPPED_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CODEX_HOME", str(home / ".codex"))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / ".local" / "state"))
    monkeypatch.chdir(cwd)
    get_settings.cache_clear()


# ---------------------------------------------------------------------------
# Item 1: strata doctor straight after strata register
# ---------------------------------------------------------------------------


def test_item1_doctor_after_register_passes_on_unopened_database(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    (project / ".git").mkdir()

    reg = _run_cli(
        ["register", "--yes", "--harness", "claude-code"], cwd=project, tmp_path=tmp_path
    )
    assert reg.returncode == 0, reg.stdout + reg.stderr
    db_file = project / ".strata" / "strata.db"
    assert not db_file.exists()

    doc = _run_cli(["doctor"], cwd=project, tmp_path=tmp_path)
    assert doc.returncode == 0, doc.stdout + doc.stderr
    assert not db_file.exists(), "strata doctor must not create strata.db"

    db_lines = [line for line in doc.stdout.splitlines() if "Database:" in line]
    assert len(db_lines) == 1, doc.stdout + doc.stderr
    db_line = db_lines[0]
    expected_db_msg = (
        "not created yet: it is created the first time `strata start` (or a memory command) runs"
    )
    assert expected_db_msg in db_line
    assert "strata register" not in db_line
    assert "Database:" not in doc.stderr


@pytest.mark.parametrize(
    "trace", ["summaries/g_root.md", "sessions/s1.json", "strata.db-wal", "strata.db.bak"]
)
def test_item1_a_used_project_whose_database_is_gone_still_fails(
    tmp_path: Path, trace: str
) -> None:
    """Only a project that was never used may read "not created yet": a missing database next
    to traces of use is lost memory, and doctor says so and fails, creating nothing."""
    project = tmp_path / "proj"
    project.mkdir()
    (project / ".git").mkdir()
    reg = _run_cli(
        ["register", "--yes", "--harness", "claude-code"], cwd=project, tmp_path=tmp_path
    )
    assert reg.returncode == 0, reg.stdout + reg.stderr
    left = project / ".strata" / trace
    left.parent.mkdir(parents=True, exist_ok=True)
    left.write_text("x", encoding="utf-8")
    db_file = project / ".strata" / "strata.db"

    doc = _run_cli(["doctor"], cwd=project, tmp_path=tmp_path)

    assert doc.returncode == 1, doc.stdout + doc.stderr
    out = doc.stdout + doc.stderr
    (db_line,) = [line for line in out.splitlines() if "Database:" in line]
    assert "no database at" in db_line and "has been used" in db_line
    assert "memory may be lost" in db_line
    assert "before you start an agent or `strata start`" in db_line
    assert "not created yet" not in db_line
    assert not db_file.exists(), "strata doctor must not create strata.db"


def test_item1_what_a_new_user_does_before_the_first_session_is_not_use(tmp_path: Path) -> None:
    """Editing the fleet and the config, registering again or for a second harness, and stray
    files leave no sign of use: doctor still passes, and says nothing about lost memory."""
    project = tmp_path / "proj"
    project.mkdir()
    (project / ".git").mkdir()
    steps = [
        ["register", "--yes", "--harness", "claude-code"],
        ["register", "--yes", "--harness", "claude-code"],
        ["register", "--yes", "--harness", "codex"],
        ["fleet", "describe", "g_root", "--description", "What this project is about."],
        ["config", "set", "memory.summary_max_words", "900"],
    ]
    for step in steps:
        run = _run_cli(step, cwd=project, tmp_path=tmp_path)
        assert run.returncode == 0, (step, run.stdout + run.stderr)
    for stray in (".DS_Store", "notes.txt"):
        (project / ".strata" / stray).write_text("x", encoding="utf-8")

    doc = _run_cli(["doctor"], cwd=project, tmp_path=tmp_path)

    out = doc.stdout + doc.stderr
    (db_line,) = [line for line in out.splitlines() if "Database:" in line]
    assert "memory may be lost" not in out, out
    assert "✗ Database" not in out and "Database: no database" not in db_line, db_line


# ---------------------------------------------------------------------------
# Item 2: strata start in an unregistered folder + existing env-var flow
# ---------------------------------------------------------------------------


def test_item2_start_in_unregistered_folder_prints_clear_notice(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from strata.__main__ import main
    from strata.settings import get_settings

    work = tmp_path / "unregistered"
    work.mkdir()
    _prepare_in_process_env(monkeypatch, tmp_path, work)
    port = _free_port()

    try:
        with patch("uvicorn.run") as mock_uvicorn:
            rc = main(["start", "--port", str(port)])
    finally:
        get_settings.cache_clear()

    assert rc == 0
    mock_uvicorn.assert_called_once()
    captured = capsys.readouterr()
    assert "not a registered" not in captured.out.lower(), captured.out
    notice_lines = [
        line
        for line in captured.err.splitlines()
        if "not a registered" in line.lower() and "strata register" in line.lower()
    ]
    assert len(notice_lines) == 1, captured.err
    notice = notice_lines[0]
    assert "strata.db" in notice
    assert "fleet.yaml" in notice
    assert "summaries" in notice


def test_item2_start_without_registering_using_env_vars_keeps_working(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from strata.__main__ import main
    from strata.settings import get_settings

    work = tmp_path / "caller_cwd"
    work.mkdir()
    custom = tmp_path / "custom_store"
    custom.mkdir()
    db_path = custom / "custom.db"
    fleet_path = custom / "custom-fleet.yaml"
    summaries_dir = custom / "custom-summaries"
    fleet_content = (
        "strata:\n  - id: L0\n    name: root\n    ordinal: 0\n"
        "scopes:\n  - id: g_env\n    name: EnvRoot\n    stratum_id: L0\n"
        "edges: []\n"
    )
    fleet_path.write_text(fleet_content, encoding="utf-8")

    _prepare_in_process_env(monkeypatch, tmp_path, work)
    monkeypatch.setenv("STRATA_DB_PATH", str(db_path))
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(fleet_path))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(summaries_dir))
    get_settings.cache_clear()
    port = _free_port()

    try:
        with patch("uvicorn.run") as mock_uvicorn:
            rc = main(["start", "--port", str(port)])
    finally:
        get_settings.cache_clear()

    assert rc == 0
    mock_uvicorn.assert_called_once()
    assert db_path.exists(), "custom STRATA_DB_PATH must be created and migrated"
    assert fleet_path.read_text(encoding="utf-8") == fleet_content
    # Nothing created in the unregistered cwd itself.
    assert not (work / "strata.db").exists()
    assert not (work / "fleet.yaml").exists()
    assert not (work / "summaries").exists()


# ---------------------------------------------------------------------------
# Item 3: missing-key warning in strata start
# ---------------------------------------------------------------------------


def test_item3_start_missing_key_warning_names_judge_api_key_and_openrouter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from strata.__main__ import main
    from strata.settings import get_settings

    work = tmp_path / "start_no_key"
    work.mkdir()
    _prepare_in_process_env(monkeypatch, tmp_path, work)
    port = _free_port()

    try:
        with patch("uvicorn.run"):
            rc = main(["start", "--port", str(port)])
    finally:
        get_settings.cache_clear()

    assert rc == 0
    err = capsys.readouterr().err
    key_lines = [line for line in err.splitlines() if "JUDGE_API_KEY:" in line]
    assert len(key_lines) == 1, err
    assert "ANTHROPIC_API_KEY:" not in err
    assert "OpenRouter" in key_lines[0]


def test_item3_preflight_derives_names_from_settings_resolution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import strata.settings as settings_mod
    from strata.preflight import _check_anthropic_api_key
    from strata.settings import get_settings

    work = tmp_path / "preflight_no_key"
    work.mkdir()
    _prepare_in_process_env(monkeypatch, tmp_path, work)

    try:
        check = _check_anthropic_api_key()
        assert check.passed is False
        assert check.kind == "soft"
        assert check.name == settings_mod.JUDGE_API_KEY_ENV
        assert settings_mod.JUDGE_API_KEY_ENV in check.message
        assert "OpenRouter" in check.message

        # Changing the settings constants must change the warning (cannot drift).
        monkeypatch.setattr(settings_mod, "JUDGE_API_KEY_ENV", "CUSTOM_JUDGE_KEY")
        monkeypatch.setattr(
            settings_mod, "DEFAULT_JUDGE_BASE_URL", "https://gateway.example.test/api"
        )
        get_settings.cache_clear()
        drifted = _check_anthropic_api_key()
        assert drifted.name == "CUSTOM_JUDGE_KEY"
        assert "CUSTOM_JUDGE_KEY" in drifted.message
        assert "gateway.example.test" in drifted.message
    finally:
        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# Item 4: strata doctor and STRATA_AGENT_SESSION_ID
# ---------------------------------------------------------------------------


def test_item4_doctor_does_not_warn_when_session_id_is_unset(tmp_path: Path) -> None:
    project = tmp_path / "proj_no_sess"
    project.mkdir()
    (project / ".git").mkdir()

    reg = _run_cli(
        ["register", "--yes", "--harness", "claude-code"], cwd=project, tmp_path=tmp_path
    )
    assert reg.returncode == 0, reg.stdout + reg.stderr

    doc = _run_cli(["doctor"], cwd=project, tmp_path=tmp_path)
    assert doc.returncode == 0, doc.stdout + doc.stderr
    assert "Agent session ID:" not in doc.stderr
    assert any("Agent session ID:" in line for line in doc.stdout.splitlines()), doc.stdout


def test_item4_doctor_warns_when_session_id_is_set_in_shell(tmp_path: Path) -> None:
    project = tmp_path / "proj_with_sess"
    project.mkdir()
    (project / ".git").mkdir()

    reg = _run_cli(
        ["register", "--yes", "--harness", "claude-code"], cwd=project, tmp_path=tmp_path
    )
    assert reg.returncode == 0, reg.stdout + reg.stderr

    doc = _run_cli(
        ["doctor"],
        cwd=project,
        tmp_path=tmp_path,
        extra_env={"STRATA_AGENT_SESSION_ID": "sess_from_shell"},
    )
    assert doc.returncode == 0, doc.stdout + doc.stderr
    warn_lines = [line for line in doc.stderr.splitlines() if "Agent session ID:" in line]
    assert len(warn_lines) == 1, doc.stderr
    assert "sess_from_shell" in warn_lines[0]
    assert "splits one session in two" in warn_lines[0]


# ---------------------------------------------------------------------------
# Item 5: REFERENCE.md walkthrough key consistency
# ---------------------------------------------------------------------------


def test_item5_reference_walkthrough_asks_for_one_openrouter_key() -> None:
    reference = (ROOT / "REFERENCE.md").read_text(encoding="utf-8")
    step1_start = reference.index("### 1. Prerequisites")
    step2_start = reference.index("### 2. Install")
    step1 = reference[step1_start:step2_start]

    assert "openrouter.ai/keys" in step1
    assert "console.anthropic.com" not in step1


# ---------------------------------------------------------------------------
# Item 6: strata doctor before registering & skipped checks never shown as passed
# ---------------------------------------------------------------------------


def test_item6_doctor_before_registering_fails_config_skips_dependents_and_keeps_key_check(
    tmp_path: Path,
) -> None:
    work = tmp_path / "fresh_unregistered"
    work.mkdir()

    doc = _run_cli(["doctor"], cwd=work, tmp_path=tmp_path)
    assert doc.returncode == 1
    combined = doc.stdout + doc.stderr
    # Exactly one hard failure (Project config) saying to run strata register.
    hard_fail_lines = [
        line for line in doc.stderr.splitlines() if line.lstrip().startswith(("✗", "x "))
    ]
    assert len(hard_fail_lines) == 1, combined
    assert "Project config:" in hard_fail_lines[0]
    assert "strata register" in hard_fail_lines[0]

    # Checks depending on registration are shown as skipped, never as passed.
    skipped_lines = [line for line in combined.splitlines() if ": skipped" in line.lower()]
    assert len(skipped_lines) >= 10, combined
    for line in skipped_lines:
        assert not line.lstrip().startswith("✓"), f"skipped check marked passed: {line}"
        assert not line.lstrip().startswith("OK "), f"skipped check marked passed: {line}"

    # Project-independent checks (including Judge key and Judge check) still run.
    assert any("Judge key:" in line for line in combined.splitlines()), combined
    assert any("Judge check:" in line for line in combined.splitlines()), combined
    assert not (work / "strata.db").exists()


def test_item6_doctor_never_marks_skipped_checks_as_passed(tmp_path: Path) -> None:
    project = tmp_path / "proj_a"
    project.mkdir()
    (project / ".git").mkdir()

    reg = _run_cli(
        ["register", "--yes", "--harness", "claude-code"], cwd=project, tmp_path=tmp_path
    )
    assert reg.returncode == 0, reg.stdout + reg.stderr

    # Case A: registered project, DB not created yet -> DB-dependent checks are skipped.
    doc_a = _run_cli(["doctor"], cwd=project, tmp_path=tmp_path)
    assert doc_a.returncode == 0, doc_a.stdout + doc_a.stderr
    skipped_lines_a = [
        line for line in (doc_a.stdout + doc_a.stderr).splitlines() if ": skipped" in line.lower()
    ]
    assert len(skipped_lines_a) >= 4, doc_a.stdout + doc_a.stderr
    for line in skipped_lines_a:
        assert not line.lstrip().startswith("✓"), f"skipped check marked passed: {line}"
        assert not line.lstrip().startswith("OK "), f"skipped check marked passed: {line}"

    # Case B: malformed config.toml -> dependent checks skipped, never marked passed.
    (project / ".strata" / "config.toml").write_text("bad = [toml", encoding="utf-8")
    doc_b = _run_cli(["doctor"], cwd=project, tmp_path=tmp_path)
    assert doc_b.returncode == 1
    skipped_lines_b = [
        line for line in (doc_b.stdout + doc_b.stderr).splitlines() if ": skipped" in line.lower()
    ]
    assert len(skipped_lines_b) >= 4, doc_b.stdout + doc_b.stderr
    for line in skipped_lines_b:
        assert not line.lstrip().startswith("✓"), f"skipped check marked passed: {line}"
        assert not line.lstrip().startswith("OK "), f"skipped check marked passed: {line}"


# ---------------------------------------------------------------------------
# Item 7: smaller fixes
# ---------------------------------------------------------------------------


def test_item7_register_prints_each_line_once(tmp_path: Path) -> None:
    project = tmp_path / "proj_reg_dedup"
    project.mkdir()
    (project / ".git").mkdir()

    first = _run_cli(
        ["register", "--yes", "--harness", "claude-code", "--harness", "codex"],
        cwd=project,
        tmp_path=tmp_path,
    )
    assert first.returncode == 0, first.stdout + first.stderr
    assert first.stdout.count("Codex sandbox config cannot deny") == 1, first.stdout
    claude_section = first.stdout[
        first.stdout.index("== claude-code ==") : first.stdout.index("== codex ==")
    ]
    assert "Codex sandbox config cannot deny" not in claude_section

    second = _run_cli(
        ["register", "--yes", "--harness", "claude-code", "--harness", "codex"],
        cwd=project,
        tmp_path=tmp_path,
    )
    assert second.returncode == 0, second.stdout + second.stderr
    assert second.stdout.count("kept user's .claude/settings.json") == 1, second.stdout
    kept_codex = [
        line
        for line in second.stdout.splitlines()
        if "kept user's" in line and ".codex/config.toml" in line
    ]
    assert len(kept_codex) == 1, second.stdout
    non_empty_second = [line for line in second.stdout.splitlines() if line.strip()]
    assert len(non_empty_second) == len(set(non_empty_second)), second.stdout


def test_item7_register_codex_prints_deny_gap_exactly_once(tmp_path: Path) -> None:
    from strata import install

    assert install.codex_sandbox_can_deny_workspace_path() is False
    project = tmp_path / "proj_codex_deny_gap"
    project.mkdir()
    (project / ".git").mkdir()

    first = _run_cli(
        ["register", "--yes", "--harness", "codex"],
        cwd=project,
        tmp_path=tmp_path,
    )
    assert first.returncode == 0, first.stdout + first.stderr
    assert first.stdout.count(install.CODEX_WORKSPACE_DENY_GAP) == 1, first.stdout

    second = _run_cli(
        ["register", "--yes", "--harness", "codex"],
        cwd=project,
        tmp_path=tmp_path,
    )
    assert second.returncode == 0, second.stdout + second.stderr
    assert second.stdout.count(install.CODEX_WORKSPACE_DENY_GAP) == 1, second.stdout


def test_item7_status_outside_project_gives_user_advice(tmp_path: Path) -> None:
    work = tmp_path / "outside_status"
    work.mkdir()

    res = _run_cli(["status"], cwd=work, tmp_path=tmp_path)
    assert res.returncode == 1
    assert "strata register" in res.stderr
    assert "In the Strata repo" not in res.stderr


def test_item7_readme_mentions_virtualenv_must_stay_on_path() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    install_start = readme.index("## Install and run")
    quick_start = readme.index("## Quick start")
    install_section = readme[install_start:quick_start]

    assert "virtual environment" in install_section.lower()
    assert "PATH" in install_section


# ---------------------------------------------------------------------------
# End-to-end: clean temp folder -> strata register -> strata doctor
# ---------------------------------------------------------------------------


def test_e2e_clean_folder_register_then_doctor_passes_naming_only_missing_key(
    tmp_path: Path,
) -> None:
    project = tmp_path / "newcomer_project"
    project.mkdir()
    (project / ".git").mkdir()

    reg = _run_cli(
        [
            "register",
            "--yes",
            "--harness",
            "claude-code",
            "--harness",
            "codex",
            "--description",
            "Demo project memory",
        ],
        cwd=project,
        tmp_path=tmp_path,
    )
    assert reg.returncode == 0, reg.stdout + reg.stderr

    doc = _run_cli(["doctor"], cwd=project, tmp_path=tmp_path)
    assert doc.returncode == 0, doc.stdout + doc.stderr
    # Zero hard failures anywhere.
    assert "✗" not in doc.stderr
    # The only warning on stderr is the one thing genuinely missing: the judge key.
    warn_lines = [line for line in doc.stderr.splitlines() if line.strip()]
    assert len(warn_lines) == 1, doc.stderr
    assert "Judge key:" in warn_lines[0]
    assert "JUDGE_API_KEY" in warn_lines[0]
