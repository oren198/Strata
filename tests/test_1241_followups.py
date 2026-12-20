"""1.24.1 follow-ups. F1: no judge-output cap left as a literal in scope_manager (the review-pass
and bootstrap calls use ``judge_max_tokens``). F2: the enable-act baseline compares timestamps as
timestamps, not as strings."""

from __future__ import annotations

import ast
import contextlib
import re
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock

from strata import review_pass as rp
from strata.scope_manager import ScopeManager

SRC = Path(__file__).resolve().parents[1] / "src" / "strata" / "scope_manager.py"
#: A judge-output cap (the first-try ceiling's size). Smaller literals are the fixed limits of the
#: small side calls (rescue and re-check answers: a few words); they are not judge verdicts.
JUDGE_CAP_FLOOR = 2048


def test_no_judge_output_cap_is_a_literal_in_scope_manager() -> None:
    literals = [
        (node.value.lineno, node.value.value)
        for node in ast.walk(ast.parse(SRC.read_text(encoding="utf-8")))
        if isinstance(node, ast.keyword)
        and node.arg == "max_tokens"
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, int)
        and node.value.value >= JUDGE_CAP_FLOOR
    ]
    assert literals == []


def _manager(tmp_path: Path, cap: int) -> tuple[ScopeManager, MagicMock]:
    cfg = tmp_path / ".strata" / "config.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(f"[judge]\njudge_max_tokens = {cap}\n", encoding="utf-8")
    client = MagicMock()
    manager = ScopeManager(client=client, config_path=cfg)
    seen = MagicMock()
    manager._messages_create = seen  # type: ignore[method-assign]  # noqa: SLF001
    return manager, seen


def test_the_review_call_uses_judge_max_tokens(tmp_path: Path) -> None:
    manager, seen = _manager(tmp_path, 2048)
    with contextlib.suppress(Exception):  # the answer is a mock; only the request matters
        manager.review(scope_id="g_a", user_message="SCOPE g_a")
    assert seen.call_args.kwargs["max_tokens"] == 2048


def test_the_bootstrap_call_uses_judge_max_tokens(tmp_path: Path) -> None:
    src = SRC.read_text(encoding="utf-8")
    start = src.index("submit_bootstrap_publication` exactly once.")
    window = src[start : start + 1200]
    assert re.search(r"max_tokens=self\._first_try_cap\(\)", window)


def test_a_judgment_before_the_enable_act_counts_as_before_it_even_in_iso_format(
    tmp_path: Path,
) -> None:
    """The act row is 'YYYY-MM-DD HH:MM:SS'; an ISO 'YYYY-MM-DDTHH:MM:SS+00:00' stamp one second
    EARLIER on the same day is still before it (as a string it sorts after: 'T' > ' ')."""
    from strata.migrator import run_migrations  # noqa: PLC0415
    from strata.record_store import RecordStore  # noqa: PLC0415

    db = str(tmp_path / "s.db")
    run_migrations(db)
    with RecordStore(db) as store:
        conn = store._conn  # noqa: SLF001
        with conn:
            conn.execute(
                "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
                "contributor_scope_id, contributor_session_id, contributor_ts) "
                "VALUES ('c_1', 'g_a', 'n', 'context', 'g_a', 's', 't')"
            )
            conn.execute(
                "INSERT INTO judgments (id, contribution_id, decision, judged_by, created_at) "
                "VALUES ('j_1', 'c_1', 'accept_as_context', 'm', '2026-12-20T11:59:59+00:00')"
            )
            conn.execute(
                "INSERT INTO review_pass_acts (id, action, every, created_at) "
                "VALUES ('ra_1', 'enable', 1, '2026-12-20 12:00:00')"
            )
        assert rp._enable_milestone(conn, 1) == 1  # noqa: SLF001
    assert datetime(2026, 12, 20, tzinfo=UTC)
