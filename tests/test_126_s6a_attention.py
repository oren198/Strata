"""S6a (#289): ``attention_items`` lists every fault and every decision that waits, no more.

One test per kind on an invented store, the usual empty answer, and the three surfaces.
"""

from __future__ import annotations

import json
import shlex
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from strata import alerts, attention
from strata.__main__ import _build_parser, _check_directive_integrity, main
from strata.app import create_app
from strata.digest import build_digest, format_digest
from strata.fleet_config import FleetConfig
from strata.migrator import run_migrations
from strata.operator import operator_publish
from strata.record_store import ContributorRef, PendingNoticeInput, RecordStore
from strata.settings import get_settings
from strata.summary_store import SummaryStore
from tests.test_app_correction_withdrawals import _FLEET_YAML_SIMPLE, _seed_restorable_withdrawal
from tests.test_upgrade_from_1241 import open_store, unpack
from tests.v121_126_support import NEW_RULE, World, directive_answer
from tests.v124_s7_support import put_rules, rule, tree_bytes, write_config_file

pytestmark = pytest.mark.usefixtures("relation_stub")

NOW = datetime(2026, 12, 20, 12, tzinfo=UTC)
#: When this invented store became a 1.24 store.
SINCE = "2026-12-01 00:00:00"
KEYS = {
    "kind", "group", "scope_id", "ids", "what", "why", "actions", "created_at", "fingerprint",
}  # fmt: skip


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    monkeypatch.chdir(tmp_path)
    w = World(tmp_path)
    w.store._conn.execute(
        "UPDATE _migrations SET applied_at = ? WHERE name = '0032_directive_proposals.sql'",
        (SINCE,),
    )
    w.store._conn.commit()
    yield w
    w.close()


def _items(w: Any, config: Path | None = None, now: datetime = NOW) -> list[dict[str, Any]]:
    return attention.attention_items(w.store, w.summaries, w.fleet, config_path=config, now=now)


def _one(w: Any, **kwargs: Any) -> dict[str, Any]:
    """The only item, checked for what every item must have."""
    (item,) = _items(w, **kwargs)
    assert set(item) >= KEYS
    assert len(item["fingerprint"]) == 64 and item["ids"]
    for sentence in (item["what"], item["why"]):
        assert sentence and "\n" not in sentence
    for action in item["actions"]:
        argv = shlex.split(action["cli"])
        assert argv[0] == "strata" and action["label"]
        _build_parser().parse_args(argv[1:])  # a command that exists, with the arguments it needs
    return item


def _note(  # noqa: PLR0913
    w: Any,
    note_id: str,
    text: str,
    *,
    scope: str = "g_web",
    author: str | None = None,
    session: str = "s_1",
    decision: str | None = None,
    prefix: str = "",
    at: str = "2026-12-19 10:00:00",
) -> None:
    w.store._conn.execute(
        "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
        "contributor_scope_id, contributor_session_id, contributor_ts, created_at) "
        "VALUES (?, ?, ?, 'directive', ?, ?, 't', ?)",
        (note_id, scope, text, author or scope, session, at),
    )
    if decision is not None:
        w.store._conn.execute(
            "INSERT INTO judgments (id, contribution_id, decision, judged_by, notes, created_at) "
            "VALUES (?, ?, ?, 'judge', ?, ?)",
            (f"j_{note_id}", note_id, decision, prefix, at),
        )
    w.store._conn.commit()


def _directive(w: Any, note_id: str, sent: str, stored: str, **kwargs: Any) -> None:
    """A directive in g_web's summary with *stored* as its text, from a note that said *sent*."""
    _note(w, note_id, sent, decision="accept_as_directive", **kwargs)
    put_rules(w, "g_web", [rule(note_id, stored, kwargs.get("author", "g_web"))])


# -- the usual state -----------------------------------------------------------------------------


def test_nothing_needs_you_is_the_usual_state(world: World) -> None:
    world.propose(directive_answer([{"op": "append"}]))
    report = attention.attention_report(world.store, world.summaries, world.fleet, config_path=None)
    assert report == {"count": 0, "items": [], "judge_worded": []}
    assert attention.format_attention(report) == "Nothing needs you."


# -- faults --------------------------------------------------------------------------------------


def test_a_directive_gone_with_no_act(world: World) -> None:
    _note(
        world, "c_gone", "Every deploy needs a rollback plan.",
        decision="accept_as_directive", prefix="[accept_as_directive; append c_gone] ok",
    )  # fmt: skip
    item = _one(world)
    assert (item["kind"], item["group"], item["scope_id"]) == (
        "directive_missing", "fault", "g_web",
    )  # fmt: skip
    assert item["ids"] == ["c_gone"] and "Every deploy needs a rollback plan." in item["what"]


def test_the_scopes_own_note_stored_with_another_text_is_a_fault(world: World) -> None:
    _directive(
        world, "c_x", "Cache tokens for\n  at most 5 minutes.", "Cache tokens for 50 minutes.",
        prefix="[accept_as_directive; append c_x] ok",
    )  # fmt: skip
    item = _one(world)
    assert (item["kind"], item["group"], item["ids"]) == ("text_differs", "fault", ["c_x"])
    assert item["sent_text"] == "Cache tokens for\n  at most 5 minutes."
    assert item["stored_text"] == "Cache tokens for 50 minutes."
    assert "recorded" not in item["why"]


def test_a_note_judged_after_124_is_a_fault_when_the_op_is_not_recorded(world: World) -> None:
    _directive(world, "c_x", "Sent.", "Stored.", at="2026-12-19 10:00:00")
    assert _one(world)["kind"] == "text_differs"


def test_whitespace_alone_is_not_a_difference(world: World) -> None:
    _directive(world, "c_x", "Cache  tokens\nfor 5 minutes. ", "Cache tokens for 5 minutes.")
    assert _items(world) == []


@pytest.mark.parametrize(
    ("author", "at", "prefix"),
    [
        ("g_api", "2026-12-19 10:00:00", ""),
        ("g_api", "2026-12-19 10:00:00", "[accept_as_directive; publish c_x] ok"),
        ("g_web", "2026-11-19 10:00:00", ""),
        ("g_web", "2026-11-19 10:00:00", "[accept_as_directive; publish c_x] ok"),
    ],
    ids=["another scope", "another scope, op recorded", "before 1.24", "before 1.24, op recorded"],
)
def test_a_directive_in_the_judges_words_is_counted_and_is_not_a_fault(
    world: World, author: str, at: str, prefix: str
) -> None:
    _directive(world, "c_x", "Sent.", "Stored.", author=author, at=at, prefix=prefix)
    report = attention.attention_report(world.store, world.summaries, world.fleet, config_path=None)
    assert report["count"] == 0 and report["items"] == []
    assert report["judge_worded"] == [{"scope_id": "g_web", "id": "c_x"}]
    assert attention.format_attention(report).splitlines() == [
        "Nothing needs you.",
        "",
        "1 older directive is in the judge's words, not the sender's.",
    ]


def test_a_note_the_engine_had_to_store_unchanged_is_a_fault_whatever_its_age(
    world: World,
) -> None:
    _directive(
        world, "c_x", "Sent.", "Stored.",
        at="2026-11-19 10:00:00", prefix="[accept_as_directive; append c_x] ok",
    )  # fmt: skip
    assert _one(world)["kind"] == "text_differs"


@pytest.mark.parametrize("missing", ["the date of 1.24", "the judgment"])
def test_when_the_record_cannot_tell_it_is_a_fault_that_says_so(world: World, missing: str) -> None:
    _directive(world, "c_x", "Sent.", "Stored.", at="2026-11-19 10:00:00")
    if missing == "the judgment":
        world.store._conn.execute("DELETE FROM judgments")
    else:
        world.store._conn.execute("DELETE FROM _migrations WHERE name LIKE '0032%'")
    item = _one(world)
    assert item["kind"] == "text_differs" and "the reason isn't recorded" in item["why"]


def test_a_directive_the_operator_replaced_in_person_is_not_compared(world: World) -> None:
    _note(world, "c_x", "Sent.", decision="accept_as_directive")
    mine = rule("c_x", "Stored.", "operator").model_copy(update={"source_skill": "operator"})
    put_rules(world, "g_web", [mine])
    assert _items(world) == []


def test_a_note_admitted_with_nothing_stored(world: World) -> None:
    _note(world, "c_x", "The staging host moved.")
    world.store.record_judgment(
        contribution_id="c_x", decision="accept_as_context", judged_by="judge",
        pending_notices=[PendingNoticeInput(kind="not_stored", reason="nothing was stored")],
    )  # fmt: skip
    item = _one(world)
    assert (item["kind"], item["group"], item["scope_id"]) == ("not_stored", "fault", "g_web")
    assert (item["sent_text"], item["stored_text"]) == ("The staging host moved.", "")


@pytest.mark.parametrize("error", ["JudgeOutputTruncated", "RelationUnreadable"])
def test_a_note_the_judge_could_not_process(world: World, error: str) -> None:
    _note(world, "c_waits", "Only waiting.")
    _note(world, "c_failed", "The build takes 9 minutes.")
    world.store._conn.execute(
        "INSERT INTO judgment_attempts (id, contribution_id, error_class, message, outcome) "
        "VALUES ('ja_1', 'c_failed', ?, 'no answer', 'judge_failed')",
        (error,),
    )
    item = _one(world)
    assert (item["kind"], item["group"], item["ids"]) == ("judge_failed", "fault", ["c_failed"])
    assert error in item["why"]


def test_an_open_alert_and_not_a_closed_one(world: World) -> None:
    alerts.raise_alert(world.store, "g_web", alerts.FAILURES_IN_ROW, {"failures": 4})
    closed = alerts.raise_alert(world.store, "g_api", alerts.FAILURES_IN_ROW, {"failures": 3})
    alerts.ack(world.store, closed["id"], reason="known")
    item = _one(world)
    assert (item["kind"], item["group"], item["scope_id"]) == ("alert", "fault", "g_web")
    assert "4 judgment attempts in a row failed" in item["what"]


# -- waiting for a decision ----------------------------------------------------------------------


def test_a_held_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    w = World(tmp_path, {"g_org": 1})
    held = w.propose(directive_answer([{"op": "append"}]))
    item = _one(w)
    assert (item["kind"], item["group"], item["scope_id"]) == ("held", "waiting", "g_org")
    assert item["ids"] == [held.contribution_id] and NEW_RULE in item["what"]
    w.close()


def test_a_published_item_a_correction_withdrew(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    db = str(tmp_path / "s.db")
    run_migrations(db)
    (tmp_path / "fleet.yaml").write_text(_FLEET_YAML_SIMPLE, encoding="utf-8")
    place = SimpleNamespace(db_path=db, summaries_dir=str(tmp_path / "summaries"))
    withdrawn = _seed_restorable_withdrawal(place)
    with RecordStore(db) as store:
        w = SimpleNamespace(
            store=store,
            summaries=SummaryStore(place.summaries_dir),
            fleet=FleetConfig.load(tmp_path / "fleet.yaml"),
        )
        item = _one(w)
        assert (item["kind"], item["group"]) == ("correction_withdrawal", "waiting")
        assert item["ids"] == [withdrawn]
        assert "The service listens on port 8443." in item["what"]


def _operator_rule(w: World, text: str = "No deploys on Fridays.") -> str:
    return operator_publish(
        "g_org", text, record_store=w.store, summaries_dir=str(w.tmp_path / "summaries"),
        fleet=w.fleet,
    ).id  # fmt: skip


def _report(w: World, report_id: str, ids: list[str], *, state: str = "open") -> None:
    w.store._conn.execute(
        "INSERT INTO review_reports (id, pass_id, recipient_scope, kind, item_ids_json, reason, "
        "state) VALUES (?, 'rp_1', 'operator', 'stale_directive', ?, 'It may be out of date.', ?)",
        (report_id, json.dumps(ids), state),
    )
    w.store._conn.commit()


def test_a_review_report_about_an_operator_directive_only(world: World) -> None:
    mine = _operator_rule(world)
    _report(world, "rr_mine", [mine])
    _report(world, "rr_theirs", ["c_suite"])
    _report(world, "rr_again", [mine])  # a second pass found the same: one item, the newest
    item = _one(world)
    assert (item["kind"], item["group"], item["scope_id"]) == ("review_report", "waiting", "g_org")
    assert item["ids"] == [mine] and "rr_again" in item["actions"][-1]["cli"]


def test_an_operator_directive_that_may_no_longer_be_needed(world: World) -> None:
    mine = _operator_rule(world)
    world.store.open_retirement_candidate(directive_id=mine, scope_id="g_org", ground="disuse")
    world.store.open_retirement_candidate(directive_id="c_suite", scope_id="g_org", ground="age")
    item = _one(world)
    assert (item["kind"], item["group"]) == ("operator_candidate", "waiting")
    assert mine in item["ids"] and "No deploys on Fridays." in item["what"]


def test_a_fleet_change_a_session_proposed(world: World) -> None:
    def propose(position: str) -> str:
        return world.store.insert_fleet_change_proposal(
            change_type="add_edge", payload={"from": "g_web", "to": "g_api"},
            proposer_position=position, owner_scope_id="g_org",
            widens_proposer_reach=True, changes_proposer_binding=False,
        ).id  # fmt: skip

    propose("operator")
    change = propose("g_web")
    item = _one(world)
    assert (item["kind"], item["group"], item["ids"]) == ("fleet_change", "waiting", [change])
    assert item["scope_id"] == "g_org" and "add edge" in item["what"]


def _retired_notice(w: World) -> str:
    ref = ContributorRef(scope_id="g_web", skill=None, session_id="engine", ts="t")
    row = w.store.append_contribution(
        scope_id="g_web", content="A directive was retired.", proposed_classification="context",
        subject="manager-refresh", supersedes=None, contributor=ref,
    )  # fmt: skip
    event = w.store.append_change_event(
        change_id="chg_1", contribution_id=row.id, scope_id="g_web", item_id="c_old",
        kind="directive_retired", source_scope_id="g_org", before="Use the old host.",
    )  # fmt: skip
    return event.id


def test_a_notice_no_session_has_read(world: World, tmp_path: Path) -> None:
    event = _retired_notice(world)
    now = datetime.now(tz=UTC)
    assert _items(world, now=now + timedelta(hours=23)) == []
    item = _one(world, now=now + timedelta(hours=25))
    assert (item["kind"], item["group"], item["scope_id"]) == (
        "undelivered_notice", "waiting", "g_web",
    )  # fmt: skip
    assert event in item["ids"] and "Use the old host." in item["what"]
    config = write_config_file(tmp_path, "[alerts]\nundelivered_notice_hours = 48\n")
    assert _items(world, config=config, now=now + timedelta(hours=25)) == []
    world.store.record_notice_delivery(event, "s_1")
    assert _items(world, now=now + timedelta(hours=25)) == []


def test_a_run_of_declines_from_one_session(world: World, tmp_path: Path) -> None:
    for n in range(3):
        _note(world, f"c_{n}", f"Try {n}.", decision="decline", at=f"2026-12-20 0{n}:00:00")
    for n in range(2):
        _note(world, f"c_o{n}", "Other.", decision="decline", session="s_2",
              at="2026-12-20 03:00:00")  # fmt: skip
    item = _one(world)
    assert (item["kind"], item["group"], item["scope_id"]) == ("decline_run", "waiting", "g_web")
    assert item["ids"] == ["c_2", "c_1", "c_0"] and item["session_id"] == "s_1"
    config = write_config_file(tmp_path, "[alerts]\ndecline_run_count = 4\n")
    assert _items(world, config=config) == []
    config = write_config_file(
        tmp_path, "[alerts]\ndecline_run_count = 2\ndecline_run_hours = 10\n"
    )
    assert _one(world, config=config)["session_id"] == "s_2"
    assert _items(world, now=NOW + timedelta(days=1)) == []


# -- the list ------------------------------------------------------------------------------------


def _busy(w: World) -> None:
    """One waiting item that is newer than two faults, and one older directive."""
    alerts.raise_alert(w.store, None, alerts.DAILY_TOKEN_CAP, {"used": 5, "cap": 4})
    w.store._conn.execute("UPDATE alerts SET first_seen = '2026-12-10 00:00:00'")
    _directive(
        w, "c_x", "Sent.", "Stored.", prefix="[accept_as_directive; append c_x]",
        at="2026-12-12 00:00:00",
    )  # fmt: skip
    _note(w, "c_old", "Old sent.", scope="g_api", decision="accept_as_directive",
          at="2026-11-01 00:00:00")  # fmt: skip
    put_rules(w, "g_api", [rule("c_old", "Old stored.", "g_api")])
    mine = _operator_rule(w)
    w.store.open_retirement_candidate(directive_id=mine, scope_id="g_org", ground="age")


def test_faults_come_first_then_the_newest(world: World) -> None:
    _busy(world)
    assert [i["kind"] for i in _items(world)] == ["text_differs", "alert", "operator_candidate"]


def test_it_writes_nothing_and_makes_no_judge_client(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    import anthropic

    from strata import scope_manager, settings

    def refuse(*_a: Any, **_k: Any) -> None:
        raise AssertionError("attention must not construct a judge client")

    _busy(world)
    monkeypatch.setattr(anthropic, "Anthropic", refuse)
    monkeypatch.setattr(settings, "construct_judge_client", refuse)
    monkeypatch.setattr(scope_manager.ScopeManager, "__init__", refuse)
    files = tree_bytes(world.tmp_path / "summaries")
    world.store._conn.execute("PRAGMA query_only = ON")
    assert attention.attention_report(
        world.store, world.summaries, world.fleet, config_path=None
    )["count"] == 3  # fmt: skip
    assert tree_bytes(world.tmp_path / "summaries") == files


def test_the_cli_and_http_answers_are_equal(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _busy(world)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(world.tmp_path / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", str(world.tmp_path / "strata.db"))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(world.tmp_path / "summaries"))
    get_settings.cache_clear()
    with TestClient(create_app(settings=get_settings())) as http:
        for scope, count in ((None, 3), ("g_web", 1), ("g_api", 0)):
            argv = ["attention", *(["--scope", scope] if scope else [])]
            capsys.readouterr()
            assert main([*argv, "--json"]) == 0
            printed = json.loads(capsys.readouterr().out)
            body = http.get("/attention" + (f"?scope={scope}" if scope else "")).json()
            assert body == printed and printed["count"] == count
            assert main(argv) == 0
            text = capsys.readouterr().out
            assert text.startswith(f"Needs you: {count}" if count else "Nothing needs you.")
        assert http.get("/attention?scope=g_nope").status_code == 404
    assert main(["attention", "--scope", "g_nope"]) == 1
    get_settings.cache_clear()


def test_the_digest_points_to_the_list(world: World) -> None:
    def digest() -> str:
        return format_digest(
            build_digest(world.store, world.fleet, world.summaries, config_path=None)
        )

    assert "Needs you: 0 (strata attention lists them)" in digest()
    _busy(world)
    assert "Needs you: 3 (strata attention lists them)" in digest()


# -- doctor and an upgraded store ----------------------------------------------------------------


def test_doctors_directive_integrity_is_byte_identical(tmp_path: Path) -> None:
    """The text 1.25 printed for this store."""
    w = World(tmp_path)
    paths = SimpleNamespace(
        db_path=str(tmp_path / "strata.db"),
        fleet_yaml_path=str(tmp_path / "fleet.yaml"),
        summaries_dir=str(tmp_path / "summaries"),
    )
    clean = _check_directive_integrity(paths)
    _note(w, "c_gone", "x", decision="accept_as_directive",
          prefix="[accept_as_directive; append c_gone] ok")  # fmt: skip
    lost = _check_directive_integrity(paths)
    w.close()
    assert repr(clean) == (
        "Check(name='Directive integrity', kind='soft', passed=True, message='no admitted "
        "directive is missing without a retirement or supersession.')"
    )
    assert repr(lost) == (
        "Check(name='Directive integrity', kind='soft', passed=True, message=\"directive missing "
        "with no retirement or supersession: c_gone (g_web). Report only: nothing was repaired, "
        "and this line does not change doctor's exit status.\")"
    )


def test_an_upgraded_store_opens_and_lists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    run_migrations(unpack(tmp_path))
    s = open_store(tmp_path)
    try:
        items = attention.attention_items(s.rs, s.summaries, s.fleet, config_path=None)
        assert {"judge_failed", "held"} <= {item["kind"] for item in items}
        assert "text_differs" not in {item["kind"] for item in items}
    finally:
        s.rs.close()
