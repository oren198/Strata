"""Slice 2 (ADR 0020 D4): own-directive size alerts. One row per UPWARD crossing, never a trim, a
refusal or a re-ask; the alert is written after the summary write and never changes a judgment."""

from __future__ import annotations

from pathlib import Path

import pytest

from strata import metrics
from strata.record_store import RecordStore
from strata.summary_store import Directive, ScopeSummary
from tests.v121_126_support import NEW_RULE, World, directive_answer


def _store(tmp_path: Path) -> RecordStore:
    from strata.migrator import run_migrations

    db = str(tmp_path / "s.db")
    run_migrations(db)
    return RecordStore(db)


def _summary(scope_id: str, sizes: list[int], *, foreign: int = 0) -> ScopeSummary:
    directives = [
        Directive(
            id=f"c_own{i}",
            content=" ".join("w" for _ in range(n)),
            source_scope_id=scope_id,
            created_at=f"2026-01-0{i + 1}T00:00:00+00:00",
        )
        for i, n in enumerate(sizes)
    ]
    if foreign:
        directives.append(
            Directive(
                id="c_foreign",
                content=" ".join("w" for _ in range(foreign)),
                source_scope_id="g_other",
                created_at="2026-01-01T00:00:00+00:00",
            )
        )
    return ScopeSummary(scope_id=scope_id, directives=directives, context="", updated_at="t")


def _check(store, summary, cfg=None):
    return metrics.check_directive_size(store, summary.scope_id, summary, config_path=cfg)


def _config(tmp_path: Path, body: str) -> Path:
    path = tmp_path / ".strata" / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def test_crossing_warn_writes_one_warn_row_and_a_second_write_while_above_writes_none(tmp_path):
    store = _store(tmp_path)
    assert _check(store, _summary("g_a", [100, 100])) == []  # 200 words: below both
    assert _check(store, _summary("g_a", [100, 100, 150])) == ["directive_size_warn"]  # 350
    assert _check(store, _summary("g_a", [100, 100, 160])) == []  # still above: no row
    rows = store.list_metric_events(kind="directive_size_warn")
    assert len(rows) == 1 and rows[0]["detail"] == {"words": 350, "warn": 300}


def test_dropping_below_resets_silently_and_crossing_again_writes_one_more(tmp_path):
    store = _store(tmp_path)
    _check(store, _summary("g_a", [350]))
    assert len(store.list_metric_events(kind="directive_size_warn")) == 1
    assert _check(store, _summary("g_a", [100])) == []  # back below: nothing written
    assert len(store.list_metric_events()) == 1
    assert store.list_open_size_alerts() == []
    assert _check(store, _summary("g_a", [400])) == ["directive_size_warn"]
    assert len(store.list_metric_events(kind="directive_size_warn")) == 2


def test_the_alert_level_lists_the_n_oldest_own_directives(tmp_path):
    store = _store(tmp_path)
    kinds = _check(store, _summary("g_a", [100, 100, 100, 100, 100, 100]))  # 600 words
    assert kinds == ["directive_size_warn", "directive_size_alert"]  # one jump crosses both
    [alert] = store.list_metric_events(kind="directive_size_alert")
    assert alert["detail"] == {
        "words": 600,
        "alert": 400,
        "oldest": ["c_own0", "c_own1", "c_own2", "c_own3", "c_own4"],  # 5 by default
    }
    assert [(a["level"], a["oldest"]) for a in store.list_open_size_alerts()] == [
        ("alert", ["c_own0", "c_own1", "c_own2", "c_own3", "c_own4"]),
        ("warn", []),
    ]


@pytest.mark.parametrize(("listed", "expected"), [(0, []), (2, ["c_own0", "c_own1"])])
def test_alert_oldest_listed_is_a_setting(tmp_path, listed, expected):
    store = _store(tmp_path)
    cfg = _config(tmp_path, f"[memory]\nalert_oldest_listed = {listed}\n")
    _check(store, _summary("g_a", [100] * 5), cfg)
    [alert] = store.list_metric_events(kind="directive_size_alert")
    assert alert["detail"]["oldest"] == expected


def test_levels_come_from_the_settings(tmp_path):
    store = _store(tmp_path)
    cfg = _config(tmp_path, "[memory]\ndirective_warn_words = 30\ndirective_alert_words = 60\n")
    assert _check(store, _summary("g_a", [40]), cfg) == ["directive_size_warn"]
    assert _check(store, _summary("g_a", [70]), cfg) == ["directive_size_alert"]


def test_warn_not_below_alert_is_a_misconfig_that_falls_back_to_the_defaults(tmp_path):
    store = _store(tmp_path)
    cfg = _config(tmp_path, "[memory]\ndirective_warn_words = 50\ndirective_alert_words = 50\n")
    assert _check(store, _summary("g_a", [40]), cfg) == []  # defaults 300/400, not 50
    assert _check(store, _summary("g_a", [320]), cfg) == ["directive_size_warn"]


def test_inherited_directives_are_not_counted(tmp_path):
    store = _store(tmp_path)
    assert _check(store, _summary("g_a", [100], foreign=900)) == []


def test_each_scope_has_its_own_state(tmp_path):
    store = _store(tmp_path)
    assert _check(store, _summary("g_a", [350])) == ["directive_size_warn"]
    assert _check(store, _summary("g_b", [350])) == ["directive_size_warn"]


def test_a_missing_state_table_never_raises(tmp_path):
    import sqlite3

    store = _store(tmp_path)
    conn = sqlite3.connect(store.db_path)
    conn.execute("DROP TABLE directive_size_state")
    conn.commit()
    conn.close()
    assert _check(store, _summary("g_a", [500])) == []


def test_a_judged_write_that_crosses_the_level_never_changes_the_judgment(tmp_path):
    """The alert follows the summary write: the same contribution is judged and stored whether
    or not the scope crosses a level."""
    w = World(tmp_path)
    cfg = _config(tmp_path, "[memory]\ndirective_warn_words = 3\ndirective_alert_words = 6\n")
    import os

    cwd = os.getcwd()
    os.chdir(tmp_path)  # the app reads the project config from the working directory
    try:
        outcome = w.propose(directive_answer([{"op": "append"}]), content=NEW_RULE)
    finally:
        os.chdir(cwd)
    assert cfg.exists()
    assert w.store.get_judgment(outcome.contribution_id).decision == "accept_as_directive"
    assert any(d.content == NEW_RULE for d in w.summaries.read("g_org").directives)
    kinds = [r["kind"] for r in w.store.list_metric_events()]
    assert "directive_size_warn" in kinds and "directive_size_alert" in kinds
    w.close()
