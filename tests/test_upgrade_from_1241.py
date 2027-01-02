"""A store written by 1.24.1 opens in the current version, and nothing in it is lost.

``tests/fixtures/upgrade_1241/`` holds the store: a text SQL dump, its fleet, its summary
files, and what 1.24.1's own readers said about them (``expected.json``). ``generate.py`` there made
all of it with the published ``strata-mem==1.24.1`` and a scripted judge. Every test loads its own
copy into ``tmp_path``. No network, no key, no live judge.

The tests name no "last" migration, so they keep checking the path from 1.24.1 as new ones arrive.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from strata import migrator, pending, review
from strata.app import rejudge_contribution
from strata.fleet_config import FleetConfig
from strata.forgetting import (
    RestoreHeld,
    RestoreNotAuthority,
    RestoreRefused,
    restore_directive,
    retire_directive,
    sweep_date_lapses,
)
from strata.migrator import run_migrations
from strata.operator import (
    operator_clear_end,
    operator_restore_directive,
    read_operator_layer,
    sweep_operator_date_lapses,
)
from strata.publication import propose_withdraw, read_publication
from strata.record_store import RecordStore, standing_evidence
from strata.summary_store import SummaryStore
from tests.fixtures.upgrade_1241.harness import (
    APPEND,
    MAX_WORDS,
    Store,
    readings,
    session_of,
    verdict,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "upgrade_1241"
EXPECTED: dict[str, Any] = json.loads((FIXTURE / "expected.json").read_text(encoding="utf-8"))
IDS: dict[str, str] = EXPECTED["ids"]
BEFORE: dict[str, Any] = EXPECTED["readings"]
NOW = datetime.fromisoformat(EXPECTED["now"])

MIGRATIONS = Path(migrator.__file__).resolve().parent / "_migrations"
LAST_OF_1241 = "0038"
#: Every migration a 1.24.1 store has not had yet, oldest first.
NEW_FILES = sorted(p.name for p in MIGRATIONS.glob("*.sql") if p.name[:4] > LAST_OF_1241)
#: The six that shipped after 1.24.1 and that this file was written against.
FIRST_SIX = NEW_FILES[:6]

SCOPES = [s["id"] for s in yaml.safe_load((FIXTURE / "fleet_1241.yaml").read_text())["scopes"]]
OPERATOR = {"operator": "operator"}


#: 0046 records one approved retirement as approved by the operator: this directive's row.
_RECORDED = (IDS["ovens_approved_retire"], "scope-session", "operator-approved")


def with_recorded_approval(
    columns: dict[str, list[str]], rows: dict[str, list[tuple]]
) -> dict[str, list[tuple]]:
    """*rows* as an upgrade leaves them: that one cell of that one row changed, nothing else."""
    directive_id, old, new = _RECORDED
    names = columns["retirements"]
    at, by = names.index('"directive_id"'), names.index('"retired_by"')
    hits = [r for r in rows["retirements"] if r[at] == directive_id and r[by] == old]
    assert len(hits) == 1
    changed = (*hits[0][:by], new, *hits[0][by + 1 :])
    return {**rows, "retirements": [changed if r == hits[0] else r for r in rows["retirements"]]}


# -- opening the old store ---------------------------------------------------------------------


def unpack(root: Path, *, automation: str | None = None) -> str:
    """Put the 1.24.1 store in *root* as 1.24.1 left it; returns the database path. *automation*
    is the fleet's level (the fixture's own fleet names none, which means ``auto``)."""
    db = str(root / "strata.db")
    conn = sqlite3.connect(db)
    try:
        conn.executescript((FIXTURE / "store.sql").read_text(encoding="utf-8"))
    finally:
        conn.close()
    shutil.copytree(FIXTURE / "summary_files", root / "summaries")
    fleet = yaml.safe_load((FIXTURE / "fleet_1241.yaml").read_text(encoding="utf-8"))
    if automation is not None:
        fleet["automation"] = automation
    (root / "fleet.yaml").write_text(yaml.safe_dump(fleet, sort_keys=False), encoding="utf-8")
    return db


def open_store(root: Path) -> Store:
    """The stores as ``strata.stores.open_embedded_stores`` wires them, with the scripted judge."""
    rs = RecordStore(str(root / "strata.db"))
    summaries = SummaryStore(str(root / "summaries"))
    summaries.attach_snapshots(rs.snapshot_sink(None))
    summaries.attach_directive_drops(rs.directive_drop_sink())
    fleet = FleetConfig.load(root / "fleet.yaml")
    return Store(root=root, fleet=fleet, rs=rs, summaries=summaries)


@pytest.fixture
def store(tmp_path: Path):  # noqa: ANN201
    """The 1.24.1 store, upgraded and open."""
    run_migrations(unpack(tmp_path))
    opened = open_store(tmp_path)
    yield opened
    opened.rs.close()


@pytest.fixture
def supervised(tmp_path: Path, request: pytest.FixtureRequest):  # noqa: ANN201
    """The same store, whose fleet now has the level in ``request.param`` (default supervised)."""
    run_migrations(unpack(tmp_path, automation=getattr(request, "param", "supervised")))
    opened = open_store(tmp_path)
    yield opened
    opened.rs.close()


@pytest.fixture(scope="module")
def after(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """What the current version reads from the upgraded store, taken once: nothing writes it."""
    root = tmp_path_factory.mktemp("upgraded")
    run_migrations(unpack(root))
    opened = open_store(root)
    try:
        return json.loads(json.dumps(readings(opened, now=NOW)))
    finally:
        opened.rs.close()


def _adds(text: str) -> dict[str, Any]:
    """The verdict on an admitted note: one new context line, every other line untouched."""
    return verdict("accept_as_context", context_ops=[{"op": "add", "text": text}])


def _replaces(old: str, new: str) -> Callable[[str], dict[str, Any]]:
    """The verdict on a correction: *new* in place of the line *old*, named by the id the judge
    was shown for it."""

    def answer(shown: str) -> dict[str, Any]:
        found = re.search(rf"\[(l_\w+)\] {re.escape(old)}", shown)
        assert found, f"the judge was not shown {old!r} with a line id"
        op = {"op": "replace", "line_id": found[1], "text": new}
        return verdict("accept_as_context", context_ops=[op])

    return answer


def _query(db: str, sql: str, *args: object) -> list[tuple]:
    conn = sqlite3.connect(db)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def _applied(db: str) -> list[str]:
    return [name for (name,) in _query(db, "SELECT name FROM _migrations ORDER BY name")]


def _tables(db: str) -> set[str]:
    return {name for (name,) in _query(db, "SELECT name FROM sqlite_master WHERE type = 'table'")}


def _rows(db: str, columns: dict[str, list[str]]) -> dict[str, list[tuple]]:
    """Every row of every table in *columns*, reading just those columns."""
    return {
        table: _query(db, f'SELECT {", ".join(names)} FROM "{table}" ORDER BY rowid')
        for table, names in columns.items()
    }


def _columns(db: str) -> dict[str, list[str]]:
    return {
        table: [f'"{row[1]}"' for row in _query(db, f'PRAGMA table_info("{table}")')]
        for table in _tables(db) - {"_migrations"}
    }


def _files(root: Path) -> dict[str, bytes]:
    kept = [root / "fleet.yaml", *(root / "summaries").rglob("*")]
    return {str(p.relative_to(root)): p.read_bytes() for p in kept if p.is_file()}


# -- the migrations ----------------------------------------------------------------------------


def test_the_fixture_is_a_1241_store_with_something_to_migrate(tmp_path: Path) -> None:
    db = unpack(tmp_path)
    applied = _applied(db)
    assert EXPECTED["engine"] == "1.24.1"
    assert len(applied) == 38 and applied[-1].startswith(LAST_OF_1241)
    assert [name[:4] for name in FIRST_SIX] == ["0039", "0040", "0041", "0042", "0043", "0044"]
    assert _query(db, "PRAGMA foreign_key_check") == []
    assert _query(db, "PRAGMA integrity_check") == [("ok",)]


def test_each_new_migration_applies_once_and_in_order(tmp_path: Path) -> None:
    db = unpack(tmp_path)
    old = _query(db, "SELECT name, applied_at FROM _migrations ORDER BY name")
    assert run_migrations(db) == NEW_FILES
    assert run_migrations(db) == []
    names = _applied(db)
    assert names == sorted(p.name for p in MIGRATIONS.glob("*.sql"))
    assert len(names) == len(set(names))
    # the rows 1.24.1 wrote about its own migrations keep their dates
    assert _query(db, "SELECT name, applied_at FROM _migrations ORDER BY name")[: len(old)] == old
    assert _query(db, "PRAGMA foreign_key_check") == []
    assert _query(db, "PRAGMA integrity_check") == [("ok",)]


def test_every_row_1241_wrote_is_still_there_unchanged(tmp_path: Path) -> None:
    db = unpack(tmp_path)
    columns = _columns(db)
    before = _rows(db, columns)
    assert sum(len(rows) for rows in before.values()) > 500  # the fixture is not empty
    run_migrations(db)
    assert _rows(db, columns) == with_recorded_approval(columns, before)


def test_0039_to_0044_only_add_empty_tables(tmp_path: Path) -> None:
    db = unpack(tmp_path)
    schema = _query(db, "SELECT type, name, sql FROM sqlite_master ORDER BY type, name")
    old_tables = _tables(db)
    upto = tmp_path / "upto_0044"
    upto.mkdir()
    for path in MIGRATIONS.glob("*.sql"):
        if path.name <= FIRST_SIX[-1]:
            shutil.copy(path, upto)
    assert run_migrations(db, migrations_dir=upto) == FIRST_SIX
    now = _query(db, "SELECT type, name, sql FROM sqlite_master ORDER BY type, name")
    assert set(schema) <= set(now)
    added = _tables(db) - old_tables
    assert added == {
        "summary_snapshots",
        "restore_requests",
        "context_lines",
        "directive_drops",
        "context_line_drops",
        "contribution_supersedes",
    }
    assert {t: _query(db, f"SELECT COUNT(*) FROM {t}")[0][0] for t in added} == dict.fromkeys(
        added, 0
    )


def test_migrating_touches_no_file_beside_the_database(tmp_path: Path) -> None:
    db = unpack(tmp_path)
    before = _files(tmp_path)
    run_migrations(db)
    assert _files(tmp_path) == before


# -- records, rules, context, publications: the same readings ------------------------------------


@pytest.mark.parametrize("part", list(BEFORE[SCOPES[0]]))
@pytest.mark.parametrize("scope", SCOPES)
def test_every_scope_reads_as_it_did(after: dict[str, Any], scope: str, part: str) -> None:
    """Records (contributions, verdicts, notes), rules (directives with their end conditions, the
    layers that bind), context, publications, retirements, held and pending items."""
    expected = BEFORE[scope][part]
    if (scope, part) == ("g_ovens", "retirements"):
        directive_id, old, new = _RECORDED
        expected = [
            {**r, "retired_by": new} if (r["directive_id"], r["retired_by"]) == (directive_id, old)
            else r
            for r in expected
        ]  # fmt: skip
        assert sum(a != b for a, b in zip(expected, BEFORE[scope][part], strict=True)) == 1
    assert after[scope][part] == expected


@pytest.mark.parametrize("part", ["outcomes", "operator_evidence"])
def test_old_acted_on_rows_read_as_they_did(after: dict[str, Any], part: str) -> None:
    assert after[part] == BEFORE[part]


def test_the_readings_cover_what_the_store_is_meant_to_hold() -> None:
    """The comparison above is only as good as what 1.24.1 put in: name it."""
    held = {i["id"] for s in SCOPES for i in BEFORE[s]["held"]}
    assert held == {
        IDS[n]
        for n in (
            "held_request", "held_request_to_reject", "held_append", "held_append_to_reject",
            "held_supersede", "held_condense",
        )
    }  # fmt: skip
    kinds = {i["kind"] for s in SCOPES for i in BEFORE[s]["pending"]}
    assert kinds == {"declined", "held_review", "memory_health", "retire_proposal"}
    by_id = {c["id"]: c for s in SCOPES for c in BEFORE[s]["contributions"]}
    for unjudged in ("judge_failed", "never_judged", "waits_for_condense"):
        assert by_id[IDS[unjudged]]["decision"] is None
    ends = {d["id"]: d["end_condition"] for d in BEFORE["g_bakery"]["directives"]}
    assert ends[IDS["until_past"]] and ends[IDS["until_future"]] and ends[IDS["when_open"]]
    assert {r["cause"] for r in BEFORE["g_bakery"]["retirements"]} >= {
        "act", "date_lapse", "condition_judged",
    }  # fmt: skip
    listed = [o for t in BEFORE["outcomes"].values() for o in t["list"]]
    assert {o["event"] for o in listed} == {None, "claim_corrected", "claim_superseded"}
    assert any(o["raised"] for o in listed)


# -- the doors a person or an agent opens the store through ----------------------------------------


def _point_at(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from strata.settings import get_settings  # noqa: PLC0415

    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(root / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", str(root / "strata.db"))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(root / "summaries"))
    get_settings.cache_clear()


@pytest.fixture
def pointed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    """An un-migrated 1.24.1 store that this process's settings name. The lock directory and the
    usage database are process-wide, so they are put back."""
    from strata import judge_usage, locks  # noqa: PLC0415
    from strata.settings import get_settings  # noqa: PLC0415

    lock_dir = locks._lock_dir  # noqa: SLF001
    usage_db = judge_usage.bind_usage_db(None)
    unpack(tmp_path)
    _point_at(tmp_path, monkeypatch)
    yield tmp_path
    judge_usage.unbind_usage_db(usage_db)
    locks._lock_dir = lock_dir  # noqa: SLF001
    get_settings.cache_clear()


def test_the_cli_opens_it(pointed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from strata.__main__ import main  # noqa: PLC0415

    assert main(["summary", "g_bakery"]) in (0, None)
    shown = capsys.readouterr().out
    assert "Flour is stored in sealed bins." in shown
    assert _applied(str(pointed / "strata.db"))[-len(NEW_FILES) :] == NEW_FILES


def test_the_console_opens_it(pointed: Path) -> None:
    from fastapi.testclient import TestClient  # noqa: PLC0415

    from strata.app import create_app  # noqa: PLC0415
    from strata.settings import get_settings  # noqa: PLC0415

    with TestClient(create_app(settings=get_settings())) as http:
        response = http.get("/scopes/g_bakery/summary")
    assert response.status_code == 200, response.text
    assert "Flour is stored in sealed bins." in response.text
    assert _applied(str(pointed / "strata.db"))[-len(NEW_FILES) :] == NEW_FILES


def test_an_agent_session_opens_it_and_reads_its_rules(pointed: Path) -> None:
    from tests.test_mcp_server import _load_mcp_module, _patch_agent_binding  # noqa: PLC0415

    mod = _load_mcp_module(
        str(pointed / "strata.db"), str(pointed / "summaries"), str(pointed / "fleet.yaml")
    )
    scope, skill, session = _patch_agent_binding(mod, scope="g_shop", session_id="s-new")
    mod._init_stores()  # noqa: SLF001
    try:
        with scope, skill, session:
            view = asyncio.run(mod.strata_read_perspective())
    finally:
        mod._record_store.close()  # noqa: SLF001
    text = json.dumps(view)
    for rule in ("company_rule", "op_superseding", "kept", "shop_rule"):
        assert IDS[rule] in text
    assert _applied(str(pointed / "strata.db"))[-len(NEW_FILES) :] == NEW_FILES


# -- pending and held items still work -------------------------------------------------------------


def _held(store: Store, scope: str) -> set[str]:
    return {i.id for i in review.list_held(record_store=store.rs, scope_id=scope, now=NOW).items}


def _pending(store: Store, scope: str) -> dict[str, dict[str, Any]]:
    listed = pending.build_pending(
        store.rs, scope, session_id="s-new", config_path=None, now=NOW, record_shown=False
    )
    return {i["id"]: i for i in (listed or {"items": []})["items"]}


def test_a_pending_notice_is_dismissed_once(store: Store) -> None:
    def dismiss() -> None:
        pending.dismiss_pending(
            store.rs, IDS["notice_open"], "Read it.", agent_scope="g_shop", session_id="s-new",
            config_path=None,
        )  # fmt: skip

    dismiss()
    assert IDS["notice_open"] not in _pending(store, "g_shop")
    assert IDS["notice_declined"] in _pending(store, "g_shop")
    with pytest.raises(pending.PendingRefused, match="already dismissed"):
        dismiss()


def test_a_proposed_retire_is_acted_on(store: Store) -> None:
    (proposal,) = [i for i in _pending(store, "g_shop").values() if i["kind"] == "retire_proposal"]
    assert proposal["about"]["directive_id"] == IDS["shop_rule"]
    retire_directive("g_shop", IDS["shop_rule"], "currency", "The till counts itself.",
                     session_of("g_shop"), **store.kw)  # fmt: skip
    assert IDS["shop_rule"] not in store.directives("g_shop")
    assert proposal["id"] not in _pending(store, "g_shop")


def test_a_held_rule_is_approved(store: Store) -> None:
    assert IDS["held_append"] not in store.directives("g_ovens")
    act = review.approve(IDS["held_append"], **OPERATOR, **store.kw)
    assert act.action == "approve"
    assert (
        store.directives("g_ovens")[IDS["held_append"]].content == "Oven gloves hang by the door."
    )
    assert IDS["held_append"] not in _held(store, "g_ovens")
    assert f"held_{IDS['held_append']}" not in _pending(store, "g_ovens")


def test_a_held_rule_is_rejected(store: Store) -> None:
    rejected = IDS["held_append_to_reject"]
    act = review.reject(rejected, "A name is not a rule.", **OPERATOR, **store.kw)
    assert (act.action, act.reason) == ("reject", "A name is not a rule.")
    assert rejected not in store.directives("g_ovens")
    assert rejected not in _held(store, "g_ovens")


def test_a_held_supersede_replaces_the_old_rule(store: Store) -> None:
    review.approve(IDS["held_supersede"], **OPERATOR, **store.kw)
    rules = store.directives("g_ovens")
    assert IDS["held_supersede"] in rules and IDS["ovens_to_replace"] not in rules


def test_a_held_retire_is_approved(store: Store) -> None:
    review.approve(IDS["held_request"], **OPERATOR, **store.kw)
    assert IDS["ovens_to_retire"] not in store.directives("g_ovens")
    retirement = store.rs.retirement_for_directive(IDS["ovens_to_retire"])
    assert retirement is not None and retirement.notice == "The spare oven was sold."
    assert IDS["held_request"] not in _held(store, "g_ovens")


def test_a_held_retire_is_rejected_and_the_rule_still_binds(store: Store) -> None:
    review.reject(IDS["held_request_to_reject"], "They do not.", **OPERATOR, **store.kw)
    assert IDS["ovens_live"] in store.directives("g_ovens")
    assert IDS["held_request_to_reject"] not in _held(store, "g_ovens")


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("name", ["judge_failed", "never_judged"])
def test_a_contribution_that_never_got_a_verdict_gets_one(store: Store, name: str) -> None:
    text = store.rs.get_contribution(IDS[name]).content
    old = store.context("g_shop")
    store.judge.say(_adds(text))
    outcome = rejudge_contribution(
        IDS[name], scope_manager=store.manager, summary_max_words=MAX_WORDS, **store.kw
    )
    assert outcome.decision == "accept_as_context"
    assert store.context("g_shop") == f"{old}\n{text}"


@pytest.mark.usefixtures("set_aside_off")
def test_a_held_condense_is_approved_and_the_waiting_note_is_judged(store: Store) -> None:
    store.judge.say(_adds("Recipe card 9 is missing."))
    done = review.approve_held_condense(
        IDS["held_condense"], scope_manager=store.manager, **OPERATOR, **store.kw
    )
    assert done.act.action == "approve"
    assert store.context("g_recipes") == "Crusts start slow.\nRecipe card 9 is missing."
    assert store.rs.get_judgment(IDS["waits_for_condense"]).decision == "accept_as_context"
    assert _held(store, "g_recipes") == set()


@pytest.mark.usefixtures("set_aside_off")
def test_a_held_condense_is_rejected_and_the_waiting_note_is_judged(store: Store) -> None:
    old = store.context("g_recipes")
    store.judge.say(_adds("Recipe card 9 is missing."))
    done = review.reject_held_condense(
        IDS["held_condense"], "It loses the cards.", scope_manager=store.manager, **OPERATOR,
        **store.kw,
    )  # fmt: skip
    assert done.act.action == "reject"
    assert store.context("g_recipes") == f"{old}\nRecipe card 9 is missing."
    assert _held(store, "g_recipes") == set()


def test_an_old_publication_is_withdrawn(store: Store) -> None:
    def published() -> set[str]:
        items = read_publication("g_bakery", summaries_dir=store.summaries_dir)
        return {i.id for i in items}

    assert published() == {IDS["pub_rule"], IDS["pub_note"]}
    store.judge.say({"decision": "accept", "reasoning": "Scripted verdict."})
    propose_withdraw("g_bakery", IDS["pub_note"], session_of("g_bakery"),
                     scope_manager=store.manager, **store.kw)  # fmt: skip
    assert published() == {IDS["pub_rule"]}


# -- restore requests ------------------------------------------------------------------------------

WHY = "The old supplier is back."


def _restore(store: Store, name: str) -> Any:  # noqa: ANN401
    return restore_directive(IDS[name], WHY, session_of("g_bakery", "s-new"), **store.kw)


def _requests(store: Store) -> list[tuple[str, str]]:
    return [
        (r.directive_id, r.disposition) for r in store.rs.list_restore_requests(scope_id="g_bakery")
    ]


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("retired", "Rye bread is baked on Mondays."),
        ("retired_correction", "Salt is weighed in spoons."),
    ],
)
def test_at_auto_a_rule_1241_retired_comes_back_at_once(store: Store, name: str, text: str) -> None:
    assert not isinstance(_restore(store, name), RestoreHeld)
    assert store.directives("g_bakery")[IDS[name]].content == text
    assert _requests(store) == []


@pytest.mark.parametrize("supervised", ["supervised", "manual"], indirect=True)
def test_a_restore_of_a_rule_1241_retired_waits_for_the_operator(supervised: Store) -> None:
    held = _restore(supervised, "retired")
    assert isinstance(held, RestoreHeld) and not held.already_waiting
    assert _requests(supervised) == [(IDS["retired"], "held")]
    assert IDS["retired"] not in supervised.directives("g_bakery")
    assert held.request_id in _held(supervised, "g_bakery")
    assert f"held_{held.request_id}" in _pending(supervised, "g_bakery")
    again = _restore(supervised, "retired")
    assert again.already_waiting and again.request_id == held.request_id


def test_a_held_restore_is_approved(supervised: Store) -> None:
    held = _restore(supervised, "retired")
    act = review.approve(held.request_id, **OPERATOR, **supervised.kw)
    assert act.action == "approve"
    assert supervised.directives("g_bakery")[IDS["retired"]].content == (
        "Rye bread is baked on Mondays."
    )
    assert _requests(supervised) == [(IDS["retired"], "approved")]
    assert _held(supervised, "g_bakery") == set()


def test_a_held_restore_is_rejected(supervised: Store) -> None:
    held = _restore(supervised, "retired")
    review.reject(held.request_id, "They are not.", **OPERATOR, **supervised.kw)
    assert IDS["retired"] not in supervised.directives("g_bakery")
    assert _requests(supervised) == [(IDS["retired"], "rejected")]


def test_a_held_restore_lapses_when_the_rule_is_already_back(supervised: Store) -> None:
    held = _restore(supervised, "retired")
    operator_restore_directive("g_bakery", IDS["retired"], WHY, **supervised.kw)
    act = review.approve(held.request_id, **OPERATOR, **supervised.kw)
    assert act.action == "lapse"
    assert _requests(supervised) == [(IDS["retired"], "lapsed")]
    assert IDS["retired"] in supervised.directives("g_bakery")


def test_a_rule_the_operator_retired_is_the_operators_to_restore(store: Store) -> None:
    with pytest.raises(RestoreNotAuthority):
        _restore(store, "retired_by_operator")
    assert IDS["retired_by_operator"] not in store.directives("g_bakery")
    operator_restore_directive("g_bakery", IDS["retired_by_operator"], WHY, **store.kw)
    assert IDS["retired_by_operator"] in store.directives("g_bakery")


def test_a_rule_1241_superseded_is_not_restored(store: Store) -> None:
    with pytest.raises(RestoreRefused, match=IDS["superseding"]):
        _restore(store, "superseded")


def test_a_rule_1241_already_restored_can_be_retired_and_restored_again(store: Store) -> None:
    with pytest.raises(RestoreRefused):
        _restore(store, "restored")  # it is live: there is nothing to restore
    retire_directive("g_bakery", IDS["restored"], "currency", "Paper aprons now.",
                     session_of("g_bakery"), **store.kw)  # fmt: skip
    assert IDS["restored"] not in store.directives("g_bakery")
    _restore(store, "restored")
    assert store.directives("g_bakery")[IDS["restored"]].content == "Aprons are changed at lunch."


# -- rules with an end condition -------------------------------------------------------------------

LAST_DAY = datetime(2026, 12, 5, 23, 59, 59, tzinfo=UTC)
DAY_AFTER = datetime(2026, 12, 6, 0, 0, 0, tzinfo=UTC)


def test_a_date_set_under_1241_still_ends_the_rule_on_its_day(store: Store) -> None:
    assert sweep_date_lapses("g_bakery", now=LAST_DAY, **store.kw) == []
    (lapsed,) = sweep_date_lapses("g_bakery", now=DAY_AFTER, **store.kw)
    assert (lapsed.directive_id, lapsed.cause) == (IDS["until_past"], "date_lapse")
    rules = store.directives("g_bakery")
    assert IDS["until_past"] not in rules
    assert {IDS["until_future"], IDS["when_open"], IDS["kept"]} <= set(rules)
    # 1.25 also records that the rule left the summary, and why
    (drop,) = store.rs.list_directive_drops(scope_id="g_bakery")
    assert (drop.directive_id, drop.path) == (IDS["until_past"], "lapse")
    assert sweep_date_lapses("g_bakery", now=DAY_AFTER, **store.kw) == []


def test_an_operator_date_set_under_1241_still_ends_the_item(store: Store) -> None:
    kw = {"record_store": store.rs, "summaries_dir": store.summaries_dir, "fleet": store.fleet}

    def live() -> set[str]:
        return {i.id for i in read_operator_layer("g_bakery", summaries_dir=store.summaries_dir)}

    assert sweep_operator_date_lapses("g_bakery", now=LAST_DAY, **kw) == []
    assert live() == {IDS["op_until_past"], IDS["op_until_future"]}
    assert len(sweep_operator_date_lapses("g_bakery", now=DAY_AFTER, **kw)) == 1
    assert live() == {IDS["op_until_future"]}


def test_a_condition_set_under_1241_ends_the_rule_when_it_is_met(store: Store) -> None:
    met = store.contribute(
        "g_bakery", "Orders are written on the tablet.",
        verdict("accept_as_directive", APPEND,
                {"op": "retire", "id": IDS["when_open"],
                 "changed_circumstance": "the delivery note of the tablet is signed"}),
        kind="directive", fulfils=IDS["when_open"],
    )  # fmt: skip
    rules = store.directives("g_bakery")
    assert met in rules and IDS["when_open"] not in rules
    retirement = store.rs.retirement_for_directive(IDS["when_open"])
    assert retirement is not None and retirement.cause == "condition_judged"
    assert retirement.evidence_contribution_id == met


def test_a_condition_set_under_1241_does_not_end_without_a_note_that_says_so(store: Store) -> None:
    store.contribute(
        "g_bakery", "Pens are kept beside the phone.",
        verdict("accept_as_directive", APPEND,
                {"op": "retire", "id": IDS["when_open"], "changed_circumstance": "a guess"}),
        kind="directive",
    )  # fmt: skip
    assert IDS["when_open"] in store.directives("g_bakery")


@pytest.mark.parametrize("name", ["until_future", "until_past", "when_open"])
def test_the_operator_clears_an_end_condition_set_under_1241(store: Store, name: str) -> None:
    operator_clear_end("g_bakery", IDS[name], **store.kw)
    rule = store.directives("g_bakery")[IDS[name]]
    assert rule.end_condition is None and rule.set_by is None
    sweep_date_lapses("g_bakery", now=DAY_AFTER.replace(year=3999), **store.kw)
    assert IDS[name] in store.directives("g_bakery")


# -- outcomes: old acted_on rows -------------------------------------------------------------------


def _report(store: Store, target: str, how: str, *more: dict[str, Any]) -> str:
    """A new outcome about an item from before the upgrade."""
    return store.contribute(
        "g_shop", "Checked it again this morning, with the numbers.", verdict(how), *more,
        acted_on=target, session="s-new",
    )  # fmt: skip


def test_a_new_outcome_joins_the_old_ones_on_an_old_claim(store: Store) -> None:
    target = IDS["claim_held"]
    new = _report(store, target, "held")
    listed = [o.id for o in store.rs.list_outcomes(acted_on=target)]
    assert listed == [IDS["outcome_held"], IDS["outcome_declined"], new]
    evidence = standing_evidence(store.rs, store.fleet, target, summary_store=store.summaries)
    # the declined report never counts, before or after
    assert {e.contribution_id for e in evidence} == {IDS["outcome_held"], new}


def test_a_new_failure_on_an_old_rule_is_raised_to_its_owner(store: Store) -> None:
    new = _report(store, IDS["kept"], "failed", verdict("decline"))
    raised = store.rs.get_raised_contribution(new)
    assert raised is not None and raised.scope_id == "g_bakery"
    old = store.rs.get_raised_contribution(IDS["outcome_directive_failed"])
    assert old is not None and old.id != raised.id
    assert IDS["kept"] in store.directives("g_bakery")  # a report never removes a rule


def test_a_new_failure_on_an_operator_item_joins_the_old_evidence(store: Store) -> None:
    new = _report(store, IDS["op_superseding"], "failed")
    evidence = store.rs.list_operator_evidence()
    assert [e.raised_from for e in evidence] == [IDS["outcome_operator_failed"], new]
    assert {e.operator_item_id for e in evidence} == {IDS["op_superseding"]}


@pytest.mark.usefixtures("set_aside_off")
def test_a_correction_of_an_old_claim_marks_its_old_outcomes(store: Store) -> None:
    """Superseding an old claim after the upgrade is seen by the outcome 1.24.1 recorded."""
    target = IDS["claim_held"]
    old, new = (f"The flour supplier delivers on {day}." for day in ("Wednesdays", "Fridays"))
    store.contribute("g_bakery", new, _replaces(old, new), supersedes=target)
    assert store.context("g_bakery").splitlines()[0] == new
    (evidence,) = standing_evidence(store.rs, store.fleet, target, summary_store=store.summaries)
    assert evidence.contribution_id == IDS["outcome_held"] and evidence.target_replaced


# -- the first write after the upgrade -------------------------------------------------------------


@pytest.mark.usefixtures("set_aside_off")
def test_the_first_write_keeps_the_old_context_and_says_where_it_came_from(store: Store) -> None:
    """The new tables start empty and fill from the old files: a line whose sources 1.24.1 stored
    keeps them, any other says ``unknown``, never a guess."""
    for scope in ("g_recipes", "g_bakery"):
        assert store.rs.current_context_lines(scope) == []
    old = {scope: store.context(scope).splitlines() for scope in ("g_recipes", "g_bakery")}
    versions = {scope: store.summaries.read(scope).version for scope in old}
    clock = "The clock above the bench is slow."
    for scope in old:
        store.contribute(scope, clock, _adds(clock))
        summary = store.summaries.read(scope)
        assert summary.version > versions[scope]
        assert summary.context.splitlines() == [*old[scope], clock]
        assert store.rs.get_summary_snapshot(scope, summary.version) is not None
    lines = {
        scope: {line.text: line.rests_on for line in store.rs.current_context_lines(scope)}
        for scope in old
    }
    for n, text in enumerate(old["g_recipes"][:4]):
        assert lines["g_recipes"][text] == [IDS[f"recipe_{n}"]]
    for scope in old:
        known = {c.id for c in store.rs.list_contributions(scope_id=scope)} | {"unknown"}
        for text in old[scope]:
            assert lines[scope][text] and set(lines[scope][text]) <= known, text


def test_a_new_rule_supersedes_two_old_ones(store: Store) -> None:
    pair = [IDS["kept"], IDS["superseding"]]
    new = store.contribute(
        "g_bakery", "Flour bins and trays are both washed and sealed after every batch.",
        verdict("accept_as_directive", APPEND, *({"op": "supersede", "id": i} for i in pair)),
        kind="directive", supersedes=",".join(pair),
    )  # fmt: skip
    rules = store.directives("g_bakery")
    assert new in rules and not set(pair) & set(rules)
    assert store.rs.get_contribution(new).supersedes == ",".join(pair)
    # a row written by 1.24.1 still names its one
    assert store.rs.get_contribution(IDS["superseding"]).supersedes == IDS["superseded"]


# -- a migration that fails midway -----------------------------------------------------------------


def _copy_of_migrations(into: Path, *, before: str | None = None) -> Path:
    """The real migration files in a new directory; with *before*, only those older than it."""
    into.mkdir()
    for path in MIGRATIONS.glob("*.sql"):
        if before is None or path.name < before:
            shutil.copy(path, into)
    return into


def _schema(db: str) -> list[tuple]:
    return _query(db, "SELECT type, name, sql FROM sqlite_master ORDER BY type, name")


@pytest.mark.parametrize("broken", NEW_FILES)
def test_a_failed_migration_loses_nothing_and_the_next_try_finishes(
    tmp_path: Path, broken: str
) -> None:
    db = unpack(tmp_path)
    columns, files = _columns(db), _files(tmp_path)
    rows = _rows(db, columns)
    done = NEW_FILES[: NEW_FILES.index(broken)]
    # what the store must look like when it stops there: the same store with only the older files
    (tmp_path / "control").mkdir()
    control = unpack(tmp_path / "control")
    older = _copy_of_migrations(tmp_path / "older", before=broken)
    assert run_migrations(control, migrations_dir=older) == done

    copy = _copy_of_migrations(tmp_path / "copy")
    # every statement of the file runs, and then one fails: the most there is to roll back
    with (copy / broken).open("a", encoding="utf-8") as sql:
        sql.write("\nINSERT INTO no_such_table VALUES (1);\n")
    for _ in range(2):  # a second try with the file still broken changes nothing either
        with pytest.raises(sqlite3.OperationalError, match="no_such_table"):
            run_migrations(db, migrations_dir=copy)
        assert _applied(db) == _applied(control)
        assert _schema(db) == _schema(control)
        assert _rows(db, columns) == _rows(control, columns)

    assert run_migrations(db) == NEW_FILES[len(done) :]
    assert _rows(db, columns) == with_recorded_approval(columns, rows)
    assert _files(tmp_path) == files
    assert _query(db, "PRAGMA integrity_check") == [("ok",)]


#: Runs the migrations and dies, with no cleanup, at the first statement that names argv[2].
_KILLED_MIDWAY = """
import os, sqlite3, sys
from strata.migrator import run_migrations

class Dying(sqlite3.Connection):
    def execute(self, sql, *args):
        done = super().execute(sql, *args)
        if sys.argv[2] in sql:
            os._exit(9)
        return done

connect = sqlite3.connect
sqlite3.connect = lambda path: connect(path, factory=Dying)
run_migrations(sys.argv[1])
"""


def test_a_process_killed_midway_leaves_a_store_the_next_one_finishes(tmp_path: Path) -> None:
    db = unpack(tmp_path)
    columns = _columns(db)
    rows = _rows(db, columns)
    dies_in = next(n for n in NEW_FILES if n.startswith("0041"))
    script = tmp_path / "killed_midway.py"
    script.write_text(_KILLED_MIDWAY, encoding="utf-8")
    run = subprocess.run(  # noqa: S603
        [sys.executable, str(script), db, "CREATE TABLE context_lines"],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert run.returncode == 9, run.stderr
    # its CREATE TABLE had run but was not committed: neither the table nor the row is there
    assert _applied(db)[-1] == NEW_FILES[NEW_FILES.index(dies_in) - 1]
    assert "context_lines" not in _tables(db)
    assert run_migrations(db) == NEW_FILES[NEW_FILES.index(dies_in) :]
    assert _rows(db, columns) == with_recorded_approval(columns, rows)


def _another_process_migrates_first(db: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The next ``run_migrations`` loses a race: right after it has read which migrations are
    applied, a second one does the whole upgrade."""
    read = migrator._applied_migration_names  # noqa: SLF001

    def read_then_lose(conn: sqlite3.Connection) -> set[str]:
        seen = read(conn)
        monkeypatch.setattr(migrator, "_applied_migration_names", read)
        assert run_migrations(db) == NEW_FILES
        return seen

    monkeypatch.setattr(migrator, "_applied_migration_names", read_then_lose)


def test_two_processes_open_the_old_store_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = unpack(tmp_path)
    _another_process_migrates_first(db, monkeypatch)
    assert run_migrations(db) == []


def test_the_process_that_lost_that_race_opens_the_store_on_its_next_try(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = unpack(tmp_path)
    columns = _columns(db)
    rows = _rows(db, columns)
    _another_process_migrates_first(db, monkeypatch)
    with contextlib.suppress(sqlite3.OperationalError):  # the defect above
        run_migrations(db)
    assert run_migrations(db) == []
    assert _applied(db)[-len(NEW_FILES) :] == NEW_FILES
    assert _rows(db, columns) == with_recorded_approval(columns, rows)
