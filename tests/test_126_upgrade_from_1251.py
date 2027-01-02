"""A project written by 1.25.1 opens in the current version, and nothing in it is lost.

``tests/fixtures/upgrade_1251/`` holds the project: a text SQL dump, its fleet, its config, its
summary files, and the perspective 1.25.1 gave each scope (``expected.json``). ``generate.py`` there
made all of it with the published ``strata-mem==1.25.1`` and a scripted judge. Every test loads its
own copy into ``tmp_path``. No key, no live judge.

The last tests go the other way: the published 1.25.1 opens a project the current version has
upgraded. They install it from PyPI into a venv of their own (about 10 seconds) and are skipped
when PyPI can't be reached. They pin what happens today; they don't say it is supported.

The tests name no "last" migration, so they keep checking the path from 1.25.1 as new ones arrive.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.request
import venv
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from strata.__main__ import main
from strata.app import create_app
from strata.console_guard import protect_console
from strata.migrator import run_migrations
from strata.settings import get_settings
from strata.stores import EmbeddedStores, open_embedded_stores
from tests.test_126_served_smoke import _get_paths

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "upgrade_1251"
EXPECTED: dict[str, Any] = json.loads((FIXTURE / "expected.json").read_text(encoding="utf-8"))
IDS: dict[str, str] = EXPECTED["ids"]
SCOPES = [s["id"] for s in yaml.safe_load((FIXTURE / "fleet_1251.yaml").read_text())["scopes"]]


# -- opening the old project ---------------------------------------------------------------------


def unpack(root: Path) -> Path:
    """Put the 1.25.1 project in *root* as 1.25.1 left it; returns its ``.strata``."""
    folder = root / ".strata"
    folder.mkdir()
    conn = sqlite3.connect(folder / "strata.db")
    try:
        conn.executescript((FIXTURE / "store.sql").read_text(encoding="utf-8"))
    finally:
        conn.close()
    shutil.copytree(FIXTURE / "summary_files", folder / "summaries")
    shutil.copyfile(FIXTURE / "fleet_1251.yaml", folder / "fleet.yaml")
    shutil.copyfile(FIXTURE / "config_1251.toml", folder / "config.toml")
    return folder


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """``.strata`` of an un-migrated 1.25.1 project, which is the current directory: the engine
    finds it by its config file, as a person's does. The lock directory and the usage database are
    process-wide, so they are put back."""
    from strata import judge_usage, locks  # noqa: PLC0415

    for name in ("STRATA_DB_PATH", "STRATA_SUMMARIES_DIR", "STRATA_FLEET_CONFIG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    lock_dir = locks._lock_dir  # noqa: SLF001
    usage_db = judge_usage.bind_usage_db(None)
    yield unpack(tmp_path)
    judge_usage.unbind_usage_db(usage_db)
    locks._lock_dir = lock_dir  # noqa: SLF001
    get_settings.cache_clear()


@pytest.fixture
def upgraded(folder: Path) -> Path:
    """The same project after the current engine has opened it once."""
    open_embedded_stores().close()
    return folder


def _query(folder: Path, sql: str) -> list[tuple]:
    conn = sqlite3.connect(folder / "strata.db")
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def _columns(folder: Path) -> dict[str, list[str]]:
    tables = _query(folder, "SELECT name FROM sqlite_master WHERE type = 'table'")
    return {
        table: [f'"{row[1]}"' for row in _query(folder, f'PRAGMA table_info("{table}")')]
        for (table,) in tables
    }


def _rows(folder: Path, columns: dict[str, list[str]]) -> dict[str, list[tuple]]:
    """Every row of every table in *columns*, reading just those columns."""
    return {
        table: _query(folder, f'SELECT {", ".join(names)} FROM "{table}" ORDER BY rowid')
        for table, names in columns.items()
    }


def _dump(folder: Path) -> list[str]:
    conn = sqlite3.connect(folder / "strata.db")
    try:
        return list(conn.iterdump())
    finally:
        conn.close()


def _files(folder: Path) -> dict[str, bytes]:
    """The files a person or an agent reads: summaries, fleet and config."""
    kept = [folder / "fleet.yaml", folder / "config.toml", *(folder / "summaries").rglob("*")]
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in kept if p.is_file()}


def _engine(python: str | Path, folder: Path, *args: str) -> dict[str, Any]:
    """``fixtures/upgrade_1251/engine.py`` with *python*, in the project that holds *folder*."""
    run = subprocess.run(  # noqa: S603
        [str(python), str(FIXTURE / "engine.py"), *args],
        cwd=folder.parent, capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout.splitlines()[-1])


# -- the fixture ---------------------------------------------------------------------------------


def test_the_fixture_is_the_one_1251_wrote() -> None:
    sums = json.loads((FIXTURE / "manifest.json").read_text(encoding="utf-8"))
    beside = {"generate.py", "engine.py", "manifest.json"}
    files = {
        p.relative_to(FIXTURE).as_posix(): p
        for p in FIXTURE.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }
    assert set(sums) == set(files) - beside
    assert {n: hashlib.sha256(files[n].read_bytes()).hexdigest() for n in sums} == sums
    assert sum(p.stat().st_size for p in files.values()) < 1_000_000


def test_the_store_holds_what_the_upgrade_is_checked_on(folder: Path) -> None:
    """The comparisons below are only as good as what 1.25.1 put in: name it."""

    def has(table: str, name: str, more: str = "") -> bool:
        return bool(_query(folder, f"SELECT 1 FROM {table} WHERE id = '{IDS[name]}' {more}"))

    decisions = dict(_query(folder, "SELECT contribution_id, decision FROM judgments"))
    assert decisions[IDS["garden_note"]] == "accept_as_context"
    assert decisions[IDS["garden_rule"]] == "accept_as_directive"
    assert decisions[IDS["declined"]] == "decline"
    assert has("contributions", "superseding", f"AND supersedes = '{IDS['superseded']}'")
    assert _query(folder, "SELECT directive_id FROM retirements") == [(IDS["retired"],)]
    assert has("operator_acts", "operator_rule")
    assert has("held_condenses", "held_condense", "AND disposition = 'held'")
    assert _query(folder, "SELECT withdraws FROM publication_acts WHERE act = 'withdraw'") == [
        (IDS["withdrawn"],)
    ]
    for report in ("pass_report", "operator_report"):
        assert has("review_reports", report, "AND state = 'open'")
    assert has("retirement_candidates", "operator_candidate", "AND state = 'open'")
    assert run_migrations(str(folder / "strata.db")), "there is nothing to migrate"


# -- 1.25.1 to the current version ---------------------------------------------------------------


def test_every_row_1251_wrote_is_still_there_unchanged(folder: Path) -> None:
    columns = _columns(folder)
    before = _rows(folder, columns)
    assert sum(len(rows) for rows in before.values()) > 300  # the fixture is not empty
    open_embedded_stores().close()
    now = _columns(folder)
    assert set(columns) <= set(now)
    assert {t: sorted(set(names) - set(now[t])) for t, names in columns.items()} == {
        t: [] for t in columns
    }
    after = _rows(folder, columns)
    # _migrations gains the new ones; every other table keeps exactly the rows it had
    added = after["_migrations"][len(before["_migrations"]) :]
    assert added and after == {**before, "_migrations": [*before["_migrations"], *added]}
    assert _query(folder, "PRAGMA foreign_key_check") == []
    assert _query(folder, "PRAGMA integrity_check") == [("ok",)]


def test_summaries_fleet_and_config_are_byte_identical(folder: Path) -> None:
    before = _files(folder)
    assert len(before) == 2 + len(list((FIXTURE / "summary_files").rglob("*.md")))
    open_embedded_stores().close()
    assert _files(folder) == before


def test_opening_it_a_second_time_changes_nothing(upgraded: Path) -> None:
    dump, files = _dump(upgraded), _files(upgraded)
    open_embedded_stores().close()
    assert _dump(upgraded) == dump
    assert _files(upgraded) == files


def test_each_scope_reads_the_directives_and_context_it_read_in_1251(upgraded: Path) -> None:
    now = _engine(sys.executable, upgraded, "read", *SCOPES)
    assert {scope: _memory(now[scope]["layers"]) for scope in SCOPES} == {
        scope: _memory(EXPECTED["perspectives"][scope]) for scope in SCOPES
    }


def _memory(layers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The memory in a perspective's layers, in order: directives, context, publications."""
    kept = []
    for layer in layers:
        body = layer.get("summary") or layer.get("operator_memory") or layer
        kept.append(
            {
                **{k: layer[k] for k in ("scope_id", "relation", "binding")},
                "directives": body.get("directives"),
                "context": body.get("context"),
                "published": layer.get("publication", {}).get("items"),
            }
        )
    return kept


def test_the_stored_perspectives_hold_every_kind_of_memory() -> None:
    layers = _memory(EXPECTED["perspectives"]["g_roses"])
    by = {(m["relation"], m["scope_id"]): m for m in layers}
    assert [d["id"] for d in by["operator", "g_garden"]["directives"]] == [IDS["operator_rule"]]
    assert [d["id"] for d in by["ancestor", "g_garden"]["directives"]] == [
        IDS["garden_rule"], IDS["superseding"],
    ]  # fmt: skip
    assert [i["id"] for i in by["peer_reference", "g_seeds"]["published"]] == [IDS["published"]]
    assert "climbing roses" in by["self", "g_roses"]["context"]


def test_doctor_finds_nothing_wrong(
    upgraded: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The fixture is the store alone, so ``strata register`` first writes the project's harness
    files (``.mcp.json``, hooks, skills), which doctor also checks."""
    (upgraded.parent / ".git").mkdir()  # register wants a project's root
    before = {**_files(upgraded), "config.toml": None}
    assert main(["register", "--harness", "claude-code"]) in (0, None)
    assert {**_files(upgraded), "config.toml": None} == before  # it records the install there
    monkeypatch.setenv("STRATA_AGENT_SCOPE", "g_roses")
    monkeypatch.setenv("STRATA_AGENT_SKILL", "strata-worker")
    monkeypatch.setenv("STRATA_AGENT_SESSION_ID", "s-doctor")
    capsys.readouterr()
    code = main(["doctor"])
    shown = capsys.readouterr().out
    assert [line for line in shown.splitlines() if line.lstrip().startswith("✗")] == []
    assert code == 0, shown
    assert "reachable and migrated" in shown


def test_attention_lists_what_waited_in_1251(
    upgraded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The held condensation, the review report and the retirement candidate.

    ``attention`` lists a report only when it is about one of the operator's own directives; the
    pass's report about a scope's directive waits in that scope's perspective instead."""
    assert main(["attention", "--json"]) == 0
    items = json.loads(capsys.readouterr().out)["items"]
    listed = {(i["kind"], i["scope_id"], item_id) for i in items for item_id in i["ids"]}
    assert ("held", "g_seeds", IDS["held_condense"]) in listed
    assert ("review_report", "g_garden", IDS["operator_rule"]) in listed
    assert ("operator_candidate", "g_garden", IDS["operator_candidate"]) in listed
    commands = [action["cli"] for i in items for action in i["actions"]]
    assert any(IDS["operator_report"] in command for command in commands)
    garden = _engine(sys.executable, upgraded, "read", "g_garden")["g_garden"]
    assert IDS["garden_rule"] in json.dumps(garden["review_reports"])


def test_every_console_read_answers(folder: Path) -> None:
    """As ``strata start`` serves it: ``protect_console(create_app())``, no settings passed. The
    route list is the served smoke test's, once for each scope of the project."""
    inner = create_app()
    paths = sorted({path for scope in SCOPES for path in _get_paths(inner.routes, scope)})
    assert "/scopes" in paths and all(f"/scopes/{scope}/summary" in paths for scope in SCOPES)
    app = protect_console(create_app())
    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as http:
        answers = {path: http.get(path) for path in paths}
    assert {p: a.text[:200] for p, a in answers.items() if a.status_code >= 500} == {}
    # and it is this project that was served
    assert "The climbing roses" in answers["/scopes/g_roses/summary"].text


def _recorded(opened: EmbeddedStores, scope: str, note: str, text: str) -> None:
    """*note* is in the record, admitted, and its text is in the summary's context."""
    stored = opened.record_store.get_contribution(note)
    assert (stored.scope_id, stored.content) == (scope, text)
    assert opened.record_store.get_judgment(note).decision == "accept_as_context"
    assert text in opened.summary_store.read(scope).context.splitlines()


@pytest.mark.usefixtures("set_aside_off_child")
def test_a_new_note_is_recorded_and_lands_in_the_summary(upgraded: Path) -> None:
    text = "The arch by the gate was rebuilt in stone."
    done = _engine(sys.executable, upgraded, "write", "g_roses", text)
    with open_embedded_stores() as opened:
        _recorded(opened, "g_roses", done["id"], text)
        # the old line stands beside it
        _recorded(opened, "g_roses", IDS["roses_note"],
                  "The climbing roses flower ten days later than the shrubs.")  # fmt: skip


# -- back to 1.25.1: today's behaviour, not a promise ----------------------------------------------

#: What pip prints when the network, not the package, is the problem.
_NO_NETWORK = ("ConnectionError", "NewConnectionError", "ProxyError", "Timeout", "timed out")


def _skip_without_pypi() -> None:
    for url in ("https://pypi.org/simple/strata-mem/", "https://files.pythonhosted.org/"):
        try:
            urllib.request.urlopen(url, timeout=10).close()  # noqa: S310
        except urllib.error.HTTPError as answer:  # the host answered
            if answer.code >= 500:
                pytest.skip(f"PyPI can't be reached, so 1.25.1 can't be installed: {url} {answer}")
        except OSError as exc:
            pytest.skip(f"PyPI can't be reached, so 1.25.1 can't be installed: {url} {exc}")


@pytest.fixture(scope="module")
def python_1251(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The interpreter of a venv that holds the published 1.25.1."""
    _skip_without_pypi()
    home = tmp_path_factory.mktemp("v1251")
    venv.create(home, with_pip=True)
    python = home / ("Scripts" if sys.platform == "win32" else "bin") / "python"
    run = subprocess.run(  # noqa: S603
        [str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
         "strata-mem==1.25.1"],
        capture_output=True, text=True, timeout=300, check=False,
    )  # fmt: skip
    if run.returncode != 0 and any(sign in run.stderr for sign in _NO_NETWORK):
        pytest.skip(f"PyPI stopped answering while 1.25.1 was installed: {run.stderr[-300:]}")
    assert run.returncode == 0, run.stderr
    return python


def test_1251_still_reads_an_upgraded_project(python_1251: Path, upgraded: Path) -> None:
    """It doesn't refuse: it ignores the migrations it doesn't know, and reads what it read."""
    applied = _query(upgraded, "SELECT name FROM _migrations ORDER BY name")
    now = _engine(python_1251, upgraded, "read", *SCOPES)
    assert {scope: now[scope]["layers"] for scope in SCOPES} == EXPECTED["perspectives"]
    assert _query(upgraded, "SELECT name FROM _migrations ORDER BY name") == applied


@pytest.mark.usefixtures("set_aside_off_child")
def test_1251_still_writes_and_the_current_version_reads_the_note(
    python_1251: Path, upgraded: Path
) -> None:
    text = "The arch by the gate was painted white."
    done = _engine(python_1251, upgraded, "write", "g_roses", text)
    assert done["decision"] == "accept_as_context"
    with open_embedded_stores() as opened:
        _recorded(opened, "g_roses", done["id"], text)
    with TestClient(create_app()) as http:
        now = http.get("/scopes/g_roses/perspective").json()
    (own,) = [layer for layer in now["layers"] if layer["relation"] == "self"]
    assert text in own["summary"]["context"]
    assert _query(upgraded, "PRAGMA integrity_check") == [("ok",)]
