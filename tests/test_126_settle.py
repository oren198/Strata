"""1.26 (#289): every entry of ``strata attention`` can be settled. ``strata operator attention
settle`` marks one as handled where no other command does, ``strata operator rejudge`` has a note
judged again."""

from __future__ import annotations

import json
import os
import shlex
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from strata import alerts, attention, review_pass
from strata.__main__ import main
from strata.app import create_app
from strata.console_guard import protect_console
from strata.fleet_config import FleetConfig
from strata.migrator import run_migrations
from strata.record_store import PendingNoticeInput, RecordStore
from strata.settings import Settings, get_settings
from strata.summary_scope_check import FLAG_KIND
from strata.summary_store import SummaryStore
from tests.test_126_s6a_attention import (
    _directive,
    _note,
    _operator_rule,
    _report,
    _retired_notice,
)
from tests.test_126_summary_scope_check import ADDS, NOTE, _write
from tests.test_app_correction_withdrawals import _FLEET_YAML_SIMPLE, _seed_restorable_withdrawal
from tests.v121_126_support import World, directive_answer
from tests.v124_s7_support import put_rules, rule, tree_bytes

pytestmark = pytest.mark.usefixtures("relation_stub")

GONE = "Every deploy needs a rollback plan."


def _now() -> str:
    return datetime.now(tz=UTC).strftime("%Y-%m-%d %H:%M:%S")


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A project folder whose stores the commands open."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(tmp_path / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", str(tmp_path / "strata.db"))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(tmp_path / "summaries"))
    monkeypatch.setenv("JUDGE_API_KEY", "k")
    monkeypatch.setattr(Settings, "build_judge_client", lambda _self: _judge())
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture
def world(root: Path) -> Iterator[World]:
    w = World(root)
    yield w
    w.close()


def _judge(answer: Any = None) -> MagicMock:  # noqa: ANN401
    """A judge client that declines, or gives *answer* (an exception is raised)."""
    client = MagicMock()
    client.api_key = "k"
    client.messages.create.side_effect = answer or (
        lambda **_kwargs: _tool_use(
            {
                "decision": "decline",
                "reasoning": "It is not about this scope.",
                "directive_ops": [],
                "new_context": None,
            }
        )
    )
    return client


def _tool_use(payload: dict[str, Any]) -> MagicMock:
    from tests.lost_directive_world import tool_use

    return tool_use(payload)


def _items(w: Any) -> list[dict[str, Any]]:
    return attention.attention_items(w.store, w.summaries, w.fleet, config_path=None)


def _settle(w: Any, item_id: str, reason: str = "Known, and fine.") -> dict[str, Any]:
    return attention.settle(
        item_id, reason=reason, record_store=w.store, summary_store=w.summaries, fleet=w.fleet,
        config_path=None,
    )  # fmt: skip


# -- one entry of every kind ---------------------------------------------------------------------


def _missing(w: World) -> None:
    _note(w, "c_gone", GONE, decision="accept_as_directive",
          prefix="[accept_as_directive; append c_gone] ok")  # fmt: skip


def _differs(w: World) -> None:
    _directive(w, "c_x", "Sent.", "Stored.", prefix="[accept_as_directive; append c_x] ok")


def _nothing_stored(w: World) -> None:
    _note(w, "c_x", "The staging host moved.")
    w.store.record_judgment(
        contribution_id="c_x", decision="accept_as_context", judged_by="judge",
        pending_notices=[PendingNoticeInput(kind="not_stored", reason="nothing was stored")],
    )  # fmt: skip


def _failed(w: World) -> None:
    _note(w, "c_failed", "The build takes 9 minutes.", at=_now())
    w.store._conn.execute(
        "INSERT INTO judgment_attempts (id, contribution_id, error_class, message, outcome) "
        "VALUES ('ja_1', 'c_failed', 'JudgeOutputTruncated', 'no answer', 'judge_failed')"
    )
    w.store._conn.commit()


def _open_alert(w: World) -> None:
    alerts.raise_alert(w.store, None, alerts.DAILY_TOKEN_CAP, {"used": 5, "cap": 4})


def _question(w: World) -> None:
    _report(w, "rr_1", [_operator_rule(w)])


def _candidate(w: World) -> None:
    w.store.open_retirement_candidate(
        directive_id=_operator_rule(w), scope_id="g_org", ground="disuse"
    )


def _change(w: World) -> None:
    w.store.insert_fleet_change_proposal(
        change_type="add_edge", payload={"from": "g_web", "to": "g_api"},
        proposer_position="g_web", owner_scope_id="g_org",
        widens_proposer_reach=True, changes_proposer_binding=False,
    )  # fmt: skip


def _unread(w: World) -> None:
    _retired_notice(w)
    w.store._conn.execute("UPDATE change_events SET created_at = '2026-01-01 00:00:00'")
    w.store._conn.commit()


def _declines(w: World) -> None:
    for n in range(3):
        _note(w, f"c_{n}", f"Try {n}.", decision="decline", at=_now())


def _held_world(root: Path) -> World:
    w = World(root, {"g_org": 1})
    w.propose(directive_answer([{"op": "append"}]))
    return w


def _withdrawn_world(root: Path) -> Any:  # noqa: ANN401
    db = str(root / "strata.db")
    run_migrations(db)
    (root / "fleet.yaml").write_text(_FLEET_YAML_SIMPLE, encoding="utf-8")
    place = SimpleNamespace(db_path=db, summaries_dir=str(root / "summaries"))
    _seed_restorable_withdrawal(place)
    store = RecordStore(db)
    return SimpleNamespace(
        store=store,
        summaries=SummaryStore(place.summaries_dir),
        fleet=FleetConfig.load(root / "fleet.yaml"),
        close=store.close,
    )


def _lost(w: World) -> None:
    """A rule the judge accepted that no summary holds, found by the review pass."""
    _note(w, "c_lost_rule", "Tag every build.")
    w.store.record_judgment(
        contribution_id="c_lost_rule", decision="accept_as_directive", judged_by="judge",
        notes="seeded",
    )  # fmt: skip
    review_pass.run(w.store, w.fleet, w.summaries, config_path=None)
    for found in alerts.list_alerts(w.store):  # the pass raises its own, another kind
        alerts.ack(w.store, found["id"], reason="seen")


def _in_a_world(fill: Callable[[World], None]) -> Callable[[Path], World]:
    def make(root: Path) -> World:
        w = World(root)
        fill(w)
        return w

    return make


#: kind -> how one comes about, and the label of the command that settles it
KINDS: dict[str, tuple[Callable[[Path], Any], str]] = {
    "directive_missing": (_in_a_world(_missing), "Mark it as handled"),
    "text_differs": (_in_a_world(_differs), "Store the text that was sent"),
    "not_stored": (_in_a_world(_nothing_stored), "Mark it as handled"),
    "judge_failed": (_in_a_world(_failed), "Have it judged again"),
    "alert": (_in_a_world(_open_alert), "Acknowledge it"),
    "held": (_held_world, "Reject it"),
    "correction_withdrawal": (_withdrawn_world, "Keep it withdrawn"),
    "review_report": (_in_a_world(_question), "Dismiss it"),
    "lost_rule": (_in_a_world(_lost), "Seen"),
    "operator_report": (
        _in_a_world(
            lambda w: (
                _note(w, "c_report", "It blocked a fix.", decision="accept_as_context"),
                w.store.append_operator_evidence(
                    operator_item_id=_operator_rule(w),
                    raised_from="c_report",
                    reporter=SimpleNamespace(
                        scope_id="g_web", skill=None, session_id="s_1", ts="t"
                    ),
                    content="It blocked a fix.",
                ),
            )
        ),
        "Mark it seen",
    ),
    "operator_candidate": (_in_a_world(_candidate), "Keep it, and ask again later"),
    "fleet_change": (_in_a_world(_change), "Reject it"),
    "undelivered_notice": (_in_a_world(_unread), "Mark it as handled"),
    "decline_run": (_in_a_world(_declines), "Mark it as handled"),
    FLAG_KIND: (_in_a_world(lambda w: _write(w, NOTE, ADDS)), "Mark it as handled"),
}


def test_the_table_above_has_every_kind() -> None:
    """All but ``fleet_file``, which is about the fleet itself and has its own tests below."""
    names = [f"_{kind}" if kind != FLAG_KIND else "_unsourced_scope" for kind in KINDS]
    assert ["_fleet_file", *names] == [find.__name__ for find in attention._KINDS]
    assert set(KINDS) > attention.SETTLED_BY_HAND


@pytest.mark.parametrize("kind", KINDS)
def test_every_entry_shows_a_command_that_settles_it(kind: str, root: Path) -> None:
    make, label = KINDS[kind]
    w = make(root)
    try:
        (item,) = _items(w)
        assert item["kind"] == kind
        (command,) = [act["cli"] for act in item["actions"] if act["label"] == label]
        assert main(shlex.split(command)[1:]) == 0
        assert _items(w) == []
    finally:
        w.close()


@pytest.mark.parametrize("kind", sorted(set(KINDS) - attention.SETTLED_BY_HAND))
def test_settle_is_refused_where_another_command_exists(
    kind: str, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    make, label = KINDS[kind]
    w = make(root)
    try:
        (item,) = _items(w)
        (command,) = [act["cli"] for act in item["actions"] if act["label"] == label]
        argv = ["operator", "attention", "settle", item["ids"][0], "--reason", "no"]
        capsys.readouterr()
        assert main(argv) == 1
        assert command in capsys.readouterr().err
        assert _items(w) == [item]
        assert attention.settled_report(w.store, w.fleet)["count"] == 0
    finally:
        w.close()


# -- what is recorded, and when an entry comes back -----------------------------------------------


def test_who_when_and_why_are_recorded_and_listed(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    _missing(world)
    (item,) = _items(world)
    done = _settle(world, "c_gone", " We dropped that\n rule. ")
    assert done == {
        "id": done["id"], "kind": "directive_missing", "scope_id": "g_web", "ids": ["c_gone"],
        "what": item["what"], "reason": "We dropped that\n rule.", "settled_by": "operator",
        "settled_at": done["settled_at"],
    }  # fmt: skip
    datetime.strptime(done["settled_at"], "%Y-%m-%dT%H:%M:%SZ")
    capsys.readouterr()
    assert main(["attention", "--settled"]) == 0
    text = capsys.readouterr().out
    assert text.startswith("Marked as handled: 1\n") and GONE in text
    assert "operator: We dropped that rule." in text


def test_memory_stays_as_it_is(world: World) -> None:
    _missing(world)
    _nothing_stored(world)

    def rest() -> list[str]:
        return [line for line in world.store._conn.iterdump() if "attention_settled" not in line]

    files, before = tree_bytes(world.tmp_path / "summaries"), rest()
    for item in _items(world):
        _settle(world, item["ids"][0])
    assert _items(world) == []
    assert (tree_bytes(world.tmp_path / "summaries"), rest()) == (files, before)


def test_a_changed_text_brings_the_entry_back(world: World) -> None:
    _missing(world)
    _settle(world, "c_gone")
    world.store._conn.execute("UPDATE contributions SET content = 'Other.' WHERE id = 'c_gone'")
    assert [i["kind"] for i in _items(world)] == ["directive_missing"]


def test_a_directive_lost_a_second_time_comes_back(world: World) -> None:
    _missing(world)
    _settle(world, "c_gone")
    put_rules(world, "g_web", [rule("c_gone", GONE, "g_web")])
    assert _items(world) == []
    world.store._conn.execute(
        "INSERT INTO directive_drops (id, scope_id, directive_id, summary_version, path, "
        "created_at) VALUES ('dd_1', 'g_web', 'c_gone', 2, 'unexplained', '2099-01-01 00:00:00')"
    )
    world.store._conn.commit()
    put_rules(world, "g_web", [])
    assert [i["ids"] for i in _items(world)] == [["c_gone"]]


def test_a_run_of_declines_comes_back_only_with_a_new_decline(world: World) -> None:
    _declines(world)
    _settle(world, _items(world)[0]["ids"][0])
    world.store._conn.execute("UPDATE judgments SET created_at = '2026-01-01' WHERE id = 'j_c_0'")
    _note(world, "c_other", "Other.", decision="decline", session="s_2", at=_now())
    assert _items(world) == []
    _note(world, "c_3", "Try 3.", decision="decline", at=_now())
    assert [i["kind"] for i in _items(world)] == ["decline_run"]


def test_keep_withdrawn_does_what_the_console_does(root: Path) -> None:
    w = _withdrawn_world(root)
    try:
        (item,) = _items(w)
        _settle(w, item["ids"][0])
        acts = w.store.list_publication_acts(scope_id=item["scope_id"])
        (act,) = [a for a in acts if a.withdraws == item["ids"][0]]
        assert act.acknowledged and act.restored_by is None
    finally:
        w.close()


@pytest.mark.parametrize(
    ("item_id", "reason", "error"),
    [("c_nope", "x", attention.NothingToSettle), ("c_gone", "  ", ValueError)],
)
def test_an_unknown_id_and_an_empty_reason_are_refused(
    world: World, item_id: str, reason: str, error: type[Exception]
) -> None:
    _missing(world)
    with pytest.raises(error):
        _settle(world, item_id, reason)
    assert len(_items(world)) == 1
    _settle(world, "c_gone")
    with pytest.raises(attention.NothingToSettle):  # it is no longer on the list
        _settle(world, "c_gone")


async def test_a_settled_notice_still_reaches_the_next_session(tmp_path: Path) -> None:
    """Settling takes the entry off the list. The session that reads next is told all the same."""
    from tests.test_v124_s4_acks import _mod, _read, _retire, _rows

    mod = _mod(tmp_path)
    await _retire(mod)
    where: dict[str, Any] = {
        "record_store": mod._record_store,
        "summary_store": mod._summary_store,
        "fleet": FleetConfig.load(tmp_path / "fleet.yaml"),
        "config_path": None,
        "now": datetime.now(tz=UTC) + timedelta(hours=25),
    }

    def unread() -> dict[str, str]:
        items = attention.attention_items(**where)
        return {i["scope_id"]: i["ids"][0] for i in items if i["kind"] == "undelivered_notice"}

    assert "g_backend" in unread()
    for event_id in unread().values():
        attention.settle(event_id, reason="I told them.", **where)
    assert unread() == {} and _rows(mod) == []

    perspective = await _read(mod, "s_b1")
    assert "directive_retired" in [change["kind"] for change in perspective["input_changes"]]
    assert [row["session_id"] for row in _rows(mod)] == ["s_b1"]


# -- a fleet file that does not load --------------------------------------------------------------

BROKEN = {
    "a stratum that isn't there": "strata: []\nscopes:\n  - {id: g_x, name: X, stratum_id: NOPE}\n",
    "not YAML": "strata: [\nscopes: oops: no\n",
}


@pytest.mark.parametrize("text", BROKEN.values(), ids=list(BROKEN))
def test_a_fleet_file_that_does_not_load_is_listed_until_it_does(
    world: World, root: Path, capsys: pytest.CaptureFixture[str], text: str
) -> None:
    path = root / "fleet.yaml"
    good = path.read_text(encoding="utf-8")
    path.write_text(text, encoding="utf-8")

    capsys.readouterr()
    assert main(["attention", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    (item,) = report["items"]
    assert (item["kind"], item["group"], item["scope_id"]) == ("fleet_file", "fault", None)
    assert report["count"] == 1 and "\n" not in item["what"]
    assert "anything else that needs you isn't listed here" in item["why"]
    (action,) = item["actions"]
    assert str(path) in action["label"]

    check = shlex.split(action["cli"])[1:]
    assert main(check) == 1
    assert capsys.readouterr().err.strip()  # the check shows the details in the terminal
    for argv in (["attention", "--settled"], ["attention", "--scope", "g_web"]):
        assert main(argv) == 1  # both need the fleet

    path.write_text(good, encoding="utf-8")
    assert main(check) == 0
    capsys.readouterr()
    assert main(["attention"]) == 0
    assert capsys.readouterr().out == "Nothing needs you.\n"


def test_a_running_server_lists_the_fleet_file_beside_the_rest(world: World, root: Path) -> None:
    _missing(world)
    path = root / "fleet.yaml"
    good, stat = path.read_text(encoding="utf-8"), path.stat()
    with TestClient(create_app(settings=get_settings())) as http:

        def kinds(**params: str) -> list[str]:
            return [i["kind"] for i in http.get("/attention", params=params).json()["items"]]

        assert kinds() == ["directive_missing"]
        path.write_text(next(iter(BROKEN.values())), encoding="utf-8")
        assert sorted(kinds()) == ["directive_missing", "fleet_file"]
        assert kinds(scope="g_web") == ["directive_missing"]  # it is about the whole fleet
        item = next(i for i in http.get("/attention").json()["items"] if i["kind"] == "fleet_file")
        assert item["what"] == http.get("/scopes").json()["fleet_file_warning"]
        refused = http.post("/attention/fleet.yaml/settle", json={"reason": "no"})
        assert refused.status_code == 409
        assert item["actions"][0]["cli"] in refused.json()["detail"]

        path.unlink()
        gone = next(i for i in http.get("/attention").json()["items"] if i["kind"] == "fleet_file")
        assert "is missing" in gone["what"] and "Put the file back" in gone["actions"][0]["label"]
        path.write_text(good, encoding="utf-8")  # the very same file, put back
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert kinds() == ["directive_missing"]


SECRET = "sk-or-v1-0123456789abcdef"
#: a fleet file whose fault sits on a line that holds a value nobody should see served
LEAKY = {
    "YAML error on the secret's line": (
        f"strata: []\nscopes:\n  - id: g_x\n    note: {SECRET} : x: [\n"
    ),
    "fleet check naming the value": (
        "strata: [{id: s, name: S, ordinal: 0}]\nedges: []\n"
        f"scopes:\n  - {{id: g_x, name: X, stratum_id: {SECRET}}}\n"
    ),
}


@pytest.mark.parametrize("text", LEAKY.values(), ids=list(LEAKY))
def test_no_text_from_the_fleet_file_is_shown_or_served(
    world: World, root: Path, capsys: pytest.CaptureFixture[str], text: str
) -> None:
    """The entry names the check and the position only: not the file's text, from a YAML error,
    a fleet check or the running server's warning."""
    path = root / "fleet.yaml"
    with TestClient(create_app(settings=get_settings())) as http:
        assert http.get("/attention").status_code == 200  # the good fleet is loaded first
        path.write_text(text, encoding="utf-8")
        served = [http.get("/attention").text, http.get("/scopes").text]
    capsys.readouterr()
    assert main(["attention", "--json"]) == 0
    assert main(["attention"]) == 0
    shown = capsys.readouterr()
    for out in (*served, shown.out, shown.err):
        assert SECRET not in out
    assert "fleet_file" in served[0]
    if text.startswith("strata: []"):
        assert "line 4, column" in json.loads(served[0])["items"][0]["what"]


def test_an_ordinary_command_still_prints_the_whole_fleet_error(
    world: World, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """In the operator's terminal the details stay, as on e0b5556: only the attention entry and
    what is served are shortened."""
    (root / "fleet.yaml").write_text(
        "strata: [{id: s, name: S, ordinal: 0}]\nedges: []\n"
        "scopes:\n  - {id: g_x, name: X, stratum_id: NOPE}\n",
        encoding="utf-8",
    )
    capsys.readouterr()
    assert main(["scopes"]) == 1
    assert capsys.readouterr().err == (
        "Fleet config invalid [unknown_stratum_ref]: Scope 'g_x' references stratum 'NOPE' "
        "which is not defined in fleet.yaml.\n"
    )


def test_settling_needs_the_token_when_the_server_requires_one(world: World) -> None:
    _missing(world)
    token = "t" * 43
    served = protect_console(create_app(settings=get_settings()), token=token)
    with TestClient(served, base_url="http://127.0.0.1:8000") as http:
        item_id = next(
            i["ids"][0]
            for i in http.get("/attention", headers={"Authorization": f"Bearer {token}"}).json()[
                "items"
            ]
        )
        body = {"reason": "Known."}
        refused = http.post(f"/attention/{item_id}/settle", json=body)
        assert refused.status_code in (401, 403)
        assert _items(world)  # nothing was settled
        done = http.post(
            f"/attention/{item_id}/settle",
            json=body,
            headers={"Authorization": f"Bearer {token}"},
        )
        assert done.status_code == 200


# -- HTTP ----------------------------------------------------------------------------------------


def test_the_same_over_http(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _missing(world)
    _open_alert(world)
    alert_id = next(i["ids"][0] for i in _items(world) if i["kind"] == "alert")
    served = protect_console(create_app(settings=get_settings()))  # as `strata start` serves it
    with TestClient(served, base_url="http://127.0.0.1:8000") as http:

        def post(item_id: str, reason: str = "Known.", **kwargs: Any) -> Any:  # noqa: ANN401
            return http.post(f"/attention/{item_id}/settle", json={"reason": reason}, **kwargs)

        assert post("c_nope").status_code == 404
        assert post("c_gone", " ").status_code == 422
        refused = post(alert_id)
        assert refused.status_code == 409
        assert "strata operator alerts ack" in refused.json()["detail"]
        assert post("c_gone", headers={"Origin": "http://evil.example"}).status_code == 403
        assert http.get("/attention").json()["count"] == 2

        done = post("c_gone")
        assert done.status_code == 200 and done.json()["settled_by"] == "operator"
        assert http.get("/attention").json()["count"] == 1
        for scope, count in ((None, 1), ("g_web", 1), ("g_api", 0)):
            capsys.readouterr()
            argv = ["attention", "--settled", "--json", *(["--scope", scope] if scope else [])]
            assert main(argv) == 0
            printed = json.loads(capsys.readouterr().out)
            body = http.get(
                "/attention", params={"settled": "true", **({"scope": scope} if scope else {})}
            )
            assert body.json() == printed and printed["count"] == count
        assert http.get("/attention?settled=true&scope=g_nope").status_code == 404


# -- judge again ---------------------------------------------------------------------------------


def test_rejudge_gives_a_note_its_verdict_once(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _failed(world)
    client = _judge()
    monkeypatch.setattr(Settings, "build_judge_client", lambda _self: client)
    assert main(["operator", "rejudge", "c_failed"]) == 0
    assert "c_failed: decline" in capsys.readouterr().out
    calls = client.messages.create.call_count
    assert calls and world.store.get_judgment("c_failed").decision == "decline"
    assert main(["operator", "rejudge", "c_failed"]) == 0
    assert "already had its verdict: decline" in capsys.readouterr().out
    assert client.messages.create.call_count == calls


def test_a_judge_that_fails_again_leaves_the_note_waiting(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _failed(world)
    client = _judge(RuntimeError("down"))
    monkeypatch.setattr(Settings, "build_judge_client", lambda _self: client)
    assert main(["operator", "rejudge", "c_failed"]) == 1
    assert "The note stays pending" in capsys.readouterr().err
    assert world.store.get_judgment("c_failed") is None
    assert [i["kind"] for i in _items(world)] == ["judge_failed"]


def test_rejudge_refuses_what_the_mcp_tool_refuses(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["operator", "rejudge", "c_nope"]) == 1
    assert "no note 'c_nope'" in capsys.readouterr().err
    _note(world, "c_engine", "x")
    world.store._conn.execute(
        "UPDATE contributions SET subject = 'change-emission-failed' WHERE id = 'c_engine'"
    )
    world.store._conn.commit()
    assert main(["operator", "rejudge", "c_engine"]) == 1
    assert "does not judge engine notes" in capsys.readouterr().err


def test_rejudge_without_a_key_says_so(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _failed(world)
    monkeypatch.delenv("JUDGE_API_KEY")
    get_settings.cache_clear()
    assert main(["operator", "rejudge", "c_failed"]) == 1
    assert "JUDGE_API_KEY is not set" in capsys.readouterr().err
