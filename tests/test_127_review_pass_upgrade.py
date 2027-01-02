"""#319: migration 0053 over a store that 1.26.0 wrote, with passes, reports and acts in it.

``tests/fixtures/review_pass_1260/generate.py`` made the store with 1.26.0's own code and a
scripted judge. The last test opens it from several processes at once, as
``test_1251_migration_lock`` does for older stores. No key, no live judge."""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import strata
from strata.app import create_app
from strata.console_guard import protect_console
from strata.migrator import run_migrations
from strata.settings import get_settings
from tests.test_1251_migration_lock import _PROCESS
from tests.test_upgrade_from_1241 import _applied, _columns, _rows

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "review_pass_1260"
IDS: dict[str, str] = json.loads((FIXTURE / "ids.json").read_text(encoding="utf-8"))
NEW = "0053_review_pass_record.sql"


def _unpack(root: Path) -> str:
    """The 1.26.0 project in *root*, not yet migrated; returns the database path."""
    folder = root / ".strata"
    folder.mkdir()
    db = str(folder / "strata.db")
    conn = sqlite3.connect(db)
    try:
        conn.executescript((FIXTURE / "store.sql").read_text(encoding="utf-8"))
    finally:
        conn.close()
    shutil.copytree(FIXTURE / "summary_files", folder / "summaries")
    shutil.copyfile(FIXTURE / "fleet_1260.yaml", folder / "fleet.yaml")
    (folder / "config.toml").write_text(
        'db = ".strata/strata.db"\nfleet_yaml = ".strata/fleet.yaml"\n'
        'summaries_dir = ".strata/summaries"\n',
        encoding="utf-8",
    )
    return db


@pytest.fixture
def old(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    for name in ("STRATA_DB_PATH", "STRATA_SUMMARIES_DIR", "STRATA_FLEET_CONFIG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    yield _unpack(tmp_path)
    get_settings.cache_clear()


def test_0053_keeps_every_row_126_wrote(old: str) -> None:
    columns = _columns(old)
    # Opening the store moves engine_versions.last_seen_at to today, so that one column is
    # checked apart: the same or later. Every other column and table is compared whole.
    columns["engine_versions"] = [c for c in columns["engine_versions"] if c != '"last_seen_at"']
    seen = {"engine_versions": ['"version"', '"last_seen_at"']}
    seen_before = dict(_rows(old, seen)["engine_versions"])
    rows = _rows(old, columns)
    assert _applied(old)[-1] == "0052_skill_edits.sql"

    applied = run_migrations(old)

    assert applied[0] == NEW and run_migrations(old) == []
    after = _rows(old, columns)
    # Opening the store registers the running engine: that one row is new, all others stay.
    at = columns["engine_versions"].index('"version"')
    current = [r for r in after["engine_versions"] if r[at] == strata.__version__]
    assert len(current) == 1 and strata.__version__ not in seen_before
    after["engine_versions"] = [r for r in after["engine_versions"] if r not in current]
    assert {t: r for t, r in after.items() if t != "_migrations"} == {
        t: r for t, r in rows.items() if t != "_migrations"
    }
    seen_after = dict(_rows(old, seen)["engine_versions"])
    seen_after.pop(strata.__version__)
    assert seen_after.keys() == seen_before.keys()
    assert all(seen_after[v] >= seen_before[v] for v in seen_before)


def test_126_passes_and_reports_read_as_not_recorded(old: str) -> None:
    with TestClient(protect_console(create_app()), base_url="http://127.0.0.1:8000") as http:
        capped, full = http.get("/review-pass/passes").json()["passes"]
        found = http.get("/review-pass/findings", params={"pass": IDS["full_pass"]}).json()

    assert [full["id"], capped["id"]] == [IDS["full_pass"], IDS["capped_pass"]]
    for shown in (full, capped):
        for field in ("no_judge", "stopped_early", "tokens"):
            assert (shown[field], shown[f"{field}_note"]) == (None, "not recorded"), field
        assert {(s["skip_reason"], s["skip_reason_note"]) for s in shown["scopes"]} == {
            (None, "not recorded")
        }
    # what 1.26.0 did record is still shown
    assert capped["coverage"] == {"covered": 1, "total": 2}
    assert [s["skipped"] for s in capped["scopes"]] == [False, True]
    by_id = {f["id"]: f for f in found["findings"]}
    untouched = by_id[IDS["report_open"]]
    assert (untouched["state"], untouched["acted_on"], untouched["acted_on_note"]) == (
        "open", None, "not recorded",
    )  # fmt: skip
    retired = by_id[IDS["report_retired"]]
    assert (retired["state"], retired["acted_on"]["kind"]) == ("acted", "retire")
    dismissed = by_id[IDS["report_dismissed"]]
    assert (dismissed["state"], dismissed["acted_on"]["kind"]) == ("dismissed", "dismiss")


def test_four_processes_open_one_126_store_at_once(tmp_path: Path) -> None:
    for n in range(4):
        root = tmp_path / str(n)
        root.mkdir()
        db = _unpack(root)
        ready = [root / f"ready{i}" for i in range(4)]
        go = root / "go"
        running = [
            subprocess.Popen(  # noqa: S603
                [sys.executable, "-c", _PROCESS, db, str(go), str(flag)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for flag in ready
        ]
        while not all(flag.exists() for flag in ready):
            assert all(p.poll() is None for p in running), "a process died before the start"
        go.write_text("")
        done = [(p, *p.communicate(timeout=60)) for p in running]
        assert [p.returncode for p, _out, _err in done] == [0] * 4, [e[-300:] for *_, e in done]
        applied = [name for _p, out, _e in done for name in out.strip().split(",") if name]
        assert applied.count(NEW) == 1 and len(applied) == len(set(applied))
        assert _applied(db).count(NEW) == 1
