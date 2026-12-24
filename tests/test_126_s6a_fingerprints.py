"""S6a (#268): a finding the operator dismissed is not raised again until a text it is about
changes, and a store from before 1.26 keeps its reports."""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from strata import alerts, attention, digest, migrator, review_pass
from strata.fingerprints import ItemTexts, fingerprint
from strata.migrator import run_migrations
from strata.operator import operator_publish
from strata.record_store import RecordStore
from tests.v124_s7_support import FakeJudge, World, put_rules, rule, seed_siblings

DEPLOYS = "Deploy only on weekdays."


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    monkeypatch.chdir(tmp_path)
    world = World(tmp_path)
    yield world
    world.close()


def _texts(w: World) -> ItemTexts:
    return ItemTexts(record_store=w.store, summary_store=w.summaries, fleet=w.fleet)


def _pass(w: World, reason: str, ids: list[str], scope: str = "g_web", **kwargs: Any) -> dict:
    judge = FakeJudge({scope: [{"kind": "stale_directive", "item_ids": ids, "reason": reason}]})
    report = review_pass.run(w.store, w.fleet, w.summaries, judge=judge, scopes=[scope], **kwargs)
    assert report["error"] is None and judge.calls
    return report


def _reports(w: World, recipient: str = "operator") -> list[sqlite3.Row]:
    return w.store._conn.execute(
        "SELECT id, state, fingerprint FROM review_reports WHERE recipient_scope = ? "
        "ORDER BY rowid",
        (recipient,),
    ).fetchall()


def _dismiss(w: World, report_id: str) -> None:
    assert review_pass.dismiss_report(w.store, report_id, reason="fine", texts=_texts(w))


# -- the fingerprint -----------------------------------------------------------------------------


def test_what_a_fingerprint_depends_on() -> None:
    base = fingerprint("stale_directive", {"c_a": "One rule.", "c_b": "Two rules."})
    assert base == fingerprint("stale_directive", {"c_b": " Two\n rules. ", "c_a": "One rule."})
    assert base != fingerprint("contradiction", {"c_a": "One rule.", "c_b": "Two rules."})
    assert base != fingerprint("stale_directive", {"c_a": "One rule.", "c_b": "Three rules."})
    assert base != fingerprint("stale_directive", {"c_a": "One rule.", "c_c": "Two rules."})


# -- what a pass files ---------------------------------------------------------------------------


def test_a_dismissed_finding_in_other_words_is_suppressed(w: World) -> None:
    put_rules(w, "g_web", [rule("r_web", DEPLOYS, "g_web")])
    first = _pass(w, "The team now deploys daily.", ["r_web"])
    assert len(first["findings"]) == 1 and first["suppressed"] == 0
    (filed,) = _reports(w)
    _dismiss(w, filed["id"])
    alerts.close_alert(w.store, None, alerts.REVIEW_FINDINGS)

    again = _pass(w, "Looks out of date to me.", ["r_web"])
    assert again["findings"] == [] and again["suppressed"] == 1
    old, new = _reports(w)
    assert (old["state"], new["state"]) == ("dismissed", "suppressed")
    assert old["fingerprint"] == new["fingerprint"]
    assert alerts.list_alerts(w.store) == []
    status = review_pass.status(w.store)
    assert status["suppressed"] == 1 and status["last_pass"]["suppressed"] == 1


def test_a_changed_text_lets_the_finding_through(w: World) -> None:
    put_rules(w, "g_web", [rule("r_web", DEPLOYS, "g_web")])
    _pass(w, "Out of date.", ["r_web"])
    _dismiss(w, _reports(w)[0]["id"])
    put_rules(w, "g_web", [rule("r_web", DEPLOYS + " Never on holidays.", "g_web")])
    again = _pass(w, "Out of date.", ["r_web"])
    assert len(again["findings"]) == 1 and again["suppressed"] == 0
    assert _reports(w)[-1]["state"] == "open"


def test_a_finding_nobody_dismissed_is_filed_again(w: World) -> None:
    put_rules(w, "g_web", [rule("r_web", DEPLOYS, "g_web")])
    _pass(w, "Out of date.", ["r_web"])
    again = _pass(w, "Out of date.", ["r_web"])
    assert len(again["findings"]) == 1 and again["suppressed"] == 0
    assert [r["state"] for r in _reports(w)] == ["open", "open"]


def test_dismissing_one_finding_leaves_another_open(w: World) -> None:
    put_rules(w, "g_web", [rule("r_web", DEPLOYS, "g_web"), rule("r_two", "Use tabs.", "g_web")])
    _pass(w, "Out of date.", ["r_web"])
    _dismiss(w, _reports(w)[0]["id"])
    assert _pass(w, "Out of date.", ["r_two"])["suppressed"] == 0


def test_a_scopes_own_copy_of_a_dismissed_finding_is_suppressed_too(w: World) -> None:
    put_rules(w, "g_web", [rule("r_web", DEPLOYS, "g_web")])
    _pass(w, "Out of date.", ["r_web"])
    _dismiss(w, _reports(w)[0]["id"])
    _pass(w, "Still out of date.", ["r_web"])
    assert [r["state"] for r in _reports(w, "g_web")] == ["open", "suppressed"]
    assert review_pass.reports_block(w.store, "g_web")["count"] == 1


def test_a_dismissed_sibling_clash_does_not_reach_the_parent_again(w: World) -> None:
    seed_siblings(w)

    def clash(reason: str) -> dict:
        finding = {"kind": "contradiction", "item_ids": ["r_web", "r_api"], "reason": reason}
        return review_pass.run(
            w.store, w.fleet, w.summaries, judge=FakeJudge({"g_web": [finding]}), scopes=["g_web"]
        )

    assert len(clash("They clash.")["findings"]) == 1
    _dismiss(w, _reports(w)[0]["id"])
    assert clash("One allows what the other forbids.")["suppressed"] == 1
    assert [r["state"] for r in _reports(w, "g_org")] == ["open", "suppressed"]


def test_attention_and_the_digest_leave_a_suppressed_finding_out(w: World) -> None:
    def mine(text: str) -> None:
        """A directive the operator put into the scope's summary in person."""
        row = rule("c_mine", text, "operator").model_copy(update={"source_skill": "operator"})
        put_rules(w, "g_org", [row])

    def listed() -> list[str]:
        items = attention.attention_items(w.store, w.summaries, w.fleet, config_path=None)
        return [item["kind"] for item in items if item["kind"] == "review_report"]

    mine(DEPLOYS)
    _pass(w, "The team deploys daily.", ["c_mine"], scope="g_org")
    assert listed() == ["review_report"]
    _dismiss(w, _reports(w)[0]["id"])
    assert listed() == []
    _pass(w, "Out of date, I think.", ["c_mine"], scope="g_org")
    assert _reports(w)[-1]["state"] == "suppressed" and listed() == []
    section = digest.build_digest(w.store, w.fleet, w.summaries, config_path=None)["review_pass"]
    assert section["findings_by_kind"] == {"stale_directive": 1}
    mine("Deploy on any day.")
    _pass(w, "Out of date, I think.", ["c_mine"], scope="g_org")
    assert listed() == ["review_report"]


# -- a store from before 1.26 --------------------------------------------------------------------


def _store_125(root: Path) -> str:
    """A database as 1.25 left it, with one open and one dismissed report."""
    package = Path(migrator.__file__).parent / "_migrations"
    old = root / "m125"
    old.mkdir()
    for path in package.glob("*.sql"):
        if path.name < "0045":
            shutil.copy(path, old)
    db = str(root / "strata.db")
    run_migrations(db, migrations_dir=old)
    with sqlite3.connect(db) as conn:
        for row in (
            ("rr_open", "stale_directive", '["r_two"]', "open", None),
            ("rr_gone", "stale_directive", '["r_web"]', "dismissed", "fine"),
        ):
            conn.execute(
                "INSERT INTO review_reports (id, pass_id, recipient_scope, kind, item_ids_json, "
                "state, dismissed_reason, reason) "
                "VALUES (?, 'rp_old', 'operator', ?, ?, ?, ?, 'old words')",
                row,
            )
    conn.close()
    return db


def test_reports_from_before_126_are_kept_and_still_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    db = _store_125(tmp_path)
    with sqlite3.connect(db) as conn:
        before = conn.execute("SELECT * FROM review_reports ORDER BY rowid").fetchall()
        columns = [c[1] for c in conn.execute("PRAGMA table_info(review_reports)")]
    w = World(tmp_path)  # opens the same database, which migrates it
    try:
        kept = w.store._conn.execute(
            f"SELECT {', '.join(columns)} FROM review_reports ORDER BY rowid"  # noqa: S608
        ).fetchall()
        assert [tuple(row) for row in kept] == before
        assert [r["fingerprint"] for r in _reports(w)] == [None, None]
        put_rules(
            w, "g_web", [rule("r_web", DEPLOYS, "g_web"), rule("r_two", "Use tabs.", "g_web")]
        )
        attention.attention_items(w.store, w.summaries, w.fleet, config_path=None)
        assert [r["fingerprint"] for r in _reports(w)] == [None, None]  # a read writes nothing
        assert _pass(w, "New words.", ["r_web"])["suppressed"] == 1
        assert _pass(w, "New words.", ["r_two"])["suppressed"] == 0
        assert all(r["fingerprint"] for r in _reports(w))
    finally:
        w.close()


def test_an_old_report_about_an_operator_directive_is_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    db = _store_125(tmp_path)
    w = World(tmp_path)
    try:
        mine = operator_publish(
            "g_org", DEPLOYS, record_store=w.store, summaries_dir=str(tmp_path / "summaries"),
            fleet=w.fleet,
        )  # fmt: skip
        with sqlite3.connect(db) as conn:
            conn.execute(
                "UPDATE review_reports SET item_ids_json = ? WHERE id = 'rr_open'",
                (json.dumps([mine.id]),),
            )
        (item,) = attention.attention_items(w.store, w.summaries, w.fleet, config_path=None)
        assert item["kind"] == "review_report"
        assert item["fingerprint"] == fingerprint("stale_directive", {mine.id: DEPLOYS})
    finally:
        w.close()


def test_the_migration_keeps_the_rule_on_states(tmp_path: Path) -> None:
    db = str(tmp_path / "s.db")
    run_migrations(db)
    with RecordStore(db) as store:
        insert = (
            "INSERT INTO review_reports (id, pass_id, recipient_scope, kind, item_ids_json, state) "
            "VALUES (?, 'p', 'operator', 'k', '[]', ?)"
        )
        for state in ("open", "dismissed", "suppressed"):
            store._conn.execute(insert, (state, state))
        with pytest.raises(sqlite3.IntegrityError):
            store._conn.execute(insert, ("x", "gone"))
