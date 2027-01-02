"""#319: what the engine records about a review pass, and the routes the Console reads.

The judge is the real ``ScopeManager`` over a scripted client; no judge is called."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from strata import review_pass as rp
from strata.app import create_app
from strata.console_guard import protect_console
from strata.judge_usage import metered_messages_create
from strata.operator import operator_publish, operator_retire
from strata.record_store import ContributorRef
from strata.report_kinds import REPORT_KINDS
from strata.scope_manager import ScopeManager
from strata.settings import get_settings
from tests.test_126_s8_actions import _env
from tests.test_1241_review_pass import _judgments
from tests.v121_126_support import World
from tests.v124_s7_support import seed_siblings

URL = "http://127.0.0.1:8000"
SRC = str(Path(__file__).resolve().parents[1] / "src")
CONFIG = 'db = "strata.db"\nfleet_yaml = "fleet.yaml"\nsummaries_dir = "summaries"\n'


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    (tmp_path / ".strata").mkdir()
    (tmp_path / ".strata" / "config.toml").write_text(CONFIG, encoding="utf-8")
    w = World(tmp_path)
    _env(monkeypatch, tmp_path, tmp_path / "fleet.yaml", str(tmp_path / "strata.db"),
         str(tmp_path / "summaries"))  # fmt: skip
    yield w
    w.close()
    get_settings.cache_clear()


@pytest.fixture
def http(world: World) -> Iterator[TestClient]:
    with TestClient(protect_console(create_app()), base_url=URL) as client:
        yield client


@pytest.fixture
def config(world: World) -> Path:
    return world.tmp_path / ".strata" / "config.toml"


def _response(findings: list[dict], tokens: tuple[int, int] = (100, 10)) -> SimpleNamespace:
    block = SimpleNamespace(
        type="tool_use", name="submit_review_findings", input={"findings": findings}
    )
    usage = SimpleNamespace(input_tokens=tokens[0], output_tokens=tokens[1])
    return SimpleNamespace(content=[block], stop_reason="tool_use", model="scripted", usage=usage)


def _judge(
    found: dict[str, list[str]] | None = None,
    *,
    fail: tuple[str, ...] = (),
    during: Any = None,
) -> ScopeManager:
    """Reports *found* (scope id to item ids), one finding per id; raises for those in *fail*."""

    def create(**request: Any) -> SimpleNamespace:
        message = request["messages"][0]["content"]
        scope = next(s for s in ("g_org", "g_web", "g_api") if f"(id={s})" in message)
        if during:
            during()
        if scope in fail:
            raise RuntimeError("the judge is down")
        return _response(
            [
                {"kind": "stale_directive", "item_ids": [i], "reason": f"{i} is old."}
                if isinstance(i, str)
                else {"kind": "contradiction", "item_ids": i, "reason": "They clash."}
                for i in (found or {}).get(scope, [])
            ]
        )

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    return ScopeManager(client=client, model="scripted")


def _run(w: World, judge: ScopeManager | None, **kw: Any) -> dict:
    report = rp.run(w.store, w.fleet, w.summaries, judge=judge, **kw)
    assert report["pass_id"], report
    return report


def _passes(http: TestClient, **params: Any) -> dict:
    answer = http.get("/review-pass/passes", params=params)
    assert answer.status_code == 200, answer.text
    return answer.json()


def _findings(http: TestClient, **params: Any) -> dict:
    answer = http.get("/review-pass/findings", params=params)
    assert answer.status_code == 200, answer.text
    return answer.json()


def _by_item(http: TestClient, **params: Any) -> dict[str, dict]:
    return {f["items"][0]["id"]: f for f in _findings(http, **params)["findings"]}


def _needs_you(http: TestClient, kind: str) -> list[dict]:
    return [i for i in http.get("/attention").json()["items"] if i["kind"] == kind]


# -- what a pass records --------------------------------------------------------------------------


def test_counter_manual_and_no_judge_passes_record_how_they_started(
    world: World, http: TestClient, config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[str] = []
    monkeypatch.setattr(rp, "spawn_detached", lambda pass_id, **_kw: started.append(pass_id))
    config.write_text(CONFIG + "[review_pass]\nenabled = true\nevery = 10\n", encoding="utf-8")
    # the helper writes into the scope g_live, which only the record needs to know
    _judgments(world.store, 23, "datetime('now')")
    rp.maybe_trigger(world.store, config_path=config)
    _run(world, _judge(), trigger="counter", pass_id=started[0])
    _run(world, _judge())
    _run(world, None)

    no_judge, manual, counter = _passes(http)["passes"]

    how = ("trigger", "at_decision", "no_judge", "judge_calls")
    assert [[p[k] for k in how] for p in (counter, manual, no_judge)] == [
        ["counter", 20, False, 3],
        ["manual", None, False, 3],
        ["manual", None, True, 0],
    ]
    assert no_judge["tokens"] == {"input": 0, "output": 0}
    assert [s["skip_reason"] for s in no_judge["scopes"]] == ["none"] * 3
    assert counter["stopped_early"] is False and counter["coverage"] == {"covered": 3, "total": 3}


def test_a_capped_pass_and_a_failed_call_record_why_each_scope_was_skipped(
    world: World, http: TestClient
) -> None:
    _run(world, _judge(), max_judge_calls=1)
    _run(world, _judge(fail=("g_web",)))

    failed, capped = _passes(http)["passes"]

    assert {s["scope_id"]: s["skip_reason"] for s in capped["scopes"]} == {
        "g_org": "none",
        "g_web": "cap_reached",
        "g_api": "cap_reached",
    }
    assert capped["coverage"] == {"covered": 1, "total": 3}
    assert {s["scope_id"]: s["skip_reason"] for s in failed["scopes"]} == {
        "g_org": "none",
        "g_web": "judge_failed",
        "g_api": "none",
    }
    assert "the judge is down" in failed["error"] and failed["stopped_early"] is False


def test_a_pass_whose_process_is_gone_shows_no_counts(world: World, http: TestClient) -> None:
    rp.claim_pass(world.store, trigger="manual", pid=2**22 + 1)

    (gone,) = _passes(http)["passes"]

    assert gone["stopped_early"] is True and gone["running"] is False
    assert (gone["scopes"], gone["findings"], gone["judge_calls"]) == (None, None, None)
    assert (gone["tokens"], gone["tokens_note"]) == (None, "not recorded")
    assert http.get("/review-pass").json()["running"] is None


def test_tokens_are_the_passes_own_calls_and_nothing_else(world: World, http: TestClient) -> None:
    def another_call(tool: str) -> None:
        client = SimpleNamespace(
            messages=SimpleNamespace(create=lambda **_kw: _response([], (7000, 700)))
        )
        request = {
            "model": "scripted",
            "max_tokens": 10,
            "messages": [{"role": "user", "content": "x"}],
            "tools": [{"name": tool}],
            "tool_choice": {"type": "tool", "name": tool},
        }
        metered_messages_create(client, request, provider=None)

    def during() -> None:  # other judge calls inside the pass's time window
        for tool in ("submit_judgment", "submit_review_findings"):
            other = threading.Thread(target=another_call, args=(tool,))
            other.start()
            other.join()

    mine = _run(world, _judge(during=during))["pass_id"]
    another_call("submit_review_findings")

    (shown,) = _passes(http)["passes"]
    assert shown["tokens"] == {"input": 300, "output": 30}
    rows = world.store._conn.execute(  # noqa: SLF001
        "SELECT p.pass_id, COUNT(*) FROM judge_usage u LEFT JOIN review_pass_usage p "
        "ON p.usage_id = u.id GROUP BY p.pass_id ORDER BY p.pass_id"
    ).fetchall()
    assert [tuple(r) for r in rows] == [(None, 7), (mine, 3)]


# -- the routes -----------------------------------------------------------------------------------


def test_status_passes_and_findings_answer_with_the_engines_own_output_and_page(
    world: World, http: TestClient
) -> None:
    ids = [_run(world, _judge({"g_org": ["c_suite", "c_tokens"]}))["pass_id"] for _ in range(3)]

    status = http.get("/review-pass").json()
    first = _passes(http, limit=2)
    second = _passes(http, limit=2, before=first["next_before"])

    assert (status["enabled"], status["next_pass_at_decision"], status["running"]) == (
        False, None, None,
    )  # fmt: skip
    assert status["last_pass"]["id"] == ids[2] and status["every"] == 100
    assert [p["id"] for p in first["passes"] + second["passes"]] == ids[::-1]
    assert (first["total"], second["next_before"]) == (3, None)

    page = _findings(http, **{"pass": ids[0], "limit": 1})
    rest = _findings(http, **{"pass": ids[0], "limit": 1, "before": page["next_before"]})
    assert page["counts"] == {"open": 2, "acted": 0, "dismissed": 0, "suppressed": 0, "all": 2}
    assert {page["findings"][0]["items"][0]["id"], rest["findings"][0]["items"][0]["id"]} == {
        "c_suite",
        "c_tokens",
    }
    assert rest["next_before"] is None
    assert page["findings"][0]["scope_id"] == "g_org" and page["findings"][0]["reason"]
    assert _findings(http, state="open")["counts"]["all"] == 6
    assert _findings(http, state="dismissed")["findings"] == []
    assert http.get("/review-pass/passes", params={"before": "rp_no"}).status_code == 422
    assert http.get("/review-pass/findings", params={"before": "rr_no"}).status_code == 422


def test_findings_filter_by_kind_and_each_filter_is_counted_under_the_other(
    world: World, http: TestClient
) -> None:
    first = _run(world, _judge({"g_org": ["c_suite", "c_tokens"]}))["pass_id"]
    for item_id in ("c_old", "c_older"):
        rp.add_operator_report(world.store, first, "stuck_item", [item_id], "g_org", "Waiting.")
    stuck = _findings(http, kind="stuck_item")["findings"]
    assert http.post(
        f"/review-pass/findings/{stuck[0]['id']}/dismiss", json={"reason": "No."}
    ).status_code == 200  # fmt: skip

    everything = _findings(http)
    page = _findings(http, kind="stuck_item", state="open", limit=1)

    assert everything["kind_counts"] == {
        "lost_rule": 0, "stuck_item": 2, "expiry_passed": 0, "contradiction": 0,
        "stale_directive": 2, "stale_attribution": 0, "sibling_clash": 0, "list_hit": 0, "all": 4,
    }  # fmt: skip
    assert [f["kind"] for f in page["findings"]] == ["stuck_item"] and page["next_before"] is None
    # the states under the kind filter, the kinds under the state filter
    assert (page["counts"]["open"], page["counts"]["dismissed"], page["counts"]["all"]) == (1, 1, 2)
    kinds = page["kind_counts"]
    assert (kinds["stuck_item"], kinds["stale_directive"], kinds["all"]) == (1, 2, 3)

    one = _findings(http, kind="stale_directive", limit=1)
    two = _findings(http, kind="stale_directive", limit=1, before=one["next_before"])
    assert [f["kind"] for f in one["findings"] + two["findings"]] == ["stale_directive"] * 2
    assert two["next_before"] is None
    assert _findings(http, **{"pass": "rp_no"})["kind_counts"]["all"] == 0
    assert http.get("/review-pass/findings", params={"kind": "nonsense"}).status_code == 422


def test_every_kind_a_report_can_have_is_filterable_and_counted(
    world: World, http: TestClient
) -> None:
    for kind in REPORT_KINDS:
        rp.add_operator_report(world.store, "rp_x", kind, [f"c_{kind}"], "g_org", "Why.")

    for kind in REPORT_KINDS:
        page = _findings(http, kind=kind)
        assert [f["kind"] for f in page["findings"]] == [kind], kind
        assert page["kind_counts"][kind] == 1
    assert _findings(http)["kind_counts"]["all"] == len(REPORT_KINDS)
    with pytest.raises(ValueError, match="unknown review report kind"):
        rp.add_operator_report(world.store, "rp_x", "new_kind", ["c_1"], "g_org", "Why.")


def test_what_a_pass_writes_for_a_sibling_clash_is_filterable_and_counted(
    world: World, http: TestClient
) -> None:
    seed_siblings(world)
    _run(world, _judge({"g_web": [["r_web", "r_api", "c_tokens"]]}))
    written = {
        r[0]
        for r in world.store._conn.execute("SELECT kind FROM review_reports")  # noqa: SLF001
    }

    assert "sibling_clash" in written and written <= set(REPORT_KINDS)
    for kind in written:
        assert kind in _findings(http, kind=kind)["kind_counts"], kind
    # the parent gets the sibling_clash copy; the operator's finding of it is a contradiction
    assert _findings(http, kind="contradiction")["kind_counts"]["contradiction"] == 1
    assert _findings(http, kind="sibling_clash")["findings"] == []


def test_run_says_the_expected_calls_and_starts_only_with_confirm(
    world: World, http: TestClient, config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config.write_text(CONFIG + "[review_pass]\nmax_judge_calls = 2\n", encoding="utf-8")
    spawned: list[tuple[str, dict]] = []
    monkeypatch.setattr(rp, "spawn_detached", lambda pass_id, **kw: spawned.append((pass_id, kw)))

    asked = http.post("/review-pass/run", json={"no_judge": False}).json()

    assert asked == {
        "started": False,
        "expected_calls": 2,
        "scopes": 3,
        "scopes_skipped": 1,
        "max_judge_calls": 2,
        "no_judge": False,
    }
    assert http.post("/review-pass/run", json={"no_judge": True}).json()["expected_calls"] == 0
    assert spawned == [] and _passes(http)["total"] == 0

    started = http.post("/review-pass/run", json={"confirm": True}).json()

    assert spawned == [(started["pass_id"], {"trigger": "manual", "no_judge": False})]
    assert http.get("/review-pass").json()["running"]["id"] == started["pass_id"]
    assert http.post("/review-pass/run", json={"confirm": True}).status_code == 409


def test_run_without_the_judge_runs_a_real_pass_in_its_own_process(
    world: World, http: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHONPATH", SRC + os.pathsep + os.environ.get("PYTHONPATH", ""))
    started = http.post("/review-pass/run", json={"no_judge": True, "confirm": True}).json()

    end = time.monotonic() + 60
    while (shown := _passes(http)["passes"][0])["running"] and time.monotonic() < end:
        time.sleep(0.1)

    assert shown["id"] == started["pass_id"] and shown["running"] is False, shown
    assert (shown["no_judge"], shown["judge_calls"], shown["error"]) == (True, 0, None)
    assert shown["coverage"] == {"covered": 3, "total": 3}


def test_the_settings_are_saved_together_with_an_act_for_the_switch(
    world: World, http: TestClient, config: Path
) -> None:
    def acts() -> list[str]:
        rows = world.store._conn.execute("SELECT action FROM review_pass_acts ORDER BY rowid")  # noqa: SLF001
        return [r[0] for r in rows]

    body = {"enabled": True, "every": 5, "max_judge_calls": 2, "alert_review_findings": False}
    saved = http.post("/review-pass/settings", json=body)

    assert saved.status_code == 200, saved.text
    assert {k: saved.json()[k] for k in body} == body and acts() == ["enable"]
    assert http.post("/review-pass/settings", json={"enabled": True}).status_code == 200
    assert acts() == ["enable"]

    before = config.read_bytes()
    refused = http.post("/review-pass/settings", json={"enabled": False, "every": 0})
    assert refused.status_code == 400 and config.read_bytes() == before and acts() == ["enable"]
    assert http.post("/review-pass/settings", json={}).status_code == 400

    assert http.post("/review-pass/settings", json={"enabled": False}).status_code == 200
    assert acts() == ["enable", "disable"]


WRITES = (
    ("/review-pass/run", {"confirm": True, "no_judge": True}),
    ("/review-pass/settings", {"enabled": True}),
    ("/review-pass/findings/{id}/dismiss", {"reason": "No."}),
)


@pytest.mark.parametrize(("path", "body"), WRITES)
def test_the_writes_refuse_an_actor_field(
    world: World, http: TestClient, config: Path, path: str, body: dict
) -> None:
    _run(world, _judge({"g_org": ["c_suite"]}))
    path = path.format(id=_findings(http)["findings"][0]["id"])

    for answer in (
        http.post(path, json={**body, "actor": "g_web"}),
        http.post(path, json=body, params={"as_scope": "g_web"}),
    ):
        assert answer.status_code == 400 and "operator-only" in answer.text, answer.text

    assert config.read_text(encoding="utf-8") == CONFIG and _passes(http)["total"] == 1
    assert _findings(http)["counts"]["open"] == 1


def test_every_route_needs_the_operators_token(world: World) -> None:
    with TestClient(protect_console(create_app(), token="t0ken"), base_url=URL) as client:
        for path, body in WRITES:
            assert client.post(path.format(id="rr_1"), json=body).status_code == 401
        for path in ("/review-pass", "/review-pass/passes", "/review-pass/findings"):
            assert client.get(path).status_code == 401
            ok = client.get(path, headers={"Authorization": "Bearer t0ken"})
            assert ok.status_code == 200, ok.text


# -- acted on -------------------------------------------------------------------------------------


def test_acted_on_comes_only_from_recorded_acts(world: World, http: TestClient) -> None:
    _run(world, _judge({"g_org": ["c_suite", "c_tokens"]}))
    untouched = _by_item(http)
    assert {(f["state"], f["acted_on"], f["acted_on_note"]) for f in untouched.values()} == {
        ("open", None, "not recorded")
    }

    # memory changes with no recorded act: nothing is claimed
    summary = world.summaries.read("g_org")
    summary.directives = [d for d in summary.directives if d.id != "c_tokens"]
    world.summaries.write("g_org", summary)
    assert _by_item(http)["c_tokens"]["acted_on"] is None
    summary.directives += [d for d in _rules(world) if d.id == "c_tokens"]

    operator_retire(
        "g_org", "c_suite", "Gone.", fleet=world.fleet, record_store=world.store,
        summary_store=world.summaries,
    )  # fmt: skip

    after = _by_item(http)
    assert after["c_suite"]["state"] == "acted"
    assert after["c_suite"]["acted_on"]["kind"] == "retire" and after["c_suite"]["acted_on"]["at"]
    assert (after["c_tokens"]["state"], after["c_tokens"]["acted_on"]) == ("open", None)
    assert _findings(http, state="acted")["counts"]["acted"] == 1
    # a finding filed after the act is not settled by it
    world.store._conn.execute(  # noqa: SLF001
        "UPDATE retirements SET created_at = datetime('now', '-1 day')"
    )
    world.store._conn.commit()  # noqa: SLF001
    assert _by_item(http)["c_suite"]["acted_on"] is None


def _rules(w: World) -> list[Any]:
    from strata.summary_store import Directive  # noqa: PLC0415

    return [Directive(id="c_tokens", content="t", source_scope_id="g_org", created_at="2026-10-01")]


def test_an_agents_replacement_and_a_suppressed_repeat_are_read_from_the_record(
    world: World, http: TestClient
) -> None:
    conn = world.store._conn  # noqa: SLF001
    for rule_id in ("c_suite", "c_tokens"):
        conn.execute(
            "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
            "contributor_scope_id, contributor_session_id, contributor_ts) "
            "VALUES (?, 'g_org', ?, 'directive', 'g_org', 's', 't')", (rule_id, rule_id),
        )  # fmt: skip
    _run(world, _judge({"g_org": ["c_suite", "c_tokens"]}))
    new = world.store.append_contribution(
        scope_id="g_org", content="Run it twice.", proposed_classification="directive",
        subject=None, supersedes="c_suite",
        contributor=ContributorRef(scope_id="g_org", skill=None, session_id="s", ts="t"),
    )  # fmt: skip
    assert _by_item(http)["c_suite"]["acted_on"] is None  # proposed, not accepted
    world.store.record_judgment(
        contribution_id=new.id, decision="accept_as_directive", judged_by="m"
    )
    assert _by_item(http)["c_suite"]["acted_on"]["kind"] == "replace"

    dismissed = _by_item(http)["c_tokens"]["id"]
    assert (
        http.post(f"/review-pass/findings/{dismissed}/dismiss", json={"reason": "No."}).status_code
        == 200
    )
    second = _run(world, _judge({"g_org": ["c_tokens"]}))["pass_id"]

    (repeat,) = _findings(http, **{"pass": second, "state": "suppressed"})["findings"]
    assert repeat["acted_on"]["kind"] == "suppress"
    assert _findings(http, **{"pass": second})["counts"]["suppressed"] == 1
    assert _passes(http)["passes"][0]["not_raised_again"] == 1


# -- one report, two places -----------------------------------------------------------------------


def _about_my_directive(world: World) -> str:
    """Two passes report the same thing about a directive the operator set."""
    mine = operator_publish(
        "g_org", "The door stays shut.", None, record_store=world.store,
        summaries_dir=world.summaries.summaries_dir, fleet=world.fleet,
    ).id  # fmt: skip
    for pass_id in ("rp_one", "rp_two"):
        rp.add_operator_report(world.store, pass_id, "stale_directive", [mine], "g_org", "Old.")
    return mine


def test_dismissing_a_finding_settles_the_needs_you_entry(world: World, http: TestClient) -> None:
    _about_my_directive(world)
    (entry,) = _needs_you(http, "review_report")
    newest, older = _findings(http)["findings"]

    answer = http.post(f"/review-pass/findings/{older['id']}/dismiss", json={"reason": "No."})

    assert answer.status_code == 200, answer.text
    assert _needs_you(http, "review_report") == []
    assert [f["state"] for f in _findings(http)["findings"]] == ["dismissed", "dismissed"]
    again = http.post(f"/review-pass/findings/{newest['id']}/dismiss", json={"reason": "No."})
    assert again.status_code == 409
    missing = http.post("/review-pass/findings/rr_no/dismiss", json={"reason": "No."})
    assert missing.status_code == 404


def test_dismissing_the_needs_you_entry_settles_the_finding(world: World, http: TestClient) -> None:
    _about_my_directive(world)
    (entry,) = _needs_you(http, "review_report")

    done = http.post(
        "/attention/act",
        json={"fingerprint": entry["fingerprint"], "action": "dismiss_report", "reason": "No."},
    )

    assert done.status_code == 200, done.text
    found = _findings(http)["findings"]
    assert [(f["state"], f["acted_on"]["kind"]) for f in found] == [("dismissed", "dismiss")] * 2
    assert "No." in [f["dismissed_reason"] for f in found]


def test_retiring_from_needs_you_shows_the_finding_as_acted_on(
    world: World, http: TestClient
) -> None:
    _about_my_directive(world)
    (entry,) = _needs_you(http, "review_report")

    done = http.post(
        "/attention/act",
        json={"fingerprint": entry["fingerprint"], "action": "retire_item", "reason": "Gone."},
    )

    assert done.status_code == 200, done.text
    assert {(f["state"], f["acted_on"]["kind"]) for f in _findings(http)["findings"]} == {
        ("acted", "retire")
    }
