"""S8 (#289, #290): the actions of the Needs-you list, run by one write route.

An action runs only when the list offers it now. No judge is called.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from strata import alerts
from strata.app import create_app
from strata.console_guard import protect_console
from strata.record_store import ContributorRef
from strata.settings import get_settings
from tests.test_126_s6a_attention import _directive, _note, _operator_rule, _report
from tests.v121_126_support import World, directive_answer


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    monkeypatch.chdir(tmp_path)
    w = World(tmp_path)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(tmp_path / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", str(tmp_path / "strata.db"))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(tmp_path / "summaries"))
    get_settings.cache_clear()
    yield w
    w.close()
    get_settings.cache_clear()


@pytest.fixture
def http(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(settings=get_settings())) as client:
        yield client


def _items(http: TestClient) -> list[dict[str, Any]]:
    return http.get("/attention").json()["items"]


def _one(http: TestClient, kind: str) -> dict[str, Any]:
    (item,) = [i for i in _items(http) if i["kind"] == kind]
    return item


def _runs(item: dict[str, Any]) -> list[str]:
    return [a["run"] for a in item["actions"] if "run" in a]


def _act(http: TestClient, item: dict[str, Any], run: str, **more: Any):  # noqa: ANN202
    body = {"fingerprint": item["fingerprint"], "action": run, **more}
    return http.post("/attention/act", json=body)


def _failed_note(world: World) -> str:
    _note(world, "c_failed", "A stale observation.")
    world.store.record_judgment_attempt(
        contribution_id="c_failed", error_class="APIError", outcome="judge_failed"
    )
    return "c_failed"


def _evidence(world: World) -> tuple[str, str]:
    mine = _operator_rule(world)
    _note(world, "c_report", "We could not follow it.", decision="accept_as_context")
    row = world.store.append_operator_evidence(
        operator_item_id=mine,
        raised_from="c_report",
        reporter=ContributorRef("g_web", "skill", "s_1", "t"),
        content="The Friday rule blocked a security fix.",
    )
    return mine, row.id


def test_an_unseen_report_about_your_directive_is_listed_and_marked_seen(
    world: World, http: TestClient
) -> None:
    mine, evidence = _evidence(world)

    item = _one(http, "operator_report")

    assert item["ids"] == [evidence, mine] and item["scope_id"] == "g_org"
    assert "security fix" in item["what"] and _runs(item) == ["mark_seen"]
    assert _act(http, item, "mark_seen").status_code == 200
    assert _items(http) == []
    assert world.store.list_operator_evidence(unseen_only=True) == []


def test_a_note_the_judge_failed_on_can_be_dismissed_with_a_reason(
    world: World, http: TestClient
) -> None:
    note = _failed_note(world)
    item = _one(http, "judge_failed")

    assert _runs(item) == ["dismiss_note"]
    assert _act(http, item, "dismiss_note").status_code == 400  # it needs a reason
    assert _act(http, item, "dismiss_note", reason="Out of date.").status_code == 200

    assert _items(http) == []
    assert world.store.dismissed_notes([note]) == {note: "Out of date."}


def test_an_action_the_list_no_longer_offers_writes_nothing(world: World, http: TestClient) -> None:
    note = _failed_note(world)
    item = _one(http, "judge_failed")

    other = _act(http, item, "held_approve", reason="x")
    world.store.dismiss_note(note, "Elsewhere.", by_scope=None, by_session=None)
    stale = _act(http, item, "dismiss_note", reason="Out of date.")

    assert (other.status_code, stale.status_code) == (409, 409)
    assert world.store.dismissed_notes([note]) == {note: "Elsewhere."}


def test_a_held_change_is_approved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    w = World(tmp_path, {"g_org": 1})
    for name, value in (
        ("STRATA_FLEET_CONFIG", "fleet.yaml"),
        ("STRATA_DB_PATH", "strata.db"),
        ("STRATA_SUMMARIES_DIR", "summaries"),
    ):
        monkeypatch.setenv(name, str(tmp_path / value))
    get_settings.cache_clear()
    held = w.propose(directive_answer([{"op": "append"}]))
    with TestClient(create_app(settings=get_settings())) as http:
        item = _one(http, "held")
        assert _runs(item) == ["held_approve", "held_reject"]
        assert _act(http, item, "held_approve").status_code == 200
        assert _items(http) == []
    assert [d.id for d in w.summaries.read("g_org").directives] == [held.contribution_id]
    w.close()
    get_settings.cache_clear()


def test_a_reworded_directive_takes_back_the_text_that_was_sent(
    world: World, http: TestClient
) -> None:
    _directive(world, "c_x", "Sent.", "Stored.", prefix="[accept_as_directive; append c_x]")
    item = _one(http, "text_differs")

    assert _runs(item) == ["use_sent_text", "retire_directive"]
    assert _act(http, item, "use_sent_text").status_code == 200

    assert [d.content for d in world.summaries.read("g_web").directives] == ["Sent."]


def test_a_review_report_and_an_alert_are_closed_with_a_reason(
    world: World, http: TestClient
) -> None:
    mine = _operator_rule(world)
    _report(world, "rr_mine", [mine])
    alerts.raise_alert(world.store, None, alerts.DAILY_TOKEN_CAP, {"used": 5, "cap": 4})

    report = _one(http, "review_report")
    assert _act(http, report, "dismiss_report", reason="Still true.").status_code == 200
    alert = _one(http, "alert")
    assert _act(http, alert, "ack_alert", reason="Raised the cap.").status_code == 200

    assert _items(http) == []


def test_an_operator_directive_is_kept_for_a_number_of_days(world: World, http: TestClient) -> None:
    mine = _operator_rule(world)
    world.store.open_retirement_candidate(directive_id=mine, scope_id="g_org", ground="age")
    item = _one(http, "operator_candidate")

    assert _runs(item) == ["retire_item", "snooze_candidate"]
    assert _act(http, item, "snooze_candidate", reason="Keep.", days=0).status_code == 400
    assert _act(http, item, "snooze_candidate", reason="Keep.", days=30).status_code == 200
    assert _items(http) == []


def test_the_route_is_behind_the_console_checks(world: World) -> None:
    _failed_note(world)
    app = create_app(settings=get_settings())
    with TestClient(protect_console(app, allowed_hosts=("testserver",))) as http:
        item = _one(http, "judge_failed")
        body = {"fingerprint": item["fingerprint"], "action": "dismiss_note", "reason": "x"}
        refused = http.post("/attention/act", json=body, headers={"Origin": "http://evil.example"})

    assert refused.status_code == 403
    assert world.store.dismissed_notes(["c_failed"]) == {}
