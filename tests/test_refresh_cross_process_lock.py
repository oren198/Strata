"""``strata refresh`` and ``strata launch``'s pre-session refresh take the cross-process scope lock
(ADR 0012), like every other summary writer: while another PROCESS holds a scope's lock, a refresh
of that scope does not judge or write until it is released.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from strata import locks
from strata.migrator import run_migrations
from strata.record_store import ContributorRef, RecordStore
from strata.scope_manager import ScopeManagerJudgment
from strata.settings import Settings, get_settings
from strata.summary_store import ScopeSummary, SummaryStore

FLEET_YAML = """
strata:
  - id: L0
    name: Root
    ordinal: 0
scopes:
  - id: g_root
    name: Root Scope
    stratum_id: L0
edges: []
"""

HOLDER = textwrap.dedent(
    """
    import sys
    from pathlib import Path
    from strata import locks

    locks.configure_lock_dir(Path(sys.argv[1]))
    with locks.scope_lock(sys.argv[2]):
        print("held", flush=True)
        sys.stdin.readline()
    print("released", flush=True)
    """
)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    """A scope with one pending input change, the CLI's settings, and NO lock directory configured
    in this process (an earlier test must not hide the bug)."""
    fleet_yaml = tmp_path / "fleet.yaml"
    fleet_yaml.write_text(FLEET_YAML, encoding="utf-8")
    db_path = str(tmp_path / "test.db")
    run_migrations(db_path)
    summaries_dir = str(tmp_path / "summaries")
    SummaryStore(summaries_dir).write(
        "g_root",
        ScopeSummary(
            scope_id="g_root",
            directives=[],
            context="Before.",
            updated_at="2026-09-05T00:00:00+00:00",
        ),
    )
    with RecordStore(db_path) as store:
        notice = store.append_contribution(
            scope_id="g_root",
            content="[Input change chg_a: item p_1 was withdrawn.]",
            proposed_classification="context",
            subject="manager-refresh",
            supersedes=None,
            contributor=ContributorRef(
                scope_id="g_root",
                skill="scope-manager",
                session_id="refresh",
                ts="2026-09-05T00:00:00+00:00",
            ),
        )
        store.append_change_event(
            change_id="chg_a",
            contribution_id=notice.id,
            scope_id="g_root",
            item_id="p_1",
            kind="withdrawn",
            before="Ship behind a flag.",
            after=None,
        )
    monkeypatch.setenv("STRATA_DB_PATH", db_path)
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", summaries_dir)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(fleet_yaml))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setattr(locks, "_lock_dir", None)
    get_settings.cache_clear()
    settings = Settings(
        db_path=db_path,
        summaries_dir=summaries_dir,
        fleet_yaml_path=str(fleet_yaml),
        anthropic_api_key="sk-test",
    )
    yield tmp_path, settings
    get_settings.cache_clear()


class _OtherProcessHoldsTheScopeLock:
    """A separate OS process that holds scope_lock('g_root') until told to let go."""

    def __init__(self, lock_dir: Path) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-c", HOLDER, str(lock_dir), "g_root"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            env={**os.environ, "PYTHONPATH": str(Path(locks.__file__).parents[1])},
        )
        assert self.proc.stdout is not None
        assert self.proc.stdout.readline().strip() == "held"

    def release(self) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write("go\n")
        self.proc.stdin.flush()
        self.proc.wait(timeout=30)

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=10)


def _fake_manager(judged: list[str]) -> MagicMock:
    def fake_judge(**kwargs: Any) -> ScopeManagerJudgment:
        judged.append(kwargs["scope"].id)
        return ScopeManagerJudgment(
            decision="accept_as_context",
            reasoning="Reconciled.",
            new_summary=ScopeSummary(
                scope_id="g_root",
                directives=[],
                context="After the refresh.",
                updated_at="2026-09-05T01:00:00+00:00",
            ),
        )

    manager = MagicMock()
    manager.judge.side_effect = fake_judge
    manager.judge_batch.side_effect = AssertionError("one notice here")
    return manager


def _summary_context(project_dir: Path) -> str:
    return SummaryStore(str(project_dir / "summaries")).read("g_root").context


def _blocked_until_released(project, run) -> None:  # noqa: ANN001
    tmp_path, settings = project
    judged: list[str] = []
    holder = _OtherProcessHoldsTheScopeLock(tmp_path / ".locks")
    try:
        import anthropic

        with (
            patch("strata.settings.get_settings", return_value=settings),
            patch("strata.scope_manager.ScopeManager", return_value=_fake_manager(judged)),
            patch("anthropic.Anthropic", return_value=MagicMock(spec=anthropic.Anthropic)),
        ):
            done = threading.Event()
            thread = threading.Thread(target=lambda: (run(), done.set()), daemon=True)
            thread.start()
            time.sleep(1.5)  # long enough for an unlocked refresh to have finished
            assert not done.is_set(), "the refresh finished while another process held the lock"
            assert judged == [], "the refresh judged while another process held the lock"
            assert _summary_context(tmp_path) == "Before."
            holder.release()
            assert done.wait(20), "the refresh did not finish after the lock was released"
            thread.join(5)
        assert judged == ["g_root"]
        assert _summary_context(tmp_path) == "After the refresh."
    finally:
        holder.close()


def test_strata_refresh_waits_for_another_process_holding_the_scope_lock(project) -> None:  # noqa: ANN001
    import argparse

    from strata.__main__ import cmd_refresh

    _blocked_until_released(
        project, lambda: cmd_refresh(argparse.Namespace(scope="g_root", all=False))
    )


def test_the_launch_refresh_waits_for_another_process_holding_the_scope_lock(project) -> None:  # noqa: ANN001
    from strata.__main__ import _run_manager_refresh

    _blocked_until_released(project, lambda: _run_manager_refresh("g_root", skip=False))
