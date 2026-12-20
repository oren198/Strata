"""1.25: timestamps stored in mixed formats are compared as timestamps, not as strings.

The record store stamps most rows with SQLite's ``datetime('now')`` (``2026-12-20 12:31:30``);
``judge_usage`` stamps its own rows in ISO form (``2026-12-20T12:31:30+00:00``). Every comparison
between values that can come from different writers was audited; the one that compared them as
plain strings is the ``since`` bound of the judge usage report (``strata stats judge --since`` and
``GET /judge-usage?since=``), which takes any ISO 8601 date or time. As a string, ``' '`` sorts
before ``'T'``, ``'+'`` before ``'Z'``, and an offset other than UTC is not converted.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from strata.judge_usage import judge_usage_report
from strata.migrator import run_migrations

#: Two calls on one day, in the form the judge_usage writer stamps them.
_MORNING = "2026-12-20T09:00:00+00:00"
_AFTERNOON = "2026-12-20T13:00:00+00:00"


def _store_with_two_calls(tmp_path: Path) -> str:
    db_path = str(tmp_path / "strata.db")
    run_migrations(db_path)
    conn = sqlite3.connect(db_path)
    conn.executemany(
        "INSERT INTO judge_usage (id, created_at, scope_id, call_kind, contribution_id, model, "
        "provider, latency_ms, input_tokens, output_tokens) "
        "VALUES (?, ?, 'g_a', 'judgment', NULL, 'm', NULL, 1, ?, 1)",
        [("jus_morning", _MORNING, 10), ("jus_afternoon", _AFTERNOON, 20)],
    )
    conn.commit()
    conn.close()
    return db_path


def _input_tokens(db_path: str, since: str | None) -> int:
    report = judge_usage_report(db_path, since=since, cap=0)
    return sum(row["input_tokens"] for row in report["rows"])


def test_since_in_the_record_stores_own_form_drops_the_earlier_call(tmp_path: Path) -> None:
    # 12:00 UTC written as SQLite writes it: the 09:00 call is before it.
    assert _input_tokens(_store_with_two_calls(tmp_path), "2026-12-20 12:00:00") == 20


def test_since_with_an_offset_is_read_in_utc(tmp_path: Path) -> None:
    # 14:00 at +02:00 is 12:00 UTC: the 13:00 UTC call is after it.
    assert _input_tokens(_store_with_two_calls(tmp_path), "2026-12-20T14:00:00+02:00") == 20


def test_since_with_z_keeps_a_call_at_that_second(tmp_path: Path) -> None:
    # "at or after": the call stamped 13:00:00+00:00 is AT 13:00:00Z.
    assert _input_tokens(_store_with_two_calls(tmp_path), "2026-12-20T13:00:00Z") == 20


def test_a_date_and_no_bound_keep_working(tmp_path: Path) -> None:
    # Guard, not a fix: the forms that already compared correctly are unchanged.
    db_path = _store_with_two_calls(tmp_path)
    assert _input_tokens(db_path, "2026-12-20") == 30
    assert _input_tokens(db_path, "2026-12-21") == 0
    assert _input_tokens(db_path, _AFTERNOON) == 20
    assert _input_tokens(db_path, None) == 30
