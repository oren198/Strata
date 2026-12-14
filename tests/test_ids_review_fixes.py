"""Review fixes for the id paths: the "." directory, the binding file, a case-insensitive file
system, how an owner is shown, and what each entry point says about an unsafe session id.
"""

from __future__ import annotations

import argparse
import io
import logging
import sys
from pathlib import Path

import pytest

from strata import safe_paths
from strata.binding_persist import binding_path
from strata.fleet_changes import owner_label
from strata.safe_paths import UnsafeIdError, contained_path
from strata.summary_store import SummaryStore


def test_a_dot_directory_still_contains(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    with pytest.raises(UnsafeIdError):
        contained_path(".", "../x.md")
    with pytest.raises(UnsafeIdError):
        contained_path("", "../x.md")
    assert contained_path(".", "a/b.md") == Path("a/b.md")
    assert contained_path("store", "a/b.md") == Path("store/a/b.md")
    store = SummaryStore(".")
    with pytest.raises(UnsafeIdError):
        store.path_for("../x")
    assert store.path_for("g_ok") == Path("g_ok.md")


def test_the_binding_file_path_is_contained(tmp_path: Path) -> None:
    with pytest.raises(UnsafeIdError):
        binding_path(tmp_path, "../q")
    assert binding_path(tmp_path, "sess_1").parent == tmp_path


def test_the_operator_folder_check_follows_the_file_system(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = SummaryStore(str(tmp_path / "summaries"))
    monkeypatch.setattr(safe_paths, "_fs_ignores_case", lambda directory: False)
    assert store.path_for("Operator/g_root").name == "g_root.md"  # a separate folder here
    monkeypatch.setattr(safe_paths, "_fs_ignores_case", lambda directory: True)
    with pytest.raises(UnsafeIdError):
        store.path_for("Operator/g_root")
    with pytest.raises(UnsafeIdError):
        store.path_for("operator/g_root")


def test_an_owner_is_shown_so_a_scope_called_operator_is_not_the_operator() -> None:
    assert owner_label(None) == "the operator"
    assert owner_label("operator") == "scope:operator"
    assert owner_label("g_root") == "g_root"
    jsx = (Path(safe_paths.__file__).parent / "_ui" / "fleet-changes.jsx").read_text("utf-8")
    assert 'row.owner_scope_id || "operator"' not in jsx
    assert "scope:operator" in jsx


def test_the_stop_hook_never_crashes_on_an_unsafe_session_id(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    from strata.__main__ import cmd_freshness_hook

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_AGENT_SESSION_ID", "../q")
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"session_id": "../q", "transcript_path": "x"}'))
    assert cmd_freshness_hook(argparse.Namespace()) == 0
    assert not (tmp_path.parent / "q.json").exists()


def test_the_session_start_hook_never_crashes_on_an_unsafe_session_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from strata.__main__ import cmd_session_start_hook

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_AGENT_SESSION_ID", "../q")
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    assert cmd_session_start_hook(argparse.Namespace()) == 0


async def test_the_mcp_server_keeps_working_and_names_an_unsafe_session_id(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from unittest.mock import patch

    from strata.fleet_config import FleetConfig
    from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml

    db_path = _make_db(tmp_path)
    fleet_path = _make_fleet_yaml(tmp_path)
    mod = _load_mcp_module(db_path, str(tmp_path / "sum"), str(fleet_path))
    fleet = FleetConfig.load(fleet_path)
    with (
        patch.object(mod, "_AGENT_SCOPE", "g_backend"),
        patch.object(mod, "_AGENT_SESSION_ID", "../q"),
        patch.object(mod, "_load_fleet", return_value=fleet),
        caplog.at_level(logging.WARNING),
    ):
        result = await mod.strata_read_perspective("g_backend")
    assert result["scope_id"] == "g_backend"
    assert "leads outside" in caplog.text
    assert not (tmp_path / "q.json").exists()


def test_strata_launch_refuses_an_unsafe_session_override_with_a_clear_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    from strata.__main__ import _unsafe_session_message

    message = _unsafe_session_message("../q")
    assert message is not None and "--session" in message and "'../q'" in message
    assert _unsafe_session_message("sess_ok") is None
    assert _unsafe_session_message("a/b") is None  # a subfolder works today
