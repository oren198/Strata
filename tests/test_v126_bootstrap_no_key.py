"""Tests for ``strata publication bootstrap`` with no judge key (#297)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from strata.__main__ import main
from strata.migrator import run_migrations
from strata.publication import read_publication
from strata.record_store import RecordStore
from strata.settings import get_settings

_FLEET_YAML = """\
strata:
  - id: L0
    name: Executive
    ordinal: 0
scopes:
  - id: g_ceo
    name: CEO
    stratum_id: L0
    description: Company-wide decisions
edges: []
"""


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _seed_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    fleet_path = tmp_path / "fleet.yaml"
    fleet_path.write_text(_FLEET_YAML, encoding="utf-8")
    db_path = tmp_path / "test.db"
    summaries_dir = tmp_path / "summaries"
    summaries_dir.mkdir()

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(fleet_path))
    monkeypatch.setenv("STRATA_DB_PATH", str(db_path))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(summaries_dir))
    for var in ("JUDGE_API_KEY", "ANTHROPIC_API_KEY", "STRATA_ANTHROPIC_API_KEY", "JUDGE_BASE_URL"):
        monkeypatch.delenv(var, raising=False)

    get_settings.cache_clear()
    run_migrations(str(db_path))
    return fleet_path, db_path, summaries_dir


def test_publication_bootstrap_no_key_exits_1_with_plain_message_and_unchanged_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No judge key: exit 1, plain stderr message naming key & how to set it, no store writes."""
    _fleet_path, db_path, summaries_dir = _seed_store(tmp_path, monkeypatch)

    with RecordStore(str(db_path)) as rs:
        acts_before = rs.list_publication_acts(scope_id="g_ceo")
    files_before = sorted(p.relative_to(summaries_dir) for p in summaries_dir.rglob("*"))

    rc = main(["publication", "bootstrap", "g_ceo"])
    captured = capsys.readouterr()

    assert rc == 1
    assert captured.out == ""
    assert "Traceback" not in captured.err
    assert "JUDGE_API_KEY" in captured.err
    assert ".env" in captured.err or "export" in captured.err

    assert read_publication("g_ceo", summaries_dir=str(summaries_dir)) == []
    with RecordStore(str(db_path)) as rs:
        assert rs.list_publication_acts(scope_id="g_ceo") == acts_before
    files_after = sorted(p.relative_to(summaries_dir) for p in summaries_dir.rglob("*"))
    assert files_after == files_before


def test_publication_bootstrap_no_key_subprocess_has_no_traceback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end CLI invocation with no judge key prints no Python traceback."""
    fleet_path, db_path, summaries_dir = _seed_store(tmp_path, monkeypatch)
    clean_env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("STRATA_", "JUDGE_", "ANTHROPIC_", "OPENROUTER_"))
    }
    clean_env["STRATA_FLEET_CONFIG"] = str(fleet_path)
    clean_env["STRATA_DB_PATH"] = str(db_path)
    clean_env["STRATA_SUMMARIES_DIR"] = str(summaries_dir)

    proc = subprocess.run(
        [sys.executable, "-m", "strata", "publication", "bootstrap", "g_ceo"],
        cwd=tmp_path,
        env=clean_env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 1
    assert proc.stdout == ""
    assert "Traceback" not in proc.stderr
    assert "JUDGE_API_KEY" in proc.stderr
    assert ".env" in proc.stderr or "export" in proc.stderr
    assert read_publication("g_ceo", summaries_dir=str(summaries_dir)) == []


def test_publication_bootstrap_with_key_and_fake_judge_succeeds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """With a judge key and a fake judge client, bootstrap still succeeds and writes the item."""
    _fleet_path, _db_path, summaries_dir = _seed_store(tmp_path, monkeypatch)
    monkeypatch.setenv("JUDGE_API_KEY", "sk-or-v1-fake-test-key")
    get_settings.cache_clear()

    block = MagicMock()
    block.type = "tool_use"
    block.input = {
        "decision": "accept",
        "reasoning": "One directive is fit for export.",
        "items": [
            {
                "content": "Use protobuf for all RPC.",
                "kind": "directive",
                "subject": "rpc",
                "anchors": ["subject:rpc"],
            }
        ],
    }
    response = MagicMock()
    response.content = [block]
    response.usage = None

    fake_client = MagicMock()
    fake_client.api_key = "sk-or-v1-fake-test-key"
    fake_client.messages.create.return_value = response

    with patch("anthropic.Anthropic", return_value=fake_client):
        rc = main(["publication", "bootstrap", "g_ceo"])

    captured = capsys.readouterr()
    assert rc == 0
    assert "Bootstrapped 1 published item(s)" in captured.out
    assert captured.err == ""
    items = read_publication("g_ceo", summaries_dir=str(summaries_dir))
    assert len(items) == 1
    assert items[0].content == "Use protobuf for all RPC."
