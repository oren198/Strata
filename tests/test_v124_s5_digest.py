"""1.24.0 slice 5 (ADR 0020 D8): ``strata digest [--since DATE] [--json]`` — one read-only report
for the operator: what changed and who asked, what waits, declines, per-scope health, large
condense drops, and the metrics. Seeded from rows; nothing is judged."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from strata import digest
from strata.metrics import MetricEvent
from tests.v121_126_support import World, directive_answer

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
RETIRE = [{"op": "retire", "id": "c_tokens", "changed_circumstance": "No longer so."}]


@pytest.fixture
def world(tmp_path: Path):  # noqa: ANN201
    w = World(tmp_path, {"g_org": 1})
    yield w
    w.close()


def _at(w: World, kind: str, when: datetime) -> None:
    """Move every row of *kind* to *when* (the window tests seed old and new rows)."""
    w.store._conn.execute(  # noqa: SLF001
        "UPDATE metrics_events SET at = ? WHERE kind = ?",
        (when.strftime("%Y-%m-%d %H:%M:%S"), kind),
    )
    w.store._conn.commit()  # noqa: SLF001


def _emit(w: World, *events: MetricEvent) -> None:
    w.store.record_metric_events(list(events), retention_days=3650)


def _digest(w: World, **kw) -> dict:  # noqa: ANN003
    return digest.build_digest(w.store, w.fleet, w.summaries, now=NOW, **kw)


def _rule(requester: str, op: str, scope: str = "g_org", level: str = "own") -> MetricEvent:
    return MetricEvent(
        "rule_change",
        scope_id=scope,
        detail={"op": op, "requester": requester, "level": level, "contribution_id": "c_x"},
    )


# -- 1. what happened, by requester and level -----------------------------------------------------


def test_rule_changes_by_requester_and_level(world: World) -> None:
    _emit(
        world,
        _rule("g_org", "append"),
        _rule("g_org", "publish"),
        _rule("g_org", "retire"),
        _rule("g_web", "supersede", level="ancestor"),
        MetricEvent("directive_restored", scope_id="g_org", detail={"directive_id": "c_suite"}),
    )
    _at(world, "rule_change", NOW - timedelta(days=1))
    _at(world, "directive_restored", NOW - timedelta(days=1))
    report = _digest(world)
    rows = {(r["requester"], r["effective_level"]): r for r in report["rule_changes"]}
    org = rows[("g_org", "manual")]  # g_org has human_review 1
    assert (org["added"], org["retired"], org["superseded"], org["restored"]) == (2, 1, 0, 1)
    web = rows[("g_web", "auto")]
    assert (web["added"], web["retired"], web["superseded"], web["restored"]) == (0, 0, 1, 0)


# -- 2. open proposals and held items -------------------------------------------------------------


def test_open_proposals_held_items_and_escalated(world: World) -> None:
    held = world.propose(directive_answer(RETIRE), supersedes="c_tokens")
    report = _digest(world)
    open_items = report["open"]
    assert [h["id"] for h in open_items["held"]] == [held.contribution_id]
    assert open_items["held"][0]["kind"] == "judgment"
    assert open_items["judge_proposals"] == []
    assert open_items["escalated"] == []


# -- 3. declines routed to the operator -----------------------------------------------------------


def test_declines_in_the_window_are_listed(world: World) -> None:
    out = world.propose(
        {
            "decision": "decline",
            "reasoning": "Out of scope.",
            "directive_ops": [],
            "new_context": None,
        },
        classification="context",
    )
    report = _digest(world)
    (decline,) = report["declines"]
    assert decline["contribution_id"] == out.contribution_id
    assert decline["scope_id"] == "g_org" and "Out of scope" in decline["reason"]


# -- 4. the per-scope health table ----------------------------------------------------------------


def test_every_scope_has_a_health_row(world: World) -> None:
    report = _digest(world)
    assert set(report["health"]) == {"g_org", "g_web", "g_api"}
    row = report["health"]["g_org"]
    for key in (
        "last_success_age_seconds",
        "failures_since_success",
        "waiting",
        "context_words",
        "context_budget",
        "over_budget_hint",
        "memory_health_open",
        "partial_streak",
    ):
        assert key in row, key


def test_health_shows_failures_waiting_and_an_open_memory_health_item(world: World) -> None:
    world.propose(directive_answer([{"op": "append"}]))  # one success
    from strata.app import JudgeUnavailable
    from tests.v121_126_support import ScopeManager  # noqa: F401

    class _Boom:
        def judge(self, **_kw):  # noqa: ANN003, ANN201
            raise RuntimeError("the judge is unreachable")

    from strata.app import run_contribution
    from strata.record_store import ContributorRef

    for n in range(3):
        with pytest.raises(JudgeUnavailable):
            run_contribution(
                scope=world.fleet.get_scope("g_org"),
                stratum=world.fleet.strata[0],
                content=f"Another rule {n}.",
                proposed_classification="context",
                subject=None,
                supersedes=None,
                contributor=ContributorRef(scope_id="g_org", skill=None, session_id="s", ts="t"),
                fleet=world.fleet,
                record_store=world.store,
                summary_store=world.summaries,
                scope_manager=_Boom(),
                summary_max_words=500,
            )
    row = _digest(world)["health"]["g_org"]
    assert row["waiting"] == 3
    assert sum(row["failures_since_success"].values()) == 3
    assert row["memory_health_open"] is True


# -- 5. large condense drops ----------------------------------------------------------------------


def test_large_condense_drops_notice_restores_and_notice_holds(world: World) -> None:
    _emit(
        world,
        MetricEvent(
            "context_shrink",
            scope_id="g_org",
            detail={
                "old_words": 900,
                "new_words": 400,
                "drastic": False,
                "source": "condense",
                "dropped_note_ids": ["c_a", "c_b"],
            },
        ),
        MetricEvent(
            "context_shrink",
            scope_id="g_org",
            detail={"old_words": 900, "new_words": 100, "drastic": True},
        ),
        MetricEvent(
            "context_shrink",
            scope_id="g_org",
            detail={"old_words": 500, "new_words": 480, "drastic": False},  # not large: excluded
        ),
        MetricEvent("notice_restored", scope_id="g_org", detail={"lines": ["a notice"]}),
    )
    world.store.append_held_condense(
        scope_id="g_org",
        contribution_ids=["c_x"],
        new_context="x",
        lineage=[],
        dropped_note_ids=["c_n"],
        old_words=900,
        new_words=400,
        summary_version=1,
        reason="declared notice not yet acknowledged: c_n (not yet delivered to g_web)",
    )
    report = _digest(world)
    drops = report["condense_drops"]
    assert [(d["old_words"], d["new_words"]) for d in drops] == [(900, 400), (900, 100)]
    assert drops[0]["dropped_note_ids"] == ["c_a", "c_b"] and drops[1]["drastic"] is True
    assert report["notice_restored"] == 1
    assert [h["scope_id"] for h in report["notice_holds"]] == ["g_org"]


# -- 6. metrics -----------------------------------------------------------------------------------


def test_metrics_judge_usage_cap_hits_and_ack_deliveries(world: World) -> None:
    conn = sqlite3.connect(str(world.tmp_path / "strata.db"))
    for n, (inp, out) in enumerate([(100, 20), (300, 40)]):
        conn.execute(
            "INSERT INTO judge_usage (id, created_at, scope_id, call_kind, input_tokens, "
            "output_tokens) VALUES (?, ?, 'g_org', 'single', ?, ?)",
            (f"ju_{n}", (NOW - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"), inp, out),
        )
    conn.execute(
        "INSERT INTO judge_usage (id, created_at, scope_id, call_kind, input_tokens, "
        "output_tokens) VALUES ('ju_old', '2026-01-01 00:00:00', 'g_org', 'single', 9999, 9999)"
    )
    conn.commit()
    conn.close()
    _emit(world, MetricEvent("daily_token_cap_reached"), MetricEvent("daily_token_cap_reached"))
    _at(world, "daily_token_cap_reached", NOW - timedelta(days=2))
    world.store._conn.execute(  # noqa: SLF001
        "INSERT INTO notice_deliveries (change_event_id, session_id, delivered_at) "
        "VALUES ('ce_1', 's1', ?)",
        ((NOW - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),),
    )
    world.store._conn.commit()  # noqa: SLF001
    metrics = _digest(world)["metrics"]
    assert metrics["judge_usage"] == {"calls": 2, "input_tokens": 400, "output_tokens": 60}
    assert metrics["daily_cap_hits"] == 2
    assert metrics["ack_deliveries"] == 1


# -- the window -----------------------------------------------------------------------------------


def test_the_window_defaults_to_digest_days_and_since_overrides_it(world: World) -> None:
    _emit(world, _rule("g_org", "append"), _rule("g_org", "retire"))
    rows = world.store._conn.execute("SELECT id FROM metrics_events ORDER BY id").fetchall()  # noqa: SLF001
    world.store._conn.execute(  # noqa: SLF001
        "UPDATE metrics_events SET at = ? WHERE id = ?",
        ((NOW - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S"), rows[0]["id"]),
    )
    world.store._conn.execute(  # noqa: SLF001
        "UPDATE metrics_events SET at = ? WHERE id = ?",
        ((NOW - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S"), rows[1]["id"]),
    )
    world.store._conn.commit()  # noqa: SLF001

    def totals(report: dict) -> tuple[int, int]:
        return (
            sum(r["added"] for r in report["rule_changes"]),
            sum(r["retired"] for r in report["rule_changes"]),
        )

    default = _digest(world)
    assert default["window"]["days"] == 7 and totals(default) == (0, 1)  # the 10-day row is out
    wide = _digest(world, since="2026-12-01")
    assert totals(wide) == (1, 1) and wide["window"]["since"].startswith("2026-12-01")
    narrow = _digest(world, since="2026-12-19")
    assert totals(narrow) == (0, 0)


def test_digest_days_is_a_setting_with_a_default_and_an_override(
    world: World, tmp_path: Path
) -> None:
    from strata import memory_settings as ms

    assert (
        ms.REGISTRY["digest_days"].default == 7 and ms.REGISTRY["digest_days"].section == "digest"
    )
    cfg = tmp_path / "config.toml"
    cfg.write_text("[digest]\ndigest_days = 30\n", encoding="utf-8")
    assert _digest(world, config_path=cfg)["window"]["days"] == 30
    cfg.write_text("[digest]\ndigest_days = 0\n", encoding="utf-8")  # below the minimum: default
    assert _digest(world, config_path=cfg)["window"]["days"] == 7


# -- the text, JSON, empty window and read-only --------------------------------------------------


def test_the_json_round_trips(world: World) -> None:
    _emit(world, _rule("g_org", "append"))
    report = _digest(world)
    assert json.loads(json.dumps(report)) == report


def test_an_empty_window_says_so(tmp_path: Path) -> None:
    w = World(tmp_path)
    text = digest.format_digest(_digest(w))
    assert "Nothing changed in this window" in text
    assert "g_org" in text  # the health table is still there
    w.close()


def test_the_text_has_every_section(world: World) -> None:
    text = digest.format_digest(_digest(world))
    for heading in (
        "What changed",
        "Waiting for you",
        "Declines",
        "Scope health",
        "Large condense drops",
        "Metrics",
        "automation: ",
    ):
        assert heading in text, heading


def test_the_digest_is_read_only(world: World) -> None:
    """A store opened read-only still builds the digest: no write is attempted."""
    world.propose(directive_answer(RETIRE), supersedes="c_tokens")  # something to report
    world.store._conn.commit()  # noqa: SLF001
    world.store._conn.execute("PRAGMA query_only = ON")  # noqa: SLF001
    before = world.store._conn.total_changes  # noqa: SLF001
    digest.build_digest(world.store, world.fleet, world.summaries, now=NOW)
    digest.format_digest(digest.build_digest(world.store, world.fleet, world.summaries, now=NOW))
    assert world.store._conn.total_changes == before  # noqa: SLF001
    world.store._conn.execute("PRAGMA query_only = OFF")  # noqa: SLF001


def test_the_cli_prints_text_and_json(
    world: World,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from strata.__main__ import main
    from strata.settings import get_settings

    _emit(world, _rule("g_org", "append"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(tmp_path / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", str(tmp_path / "strata.db"))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(tmp_path / "summaries"))
    get_settings.cache_clear()
    assert main(["digest"]) == 0
    assert "What changed" in capsys.readouterr().out
    assert main(["digest", "--json", "--since", "2020-01-01"]) == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["window"]["since"].startswith("2020-01-01") and "rule_changes" in parsed
