"""1.24.1 S5: the eight derived metrics M1-M8, from rows the engine already records. Pinned on the
aged store (anchor PINNED, a 365-day window). No judge call, no write."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from strata import derived_metrics as dm
from strata import review_pass as rp
from strata.metrics import format_memory_report, memory_report
from strata.scope_manager import _LICENCE_REASON, _inherited_relation_note, ungiven_operator_reason
from tests.fixtures.aged_store import PINNED, AgedStore, build_aged_store
from tests.lost_directive_world import contributor

SCOPES = {"g_live", "g_quiet", "g_idle", "g_full"}


@pytest.fixture
def aged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    a = build_aged_store(tmp_path / "aged")
    a.env(monkeypatch)
    yield a
    a.close()


def _build(a: AgedStore, **kw) -> dict:  # noqa: ANN003
    return dm.build(
        a.store,
        since_days=365,
        now=PINNED,
        scopes=SCOPES,
        fleet=a.fleet,
        summaries=a.summaries,
        **kw,
    )


def test_m1_output_tokens_per_scope_split_by_outcome(aged: AgedStore) -> None:
    m1 = _build(aged)["m1_output_tokens"]
    assert m1 == {
        "g_live": {
            "truncated": {"n": 2, "p50": 4096, "p95": 8192, "max": 8192},
            "verdict": {"n": 12, "p50": 800, "p95": 800, "max": 800},
        }
    }


def test_m2_truncations_per_day_with_the_retry_result(aged: AgedStore) -> None:
    assert _build(aged)["m2_truncations"] == {
        "g_live": {"2026-12-17": {"truncated": 2, "recovered_on_retry": 0, "failed_twice": 1}}
    }


def test_m3_the_waiting_split(aged: AgedStore) -> None:
    def row(judge: int, refresh: int, never: int, notes: int) -> dict[str, int]:
        return {
            "judge_queue": judge,
            "refresh_queue": refresh,
            "never_judged_notices": never,
            "engine_notes": notes,
        }

    assert _build(aged)["m3_waiting"] == {
        "g_idle": row(0, 5, 0, 1),
        "g_live": row(3, 0, 0, 1),
        "g_quiet": row(0, 0, 2, 0),
    }


def test_m4_directives_admitted_present_retired_superseded_unexplained(aged: AgedStore) -> None:
    m4 = _build(aged)["m4_rules"]
    lost_ids = sum(
        len(f["item_ids"]) for f in rp.lost_rules(aged.store, aged.fleet, aged.summaries)
    )
    assert m4["scopes"]["g_live"] == {
        "admitted": 13, "in_summary": 3, "retired": 1, "lapsed": 0, "superseded": 1,
        "unexplained": lost_ids,
    }  # fmt: skip
    assert lost_ids == 8  # 3 distinct rules and 5 identical rows
    assert m4["scopes"]["g_full"] == {
        "admitted": 4,
        "in_summary": 4,
        "retired": 0,
        "lapsed": 0,
        "superseded": 0,
        "unexplained": 0,
    }
    assert m4["lost_rule_per_pass"] == []
    report = rp.run(aged.store, aged.fleet, aged.summaries, now=PINNED)
    over_time = _build(aged)["m4_rules"]["lost_rule_per_pass"]
    assert over_time == [{"pass_id": report["pass_id"], "lost_rules": 8}]


def _decline(a: AgedStore, notes: str) -> None:
    cid = a.store.append_contribution(
        scope_id="g_live", content=f"a note {notes[:12]}", proposed_classification="context",
        subject=None, supersedes=None, contributor=contributor("g_live"),
    ).id  # fmt: skip
    a.store.record_judgment(
        contribution_id=cid, decision="decline", judged_by="scope-manager", notes=notes
    )


def test_m5_declines_by_the_engines_own_tag_only(aged: AgedStore) -> None:
    base = _build(aged)["m5_declines"]["g_live"]
    assert base == {
        "contrary_to_rule": 0,
        "followed_rule_report": 0,
        "duplicate": 0,
        "attribution": 0,
        "relevance": 0,
        "other": 2,
    }
    own = {"inherited_id": "c_1", "origin": "g_arch", "verdict": "decline"}
    for notes in (
        "Some prose. " + _inherited_relation_note(own),
        "Some prose. " + _inherited_relation_note({**own, "verdict": "decline_unspecific"}),
        "Some prose. " + _inherited_relation_note({**own, "reason": _LICENCE_REASON}),
        ungiven_operator_reason(["op_1cc74bffa148495b"]),
        "The note says nobody spoke. [declined (manufactured attribution)]",
        "[declined (names fleet authority, not the contributor's own)]",
        "A decline whose words mention contrary to a rule but carry no engine tag.",
    ):
        _decline(aged, notes)
    got = _build(aged)["m5_declines"]["g_live"]
    assert got == {
        "contrary_to_rule": 2, "followed_rule_report": 1, "duplicate": 1, "attribution": 2,
        "relevance": 0, "other": 3,
    }  # fmt: skip


def test_a_followed_rule_report_is_its_own_class_not_contrary_to_rule(aged: AgedStore) -> None:
    _decline(aged, "[Declined: a report of following or departing from c_1 (g_arch) must name x]")
    got = _build(aged)["m5_declines"]["g_live"]
    assert (got["followed_rule_report"], got["contrary_to_rule"]) == (1, 0)


def test_m5_classifies_every_tag_form_the_engine_appends() -> None:
    contrary = "[Declined: contrary to inherited directive c_1 (g_arch). A practice ...]"
    refused = "[Refused: contrary to inherited directive c_1 (g_arch). A scope can't ...]"
    forms = {
        contrary: "contrary_to_rule",
        refused: "contrary_to_rule",
        "[Declined: c_1 is this scope's own directive. To change it, supersede or retire it.]": (
            "contrary_to_rule"
        ),
        "[Declined: a report of following or departing from c_1 (g_arch) must name ...]": (
            "followed_rule_report"
        ),
        "[declined (names fleet authority, not the contributor's own)]": "attribution",
        "[declined (span not verbatim)]": "attribution",
        "[Dropped amendment op(s), not applied: x.]": "other",
        "[Held: x]": "other",
        None: "other",
        "": "other",
    }
    assert {k: dm.decline_class(k) for k in forms} == forms


def test_m6_latency_and_failure_classes_per_scope_per_day(aged: AgedStore) -> None:
    m6 = _build(aged)["m6_latency"]["g_live"]
    assert m6["2026-12-17"] == {
        "latency_ms": {"p50": 2048, "p95": 4096}, "failures": {"JudgeOutputTruncated": 2},
    }  # fmt: skip
    assert m6["2026-11-10"]["failures"] == {
        "AuthenticationError": 1, "ContextLossHold": 1, "RateLimitError": 1, "ValueError": 1,
    }  # fmt: skip


def test_m7_alert_noise_per_trigger(aged: AgedStore) -> None:
    assert _build(aged)["m7_alerts"] == {
        "no_success_hours": {"opened": 3, "closed": 0, "repeats": 16, "acked": 0}
    }


def test_m8_review_findings_per_pass_open_versus_dismissed(aged: AgedStore) -> None:
    report = rp.run(aged.store, aged.fleet, aged.summaries, now=PINNED)
    expected: dict[str, int] = {}
    for f in report["findings"]:
        key = f"{f['kind']}/{f['scope_id'] or 'fleet'}"
        expected[key] = expected.get(key, 0) + 1
    got = _build(aged)["m8_findings"][report["pass_id"]]
    assert {k: v["open"] for k, v in got.items()} == expected
    assert all(v["dismissed"] == 0 for v in got.values())
    rid = aged.store._conn.execute(  # noqa: SLF001
        "SELECT id FROM review_reports WHERE recipient_scope = 'operator' AND kind = 'lost_rule'"
    ).fetchone()[0]
    assert rp.dismiss_report(aged.store, rid, reason="seen")
    after = _build(aged)["m8_findings"][report["pass_id"]]
    assert sum(v["dismissed"] for v in after.values()) == 1


def test_the_window_and_scope_filters(aged: AgedStore) -> None:
    short = dm.build(aged.store, since_days=3, now=PINNED, scopes=SCOPES)
    assert (
        short["m1_output_tokens"]["g_live"]["truncated"]["n"] == 2
    )  # the cut-offs are 70-71 hours old
    assert "verdict" not in short["m1_output_tokens"]["g_live"]
    assert "m4_rules" not in short  # no fleet / summaries given
    only = dm.build(aged.store, since_days=365, now=PINNED, scope_id="g_idle", scopes=SCOPES)
    assert set(only["m3_waiting"]) == {"g_idle"} and only["m1_output_tokens"] == {}


def test_nothing_is_written(aged: AgedStore) -> None:
    conn = aged.store._conn  # noqa: SLF001
    conn.commit()
    conn.execute("PRAGMA query_only = ON")
    before = conn.total_changes
    _build(aged)
    report = memory_report(
        aged.store, since_days=365, now=PINNED, fleet=aged.fleet, summaries=aged.summaries
    )
    format_memory_report(report)
    assert conn.total_changes == before
    conn.execute("PRAGMA query_only = OFF")


def test_stats_memory_and_the_digest_show_them(
    aged: AgedStore, capsys: pytest.CaptureFixture[str]
) -> None:
    from strata.__main__ import main  # noqa: PLC0415

    capsys.readouterr()
    assert main(["stats", "memory", "--json", "--since", "365"]) == 0
    stats = json.loads(capsys.readouterr().out)
    assert set(stats["derived"]) == {f"m{n}_{k}" for n, k in (
        (1, "output_tokens"), (2, "truncations"), (3, "waiting"), (4, "rules"), (5, "declines"),
        (6, "latency"), (7, "alerts"), (8, "findings"))}  # fmt: skip
    assert "g_gone" not in json.dumps(stats["derived"])  # scopes outside fleet.yaml are not listed
    assert main(["stats", "memory", "--since", "365"]) == 0
    text = capsys.readouterr().out
    assert "Judge metrics" in text and all(f"M{n} " in text for n in range(1, 9))
    # one line says "refresh queue" (the S2 stats line); the M3 block must not add a second
    assert sum("refresh queue" in ln.lower() for ln in text.splitlines()) == 1
    assert main(["digest", "--json", "--since", "2020-01-01"]) == 0
    digest = json.loads(capsys.readouterr().out)
    assert "m5_declines" in digest["judge_metrics"] and "g_gone" not in json.dumps(
        digest["judge_metrics"]
    )
    assert main(["digest", "--since", "2020-01-01"]) == 0
    assert "Judge metrics" in capsys.readouterr().out


def test_the_anchor_is_a_fixed_date() -> None:
    assert datetime(2026, 12, 20, 12, 0, tzinfo=UTC) == PINNED
