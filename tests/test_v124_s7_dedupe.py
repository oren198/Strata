"""Slice 6, gate g1 fix: a clash found from BOTH siblings' calls is ONE report per rule pair, whose
ancestor list is chosen mechanically (the union of what the calls cited, plus a shared ancestor
rule either rule's text or provenance cites); and a review call that hits a 429 or 5xx is retried
once before its scope is reported skipped."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from strata import review_pass
from tests.v124_s7_support import FakeJudge, World, add_directive_row, seed_siblings

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


@pytest.fixture
def w(tmp_path: Path, monkeypatch):  # noqa: ANN001, ANN201
    monkeypatch.setattr(review_pass, "_sleep", lambda _s: None)
    world = World(tmp_path)
    seed_siblings(world)
    add_directive_row(world, "r_web", "g_web")
    add_directive_row(world, "r_api", "g_api")
    yield world
    world.close()


def _clash(*ancestors: str) -> list[dict]:
    return [
        {
            "kind": "contradiction",
            "item_ids": ["r_web", "r_api", *ancestors],
            "reason": "web may cache tokens, api must not",
        }
    ]


def _reports(w: World, recipient: str) -> list[dict]:
    return [
        dict(r)
        for r in w.store._conn.execute(  # noqa: SLF001
            "SELECT * FROM review_reports WHERE recipient_scope = ? AND kind = 'sibling_clash'",
            (recipient,),
        )
    ]


def _run(w: World, script: dict) -> dict:
    return review_pass.run(w.store, w.fleet, w.summaries, judge=FakeJudge(script), now=NOW)


def _ancestor_ids(row: dict) -> set[str]:
    return {a["id"] for a in json.loads(row["payload_json"])["ancestor"]}


def test_the_same_pair_found_from_both_calls_is_one_report_with_the_union(w: World) -> None:
    _run(w, {"g_web": _clash("c_tokens"), "g_api": _clash("c_suite")})
    (row,) = _reports(w, "g_org")
    assert _ancestor_ids(row) == {"c_tokens", "c_suite"}
    ops = w.store._conn.execute(  # noqa: SLF001
        "SELECT COUNT(*) FROM review_reports WHERE recipient_scope = 'operator'"
    ).fetchone()[0]
    assert ops == 1


def test_one_call_citing_no_ancestor_still_gives_one_report_not_two(w: World) -> None:
    report = _run(w, {"g_web": _clash("c_tokens"), "g_api": _clash()})
    assert len(_reports(w, "g_org")) == 1 and len(report["findings"]) == 1
    assert _ancestor_ids(_reports(w, "g_org")[0]) == {"c_tokens"}


def test_an_ancestor_the_rule_text_cites_is_added_mechanically(w: World) -> None:
    w.store._conn.execute(  # noqa: SLF001
        "UPDATE contributions SET content = 'Per c_tokens, web may cache.' WHERE id = 'r_web'"
    )
    from tests.v124_s7_support import put_rules, rule  # noqa: PLC0415

    put_rules(
        w,
        "g_web",
        [rule("r_web", "Per c_tokens, web may cache.", "g_web")],
        context="web context.",
    )
    _run(w, {"g_web": _clash()})
    (row,) = _reports(w, "g_org")
    assert _ancestor_ids(row) == {"c_tokens"}
    assert json.loads(row["payload_json"])["ancestor"][0]["text"].startswith("Access tokens")


def test_an_ancestor_in_a_rules_provenance_is_added_mechanically(w: World) -> None:
    add_directive_row(w, "c_tokens", "g_org")
    w.store._conn.execute(  # noqa: SLF001
        "UPDATE contributions SET acted_on = 'c_tokens' WHERE id = 'r_api'"
    )
    w.store._conn.commit()  # noqa: SLF001
    _run(w, {"g_web": _clash()})
    assert _ancestor_ids(_reports(w, "g_org")[0]) == {"c_tokens"}


def test_with_no_shared_ancestor_the_list_is_empty_and_the_operator_is_told(w: World) -> None:
    _run(w, {"g_web": _clash()})
    (row,) = _reports(w, "g_org")
    assert json.loads(row["payload_json"])["ancestor"] == []
    op = w.store._conn.execute(  # noqa: SLF001
        "SELECT reason FROM review_reports WHERE recipient_scope = 'operator'"
    ).fetchone()[0]
    assert "no shared ancestor rule" in op


class _Flaky(FakeJudge):
    def __init__(self, script: dict, fail_times: int, status: int = 429) -> None:
        super().__init__(script)
        self.fail_times, self.status, self.attempts = fail_times, status, 0

    def review(self, *, scope_id: str, user_message: str) -> dict:
        if scope_id == "g_web":
            self.attempts += 1
            if self.attempts <= self.fail_times:
                exc = RuntimeError("rate limited")
                exc.status_code = self.status  # type: ignore[attr-defined]
                raise exc
        return super().review(scope_id=scope_id, user_message=user_message)


@pytest.mark.parametrize("status", [429, 500, 503])
def test_a_429_or_5xx_is_retried_once(w: World, status: int) -> None:
    judge = _Flaky({"g_web": _clash("c_tokens")}, fail_times=1, status=status)
    report = review_pass.run(w.store, w.fleet, w.summaries, judge=judge, now=NOW)
    assert judge.attempts == 2 and len(report["findings"]) == 1 and report["skipped"] == []


def test_failing_twice_reports_the_scope_skipped(w: World) -> None:
    judge = _Flaky({"g_web": _clash("c_tokens")}, fail_times=2)
    report = review_pass.run(w.store, w.fleet, w.summaries, judge=judge, now=NOW)
    assert judge.attempts == 2 and report["findings"] == []
    assert "g_web" in report["skipped"] and "g_web" in (report["error"] or "")


def test_a_non_transient_error_is_not_retried(w: World) -> None:
    judge = _Flaky({"g_web": _clash("c_tokens")}, fail_times=5, status=400)
    report = review_pass.run(w.store, w.fleet, w.summaries, judge=judge, now=NOW)
    assert judge.attempts == 1 and "g_web" in report["skipped"]
