"""S8 after the browser check: every action leaves the list without its entry.

The judge-calling actions run with a scripted judge. No live call.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from strata import attention
from strata.app import create_app
from strata.operator import operator_supersede_item
from strata.record_store import RecordStore
from strata.settings import Settings, get_settings
from tests.test_126_s6a_attention import (
    _directive,
    _note,
    _operator_rule,
    _report,
    _retired_notice,
)
from tests.test_126_settle import GONE, _change, _missing, _withdrawn_world
from tests.test_v124_2c_held import _hold
from tests.v121_126_support import World, directive_answer
from tests.v124_2c_support import CondenseWorld, resp, text, verdict
from tests.v124_s7_support import put_rules, rule

pytestmark = pytest.mark.usefixtures("relation_stub")


def _env(monkeypatch: pytest.MonkeyPatch, root: Path, fleet: Path, db: str, summaries: str) -> None:
    monkeypatch.chdir(root)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(fleet))
    monkeypatch.setenv("STRATA_DB_PATH", db)
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", summaries)
    monkeypatch.setenv("JUDGE_API_KEY", "not-a-key")
    get_settings.cache_clear()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    w = World(tmp_path)
    _env(monkeypatch, tmp_path, tmp_path / "fleet.yaml", str(tmp_path / "strata.db"),
         str(tmp_path / "summaries"))  # fmt: skip
    yield w
    w.close()
    get_settings.cache_clear()


@pytest.fixture
def http(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(settings=get_settings())) as client:
        yield client


def _items(http: TestClient, kind: str | None = None) -> list[dict[str, Any]]:
    items = http.get("/attention").json()["items"]
    return [i for i in items if kind in (None, i["kind"])]


def _do(http: TestClient, kind: str, run: str, **more: Any) -> None:
    """Run *run* on the one entry of *kind*; the entry must be gone afterwards."""
    (item,) = _items(http, kind)
    body = {"fingerprint": item["fingerprint"], "action": run, **more}
    answer = http.post("/attention/act", json=body)
    assert answer.status_code == 200, answer.text
    assert item["fingerprint"] not in {i["fingerprint"] for i in _items(http)}


def _candidate(world: World) -> str:
    mine = _operator_rule(world)
    world.store.open_retirement_candidate(directive_id=mine, scope_id="g_org", ground="age")
    return mine


# -- retiring the directive of a candidate or a report -------------------------------------------


def test_retiring_a_candidate_from_the_list_closes_it(world: World, http: TestClient) -> None:
    mine = _candidate(world)

    _do(http, "operator_candidate", "retire_item", reason="Over.")

    assert _items(http) == []
    assert world.store.list_retirement_candidates(scope_id="g_org") == []
    (acted,) = world.store.list_retirement_candidates(scope_id="g_org", states=("acted",))
    assert acted.directive_id == mine


def test_the_retire_item_command_closes_the_candidate(world: World) -> None:
    from strata.__main__ import main  # noqa: PLC0415

    mine = _candidate(world)

    assert main(["operator", "retire-item", "g_org", mine]) == 0

    assert world.store.list_retirement_candidates(scope_id="g_org") == []


def test_retiring_a_scope_directive_closes_its_candidate(world: World) -> None:
    from strata.__main__ import main  # noqa: PLC0415

    world.store.open_retirement_candidate(directive_id="c_tokens", scope_id="g_org", ground="age")

    assert main(["operator", "retire", "g_org", "c_tokens", "--reason", "Over."]) == 0

    assert world.store.list_retirement_candidates(scope_id="g_org") == []


def test_a_candidate_whose_directive_is_gone_is_not_listed(world: World) -> None:
    world.store.open_retirement_candidate(directive_id="op_gone", scope_id="g_org", ground="age")

    report = attention.attention_report(world.store, world.summaries, world.fleet, config_path=None)

    assert report["items"] == []


@pytest.mark.parametrize("kind", ["review_report", "operator_report"])
def test_a_report_shows_the_rule_it_is_about(world: World, http: TestClient, kind: str) -> None:
    mine = _operator_rule(world)
    rule = world.store.list_operator_acts(target_scope_id="g_org")[0].content
    if kind == "review_report":
        _report(world, "rr_mine", [mine])
    else:
        _note(world, "c_report", "No.", decision="accept_as_context")
        world.store.append_operator_evidence(
            operator_item_id=mine,
            raised_from="c_report",
            reporter=_reporter(),
            content="It blocked a fix.",
        )

    (item,) = _items(http, kind)

    assert rule in item["what"]


def _reporter() -> Any:  # noqa: ANN401
    from strata.record_store import ContributorRef  # noqa: PLC0415

    return ContributorRef("g_web", "skill", "s_1", "t")


def test_a_report_can_retire_the_rule(world: World, http: TestClient) -> None:
    mine = _operator_rule(world)
    _report(world, "rr_mine", [mine])
    (item,) = _items(http, "review_report")
    assert [a["label"] for a in item["actions"] if "run" in a] == ["Retire it", "Dismiss it"]

    _do(http, "review_report", "retire_item", reason="Over.")

    assert _items(http) == []
    state = world.store._conn.execute("SELECT state FROM review_reports").fetchone()[0]
    assert state == "dismissed"
    assert [a["reason"] for a in world.store.list_attention_acts(mine)] == ["Over."]


def test_rejecting_a_fleet_change_needs_a_reason(world: World, http: TestClient) -> None:
    _change(world)
    (item,) = _items(http, "fleet_change")
    body = {"fingerprint": item["fingerprint"], "action": "fleet_reject"}
    assert http.post("/attention/act", json=body).status_code == 400

    _do(http, "fleet_change", "fleet_reject", reason="Not now.")

    assert [a["reason"] for a in world.store.list_attention_acts(item["ids"][0])] == ["Not now."]


def test_the_alert_starts_with_a_capital(world: World, http: TestClient) -> None:
    from strata import alerts  # noqa: PLC0415

    alerts.raise_alert(world.store, None, alerts.DAILY_TOKEN_CAP, {"used": 5, "cap": 4})

    (item,) = _items(http, "alert")

    assert item["what"].startswith("The fleet:")


# -- the actions the browser check could not try --------------------------------------------------


def test_retire_directive(world: World, http: TestClient) -> None:
    _directive(world, "c_x", "Sent.", "Stored.", prefix="[accept_as_directive; append c_x]")

    _do(http, "text_differs", "retire_directive", reason="Over.")


def test_publish_back(world: World, http: TestClient) -> None:
    _missing(world)

    _do(http, "directive_missing", "publish_back")

    assert [a["action"] for a in world.store.list_attention_acts("c_gone")] == ["publish_back"]
    assert http.get("/attention", params={"settled": True}).json()["settled"] == []


def test_publishing_the_lost_text_by_hand_clears_the_entry(world: World) -> None:
    from strata.__main__ import main  # noqa: PLC0415

    _missing(world)

    assert main(["operator", "publish", "g_web", "--content", GONE]) == 0

    assert _listed(world) == []


def test_the_same_text_active_again_in_the_scope_clears_the_entry(world: World) -> None:
    _missing(world)
    put_rules(world, "g_web", [rule("c_again", f"  {GONE} ", "g_web")])

    assert _listed(world) == []


def test_the_same_text_in_another_scope_does_not(world: World) -> None:
    _missing(world)
    put_rules(world, "g_api", [rule("c_other", GONE, "g_api")])

    assert [i["kind"] for i in _listed(world)] == ["directive_missing"]


def _listed(world: World) -> list[dict[str, Any]]:
    return attention.attention_report(world.store, world.summaries, world.fleet, config_path=None)[
        "items"
    ]


def test_restore_publication(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    w = _withdrawn_world(tmp_path)
    _env(monkeypatch, tmp_path, tmp_path / "fleet.yaml", str(tmp_path / "strata.db"),
         str(tmp_path / "summaries"))  # fmt: skip
    with TestClient(create_app(settings=get_settings())) as http:
        _do(http, "correction_withdrawal", "restore_publication")
    w.close()
    get_settings.cache_clear()


class _Judge:
    """A client whose answers come from a script."""

    def __init__(self, create: Any) -> None:  # noqa: ANN401
        self.messages, self.api_key = self, "not-a-key"
        self.create = create


def test_refresh(world: World, http: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _retired_notice(world)
    world.store._conn.execute("UPDATE change_events SET created_at = '2026-01-01 00:00:00'")
    world.store._conn.commit()
    answer = resp(verdict("accept_as_context", "The old host is gone."))
    monkeypatch.setattr(Settings, "build_judge_client", lambda self: _Judge(lambda **kw: answer))

    _do(http, "undelivered_notice", "refresh")


def test_judge_again(world: World, http: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _note(world, "c_failed", "A stale observation.")
    world.store.record_judgment_attempt(
        contribution_id="c_failed", error_class="APIError", outcome="judge_failed"
    )
    answer = resp(verdict("accept_as_context", "Noted."))
    monkeypatch.setattr(Settings, "build_judge_client", lambda self: _Judge(lambda **kw: answer))

    _do(http, "judge_failed", "rejudge")

    assert world.store.get_judgment("c_failed").decision == "accept_as_context"


def test_held_reject(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    w = World(tmp_path, {"g_org": 1})
    _env(monkeypatch, tmp_path, tmp_path / "fleet.yaml", str(tmp_path / "strata.db"),
         str(tmp_path / "summaries"))  # fmt: skip
    held = w.propose(directive_answer([{"op": "append"}]))
    with TestClient(create_app(settings=get_settings())) as http:
        _do(http, "held", "held_reject", reason="No.")
    assert held.contribution_id not in {d.id for d in w.summaries.read("g_org").directives}
    w.close()
    get_settings.cache_clear()


def test_approve_a_held_condensation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    w = CondenseWorld(tmp_path / "w")
    w.seed()
    row, cid = _hold(w)
    w.reset_calls()
    w.script = [resp(verdict("accept_as_context", text(40, "v")))]
    _env(monkeypatch, w.root, w.root / "fleet.yaml", w.db, str(w.summaries.summaries_dir))
    monkeypatch.setattr(Settings, "build_judge_client", lambda self: _Judge(w._create))
    with TestClient(create_app(settings=get_settings())) as http:
        _do(http, "held", "held_approve")
    assert w.rs.get_held_condense(row.id).disposition == "approved"
    w.close()
    get_settings.cache_clear()


def test_the_write_route_works_as_strata_start_serves_it(world: World) -> None:
    """The served smoke test calls only reads: this is the same app, no settings passed."""
    from strata.console_guard import protect_console  # noqa: PLC0415

    _missing(world)
    app = protect_console(create_app())
    with TestClient(app, base_url="http://127.0.0.1:8000") as http:
        _do(http, "directive_missing", "publish_back")


def test_a_report_about_a_retired_rule_says_so_and_names_it(world: World, http: TestClient) -> None:
    mine = _operator_rule(world)
    rule_text = world.store.list_operator_acts(target_scope_id="g_org")[0].content
    _note(world, "c_report", "No.", decision="accept_as_context")
    world.store.append_operator_evidence(
        operator_item_id=mine,
        raised_from="c_report",
        reporter=_reporter(),
        content="It blocked a fix.",
    )
    from strata.__main__ import main  # noqa: PLC0415

    assert main(["operator", "retire-item", "g_org", mine]) == 0

    (item,) = _items(http, "operator_report")

    assert rule_text in item["what"] and "already retired" in item["what"]
    assert "Only you can change" not in item["why"] and item["scope_id"] == "g_org"
    assert [a.get("run") for a in item["actions"]] == ["mark_seen"]


def test_a_report_about_a_replaced_rule_says_replaced(world: World, http: TestClient) -> None:
    mine = _operator_rule(world)
    _note(world, "c_report", "No.", decision="accept_as_context")
    world.store.append_operator_evidence(
        operator_item_id=mine, raised_from="c_report", reporter=_reporter(), content="Too strict."
    )
    operator_supersede_item(
        "g_org",
        mine,
        "Deploy any day.",
        record_store=world.store,
        summaries_dir=world.summaries.summaries_dir,
        fleet=world.fleet,
    )

    (item,) = _items(http, "operator_report")

    assert "already replaced" in item["what"]


def test_an_action_that_cannot_be_recorded_still_succeeds_and_says_so(
    world: World,
    http: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def fail(*_: Any, **__: Any) -> None:  # noqa: ANN401
        raise sqlite3.OperationalError("database is locked")

    _missing(world)
    monkeypatch.setattr(RecordStore, "record_attention_act", fail)
    (item,) = _items(http, "directive_missing")
    body = {"fingerprint": item["fingerprint"], "action": "publish_back"}

    answer = http.post("/attention/act", json=body)

    assert (answer.status_code, answer.json()) == (200, {"done": True, "recorded": False})
    assert item["fingerprint"] not in {i["fingerprint"] for i in _items(http)}  # it happened
    assert http.post("/attention/act", json=body).status_code == 409  # and can't happen twice
    said = [r for r in caplog.records if "history" in r.getMessage()]
    assert len(said) == 1 and "publish_back" in said[0].getMessage()
