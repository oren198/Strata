"""Slice 6 (ADR 0020 D3, CEO additions): the pass's cost (judge_usage kind ``review_pass``) and its
findings by kind and scope appear in ``strata digest`` (text and JSON), with no cap; the operator is
alerted when a pass has at least one finding (``alert_review_findings``, default true)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from strata import alerts, digest, memory_settings, review_pass
from tests.v124_s7_support import (
    FakeJudge,
    World,
    add_directive_row,
    seed_siblings,
    write_config_file,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    world = World(tmp_path)
    seed_siblings(world)
    monkeypatch.chdir(tmp_path)
    yield world
    alerts.wait_for_commands()
    world.close()


def _seed_usage(w: World) -> None:
    conn = sqlite3.connect(str(w.tmp_path / "strata.db"))
    for n, (inp, out) in enumerate([(1000, 100), (2000, 300)]):
        conn.execute(
            "INSERT INTO judge_usage (id, created_at, scope_id, call_kind, input_tokens, "
            "output_tokens) VALUES (?, '2026-12-19 10:00:00', 'g_web', 'review_pass', ?, ?)",
            (f"ju_rp{n}", inp, out),
        )
    conn.execute(  # a non-review call: not counted as the pass's cost
        "INSERT INTO judge_usage (id, created_at, scope_id, call_kind, input_tokens, "
        "output_tokens) VALUES ('ju_o', '2026-12-19 10:00:00', 'g_web', 'judgment', 500, 50)"
    )
    conn.commit()
    conn.close()


def _pass_with_findings(w: World) -> dict:
    if not w.store._conn.execute("SELECT 1 FROM contributions WHERE id = 'c_lost'").fetchone():  # noqa: SLF001
        add_directive_row(w, "c_lost", "g_org")
    finding = [{"kind": "contradiction", "item_ids": ["r_web", "c_suite"], "reason": "waives it"}]
    return review_pass.run(
        w.store, w.fleet, w.summaries, judge=FakeJudge({"g_web": finding}), now=NOW
    )


def test_the_digest_shows_the_passs_cost_and_findings_by_kind_and_scope(w: World) -> None:
    _seed_usage(w)
    _pass_with_findings(w)
    section = digest.build_digest(w.store, w.fleet, w.summaries, now=NOW)["review_pass"]
    assert section["cost"] == {"calls": 2, "input_tokens": 3000, "output_tokens": 400}
    assert section["passes"] == 1
    assert section["findings_by_kind"] == {"contradiction": 1, "lost_rule": 1}
    assert section["findings_by_scope"] == {"g_org": 1, "g_web": 1}
    assert {"kind": "lost_rule", "scope_id": "g_org", "count": 1} in section["by_kind_scope"]


def test_the_text_digest_has_a_review_pass_section(w: World) -> None:
    _seed_usage(w)
    _pass_with_findings(w)
    text = digest.format_digest(digest.build_digest(w.store, w.fleet, w.summaries, now=NOW))
    assert "Review pass" in text
    assert "3000" in text and "lost_rule" in text and "contradiction" in text and "g_web" in text


def test_the_json_digest_round_trips_with_the_section(w: World) -> None:
    _pass_with_findings(w)
    report = digest.build_digest(w.store, w.fleet, w.summaries, now=NOW)
    assert json.loads(json.dumps(report)) == report and "review_pass" in report


def test_an_empty_window_says_no_pass_ran(w: World) -> None:
    text = digest.format_digest(digest.build_digest(w.store, w.fleet, w.summaries, now=NOW))
    assert "Review pass" in text and "no pass ran" in text


def test_the_pass_cost_has_no_cap(w: World) -> None:
    conn = sqlite3.connect(str(w.tmp_path / "strata.db"))
    conn.execute(
        "INSERT INTO judge_usage (id, created_at, scope_id, call_kind, input_tokens, "
        "output_tokens) VALUES ('ju_big', '2026-12-19 10:00:00', 'g_web', 'review_pass', "
        "900000000, 1)"
    )
    conn.commit()
    conn.close()
    cost = digest.build_digest(w.store, w.fleet, w.summaries, now=NOW)["review_pass"]["cost"]
    assert cost["input_tokens"] == 900000000


# -- the alert ----------------------------------------------------------------------------------


def _open(w: World) -> list[dict]:
    return [a for a in alerts.list_alerts(w.store) if a["trigger"] == "review_findings"]


def test_a_pass_with_findings_opens_one_fleet_wide_alert(w: World) -> None:
    _pass_with_findings(w)
    (alert,) = _open(w)
    assert alert["scope_id"] is None and alert["detail"]["findings"] == 2
    _pass_with_findings(w)  # a second pass: the same alert, count 2
    (again,) = _open(w)
    assert again["id"] == alert["id"] and again["count"] == 2


def test_a_clean_pass_closes_it(w: World) -> None:
    _pass_with_findings(w)
    w.store._conn.execute("DELETE FROM judgments WHERE contribution_id = 'c_lost'")  # noqa: SLF001
    w.store._conn.execute("DELETE FROM contributions WHERE id = 'c_lost'")  # noqa: SLF001
    w.store._conn.commit()  # noqa: SLF001
    review_pass.run(w.store, w.fleet, w.summaries, judge=FakeJudge(), now=NOW)
    assert _open(w) == []


def test_the_alert_can_be_switched_off(
    w: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = memory_settings.REGISTRY["alert_review_findings"]
    assert (spec.section, spec.default, spec.kind) == ("alerts", True, "bool")
    write_config_file(tmp_path, "[alerts]\nalert_review_findings = false\n")
    _pass_with_findings(w)
    assert _open(w) == []


def test_no_finding_no_alert(w: World) -> None:
    review_pass.run(w.store, w.fleet, w.summaries, judge=FakeJudge(), now=NOW)
    assert _open(w) == []
